// Package faults implements the test-only misbehaving ext_proc server used by
// cmd/fault-processor. Provenance: composed for DI-OPERATE-01.
// Validation status: static-validated (unit tests).
package faults

import (
	"errors"
	"fmt"

	corev3 "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	extprocv3 "github.com/envoyproxy/go-control-plane/envoy/service/ext_proc/v3"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

// Modes lists the supported fault modes.
var Modes = []string{"wrong-phase", "bad-length", "hang", "close"}

// Server misbehaves according to its mode.
type Server struct {
	extprocv3.UnimplementedExternalProcessorServer
	mode string
}

// New validates the mode.
func New(mode string) (*Server, error) {
	for _, m := range Modes {
		if m == mode {
			return &Server{mode: mode}, nil
		}
	}
	return nil, fmt.Errorf("unknown mode %q", mode)
}

// Register adds the server to a gRPC server.
func Register(s *grpc.Server, f *Server) { extprocv3.RegisterExternalProcessorServer(s, f) }

// Process implements the misbehavior.
func (f *Server) Process(stream extprocv3.ExternalProcessor_ProcessServer) error {
	switch f.mode {
	case "close":
		return status.Error(codes.Unavailable, "fault-processor: closed")
	case "hang":
		<-stream.Context().Done()
		return stream.Context().Err()
	}
	for {
		req, err := stream.Recv()
		if err != nil {
			return err
		}
		switch req.Request.(type) {
		case *extprocv3.ProcessingRequest_RequestHeaders:
			if f.mode == "wrong-phase" {
				return stream.Send(&extprocv3.ProcessingResponse{
					Response: &extprocv3.ProcessingResponse_RequestBody{RequestBody: &extprocv3.BodyResponse{}},
				})
			}
			if err := stream.Send(&extprocv3.ProcessingResponse{
				Response: &extprocv3.ProcessingResponse_RequestHeaders{RequestHeaders: &extprocv3.HeadersResponse{}},
			}); err != nil {
				return err
			}
		case *extprocv3.ProcessingRequest_RequestBody:
			// bad-length: a body of 2 bytes with a declared length of 999.
			return stream.Send(&extprocv3.ProcessingResponse{
				Response: &extprocv3.ProcessingResponse_RequestBody{RequestBody: &extprocv3.BodyResponse{
					Response: &extprocv3.CommonResponse{
						HeaderMutation: &extprocv3.HeaderMutation{SetHeaders: []*corev3.HeaderValueOption{{
							Header: &corev3.HeaderValue{Key: "content-length", RawValue: []byte("999")},
						}}},
						BodyMutation: &extprocv3.BodyMutation{Mutation: &extprocv3.BodyMutation_Body{Body: []byte("{}")}},
					},
				}},
			})
		default:
			return errors.New("fault-processor: unexpected phase")
		}
	}
}
