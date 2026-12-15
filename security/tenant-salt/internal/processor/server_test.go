// End-to-end gRPC tests over an in-memory listener: health, the real
// ext_proc protocol, and the gRPC message size limit.
package processor

import (
	"context"
	"net"
	"strings"
	"testing"
	"time"

	extprocv3 "github.com/envoyproxy/go-control-plane/envoy/service/ext_proc/v3"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	healthpb "google.golang.org/grpc/health/grpc_health_v1"
	"google.golang.org/grpc/status"
	"google.golang.org/grpc/test/bufconn"
)

func startServer(t *testing.T, f *fixture, serving bool) *grpc.ClientConn {
	t.Helper()
	lis := bufconn.Listen(4 << 20)
	srv, hs := NewServer(f.proc, ServerOptions{MaxBodyBytes: f.cfg.MaxBodyBytes, MaxConcurrentStreams: 16})
	if serving {
		MarkServing(hs)
	}
	go func() { _ = srv.Serve(lis) }()
	t.Cleanup(srv.Stop)
	conn, err := grpc.NewClient("passthrough:///bufnet",
		grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) { return lis.DialContext(ctx) }),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
		grpc.WithDefaultCallOptions(grpc.MaxCallSendMsgSize(8<<20)))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = conn.Close() })
	return conn
}

func TestHealthFollowsReadiness(t *testing.T) {
	f := newFixture(t, 1<<20, 5*time.Second)
	for _, serving := range []bool{false, true} {
		conn := startServer(t, f, serving)
		want := healthpb.HealthCheckResponse_NOT_SERVING
		if serving {
			want = healthpb.HealthCheckResponse_SERVING
		}
		for _, svc := range []string{"", ServiceName} {
			resp, err := healthpb.NewHealthClient(conn).Check(t.Context(), &healthpb.HealthCheckRequest{Service: svc})
			if err != nil {
				t.Fatal(err)
			}
			if resp.GetStatus() != want {
				t.Fatalf("service %q: got %v, want %v", svc, resp.GetStatus(), want)
			}
		}
	}
}

func TestGRPCRoundTrip(t *testing.T) {
	f := newFixture(t, 1<<20, 5*time.Second)
	conn := startServer(t, f, true)
	stream, err := extprocv3.NewExternalProcessorClient(conn).Process(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	in := []byte(`{"model":"support-assistant","messages":[{"role":"user","content":"x"}],"kv_transfer_params":{}}`)
	if err := stream.Send(headersMsg(validHeaders("helpdesk", "support-chat", in), false)); err != nil {
		t.Fatal(err)
	}
	if r, err := stream.Recv(); err != nil || r.GetRequestHeaders() == nil {
		t.Fatalf("headers: %v %v", r, err)
	}
	if err := stream.Send(bodyMsg(in, true)); err != nil {
		t.Fatal(err)
	}
	r, err := stream.Recv()
	if err != nil {
		t.Fatal(err)
	}
	out := string(r.GetRequestBody().GetResponse().GetBodyMutation().GetBody())
	if strings.Contains(out, "kv_transfer_params") || !strings.Contains(out, f.salts["helpdesk"]) {
		t.Fatal("rewrite did not happen over gRPC")
	}
}

func TestGRPCRejectsMessageAboveLimit(t *testing.T) {
	f := newFixture(t, 1024, 5*time.Second)
	conn := startServer(t, f, true)
	stream, err := extprocv3.NewExternalProcessorClient(conn).Process(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	huge := make([]byte, 1024+128<<10) // above body limit + 64 KiB headroom
	if err := stream.Send(headersMsg(validHeaders("helpdesk", "support-chat", []byte("{}")), false)); err != nil {
		t.Fatal(err)
	}
	if _, err := stream.Recv(); err != nil {
		t.Fatal(err)
	}
	_ = stream.Send(bodyMsg(huge, true))
	_, err = stream.Recv()
	if status.Code(err) != codes.ResourceExhausted {
		t.Fatalf("want ResourceExhausted, got %v", err)
	}
}
