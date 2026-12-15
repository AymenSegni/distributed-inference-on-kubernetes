// Command tenant-salt is the Envoy external processor that sets the tenant's
// cache_salt and removes kv_transfer_params from inference request bodies.
//
// Provenance: composed for DI-OPERATE-01 (Part 9, Step 3).
// Validation status: static-validated (go vet, unit tests). Not run on a cluster.
package main

import (
	"context"
	"flag"
	"log/slog"
	"net"
	"os"
	"os/signal"
	"syscall"
	"time"

	"google.golang.org/grpc/credentials"

	"github.com/AymenSegni/distributed-inference-on-kubernetes/security/tenant-salt/internal/config"
	"github.com/AymenSegni/distributed-inference-on-kubernetes/security/tenant-salt/internal/processor"
)

func main() {
	listen := flag.String("listen", ":9000", "gRPC listen address")
	entitlements := flag.String("entitlements", "/etc/tenant-salt/entitlements.json", "entitlement map (JSON)")
	saltDir := flag.String("salt-dir", "/var/run/tenant-salts", "directory with one hex salt file per tenant")
	streamTimeout := flag.Duration("stream-timeout", 5*time.Second, "upper bound for one request exchange")
	maxStreams := flag.Uint("max-concurrent-streams", 1024, "gRPC streams per connection")
	tlsCert := flag.String("tls-cert", "", "server certificate (PEM); plaintext when empty")
	tlsKey := flag.String("tls-key", "", "server key (PEM)")
	grace := flag.Duration("shutdown-grace", 20*time.Second, "graceful stop budget on SIGTERM")
	flag.Parse()

	log := slog.New(slog.NewJSONHandler(os.Stderr, &slog.HandlerOptions{Level: slog.LevelInfo}))

	cfg, err := config.Load(*entitlements, *saltDir)
	if err != nil {
		// Configuration errors name the field or tenant, never a salt value.
		log.Error("configuration rejected", "error", err.Error())
		os.Exit(1)
	}
	if *streamTimeout <= 0 || *streamTimeout > time.Minute {
		log.Error("configuration rejected", "error", "stream-timeout must be in (0, 1m]")
		os.Exit(1)
	}

	var creds credentials.TransportCredentials
	if *tlsCert != "" || *tlsKey != "" {
		creds, err = credentials.NewServerTLSFromFile(*tlsCert, *tlsKey)
		if err != nil {
			log.Error("tls configuration rejected", "error", err.Error())
			os.Exit(1)
		}
	}

	srv, hs := processor.NewServer(processor.New(cfg, log, *streamTimeout), processor.ServerOptions{
		MaxBodyBytes:         cfg.MaxBodyBytes,
		MaxConcurrentStreams: uint32(*maxStreams),
		Creds:                creds,
	})
	lis, err := net.Listen("tcp", *listen)
	if err != nil {
		log.Error("listen failed", "error", err.Error())
		os.Exit(1)
	}
	processor.MarkServing(hs)
	log.Info("serving", "address", *listen, "tenants", len(cfg.TenantIDs()), "tls", creds != nil)

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	go func() {
		<-ctx.Done()
		hs.Shutdown() // every service reports NOT_SERVING
		t := time.AfterFunc(*grace, srv.Stop)
		srv.GracefulStop()
		t.Stop()
	}()
	if err := srv.Serve(lis); err != nil {
		log.Error("serve failed", "error", err.Error())
		os.Exit(1)
	}
}
