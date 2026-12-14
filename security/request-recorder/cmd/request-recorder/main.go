// Command request-recorder is a TEST-ONLY backend for the CPU lab. See
// internal/recorder. Provenance: composed for DI-OPERATE-01.
// Validation status: static-validated (go vet, unit tests). Not run on a cluster.
package main

import (
	"context"
	"errors"
	"flag"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/AymenSegni/distributed-inference-on-kubernetes/security/request-recorder/internal/recorder"
)

func main() {
	listen := flag.String("listen", ":8000", "inference listener, where the gateway sends traffic")
	admin := flag.String("admin-listen", ":8081", "records listener, for the test runner only")
	keep := flag.Int("keep", 1000, "records kept in memory")
	maxBody := flag.Int64("max-body-bytes", 16<<20, "largest body accepted")
	flag.Parse()
	log := slog.New(slog.NewJSONHandler(os.Stderr, nil))

	store := recorder.NewStore(*keep)
	servers := []*http.Server{
		{Addr: *listen, Handler: recorder.Backend(store, "inference", *maxBody), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 30 * time.Second},
		{Addr: *admin, Handler: recorder.Admin(store), ReadHeaderTimeout: 5 * time.Second},
	}
	errs := make(chan error, len(servers))
	for _, s := range servers {
		go func() { errs <- s.ListenAndServe() }()
	}
	log.Info("recording", "inference", *listen, "admin", *admin)

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	select {
	case err := <-errs:
		if !errors.Is(err, http.ErrServerClosed) {
			log.Error("server failed", "error", err.Error())
			os.Exit(1)
		}
	case <-ctx.Done():
	}
	shutdown, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	for _, s := range servers {
		_ = s.Shutdown(shutdown)
	}
}
