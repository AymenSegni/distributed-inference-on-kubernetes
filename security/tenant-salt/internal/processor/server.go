// Provenance: composed for DI-OPERATE-01 (Part 9, Step 3). gRPC health from
// google.golang.org/grpc v1.84.0 (health, health/grpc_health_v1).
// Validation status: static-validated (unit tests over an in-memory listener).
package processor

import (
	"time"

	extprocv3 "github.com/envoyproxy/go-control-plane/envoy/service/ext_proc/v3"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/health"
	healthpb "google.golang.org/grpc/health/grpc_health_v1"
	"google.golang.org/grpc/keepalive"
)

// ServiceName is the ext_proc service name reported by gRPC health.
const ServiceName = "envoy.service.ext_proc.v3.ExternalProcessor"

// ServerOptions bound what one connection can cost.
type ServerOptions struct {
	MaxBodyBytes         int64
	MaxConcurrentStreams uint32
	Creds                credentials.TransportCredentials // nil means plaintext
}

// NewServer registers the processor and the health service. Health starts
// NOT_SERVING; the caller sets SERVING once configuration is loaded.
func NewServer(p *Processor, o ServerOptions) (*grpc.Server, *health.Server) {
	// One message carries the whole buffered body plus headers. Allow the body
	// limit plus 64 KiB; anything larger fails in gRPC before it is parsed.
	maxMsg := int(o.MaxBodyBytes) + 64<<10
	opts := []grpc.ServerOption{
		grpc.MaxRecvMsgSize(maxMsg),
		grpc.MaxSendMsgSize(maxMsg + 4<<10),
		grpc.MaxConcurrentStreams(o.MaxConcurrentStreams),
		grpc.ConnectionTimeout(5 * time.Second),
		grpc.KeepaliveEnforcementPolicy(keepalive.EnforcementPolicy{MinTime: 10 * time.Second, PermitWithoutStream: true}),
		grpc.KeepaliveParams(keepalive.ServerParameters{MaxConnectionIdle: 5 * time.Minute}),
	}
	if o.Creds != nil {
		opts = append(opts, grpc.Creds(o.Creds))
	}
	srv := grpc.NewServer(opts...)
	extprocv3.RegisterExternalProcessorServer(srv, p)
	hs := health.NewServer()
	hs.SetServingStatus("", healthpb.HealthCheckResponse_NOT_SERVING)
	hs.SetServingStatus(ServiceName, healthpb.HealthCheckResponse_NOT_SERVING)
	healthpb.RegisterHealthServer(srv, hs)
	return srv, hs
}

// MarkServing flips both health entries to SERVING.
func MarkServing(hs *health.Server) {
	hs.SetServingStatus("", healthpb.HealthCheckResponse_SERVING)
	hs.SetServingStatus(ServiceName, healthpb.HealthCheckResponse_SERVING)
}
