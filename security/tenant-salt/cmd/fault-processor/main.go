// Command fault-processor is a TEST-ONLY ext_proc server that misbehaves on
// purpose. The CPU lab deploys it in place of tenant-salt to check that Envoy
// refuses requests when the body processor answers wrongly, hangs or closes.
// It is never part of the tenant-salt image and holds no salts.
//
// Modes:
//
//	wrong-phase   answers the headers message with a body response
//	bad-length    answers the body with a content-length that does not match
//	hang          never answers
//	close         ends every stream with an error at once
//
// Provenance: composed for DI-OPERATE-01 (spec 5.1, "body processor
// timeout/unavailability/malformed response"). Validation status:
// static-validated (unit tests). Not run on a cluster.
package main

import (
	"flag"
	"log/slog"
	"net"
	"os"

	"google.golang.org/grpc"
	"google.golang.org/grpc/health"
	healthpb "google.golang.org/grpc/health/grpc_health_v1"

	"github.com/AymenSegni/distributed-inference-on-kubernetes/security/tenant-salt/internal/faults"
)

func main() {
	listen := flag.String("listen", ":9000", "gRPC listen address")
	mode := flag.String("mode", "", "wrong-phase | bad-length | hang | close")
	flag.Parse()
	log := slog.New(slog.NewJSONHandler(os.Stderr, nil))
	f, err := faults.New(*mode)
	if err != nil {
		log.Error("bad mode", "error", err.Error())
		os.Exit(2)
	}
	srv := grpc.NewServer()
	faults.Register(srv, f)
	hs := health.NewServer() // SERVING: the fault is in the protocol, not in health
	healthpb.RegisterHealthServer(srv, hs)
	lis, err := net.Listen("tcp", *listen)
	if err != nil {
		log.Error("listen failed", "error", err.Error())
		os.Exit(1)
	}
	log.Info("fault processor serving", "mode", *mode, "address", *listen)
	if err := srv.Serve(lis); err != nil {
		os.Exit(1)
	}
}
