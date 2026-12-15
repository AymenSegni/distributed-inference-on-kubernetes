package faults

import (
	"context"
	"io"
	"testing"
	"time"

	extprocv3 "github.com/envoyproxy/go-control-plane/envoy/service/ext_proc/v3"
	"google.golang.org/grpc"
	"google.golang.org/grpc/metadata"
)

type stream struct {
	grpc.ServerStream
	ctx  context.Context
	in   []*extprocv3.ProcessingRequest
	sent []*extprocv3.ProcessingResponse
}

func (s *stream) Context() context.Context     { return s.ctx }
func (s *stream) SetHeader(metadata.MD) error  { return nil }
func (s *stream) SendHeader(metadata.MD) error { return nil }
func (s *stream) SetTrailer(metadata.MD)       {}
func (s *stream) Send(r *extprocv3.ProcessingResponse) error {
	s.sent = append(s.sent, r)
	return nil
}
func (s *stream) Recv() (*extprocv3.ProcessingRequest, error) {
	if len(s.in) == 0 {
		return nil, io.EOF
	}
	r := s.in[0]
	s.in = s.in[1:]
	return r, nil
}

func msgs() []*extprocv3.ProcessingRequest {
	return []*extprocv3.ProcessingRequest{
		{Request: &extprocv3.ProcessingRequest_RequestHeaders{RequestHeaders: &extprocv3.HttpHeaders{}}},
		{Request: &extprocv3.ProcessingRequest_RequestBody{RequestBody: &extprocv3.HttpBody{Body: []byte("{}"), EndOfStream: true}}},
	}
}

func TestModes(t *testing.T) {
	if _, err := New("benign"); err == nil {
		t.Fatal("unknown mode accepted")
	}

	f, _ := New("wrong-phase")
	s := &stream{ctx: context.Background(), in: msgs()}
	if err := f.Process(s); err != nil || len(s.sent) != 1 || s.sent[0].GetRequestBody() == nil {
		t.Fatalf("wrong-phase must answer headers with a body response: %v %v", s.sent, err)
	}

	f, _ = New("bad-length")
	s = &stream{ctx: context.Background(), in: msgs()}
	if err := f.Process(s); err != nil || len(s.sent) != 2 {
		t.Fatalf("bad-length: %v", err)
	}
	cl := s.sent[1].GetRequestBody().GetResponse().GetHeaderMutation().GetSetHeaders()[0].GetHeader()
	body := s.sent[1].GetRequestBody().GetResponse().GetBodyMutation().GetBody()
	if string(cl.GetRawValue()) == "2" || len(body) != 2 {
		t.Fatal("bad-length must declare a length that differs from the body")
	}

	f, _ = New("close")
	if err := f.Process(&stream{ctx: context.Background()}); err == nil {
		t.Fatal("close must fail the stream")
	}

	f, _ = New("hang")
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Millisecond)
	defer cancel()
	s = &stream{ctx: ctx, in: msgs()}
	if err := f.Process(s); err == nil || len(s.sent) != 0 {
		t.Fatal("hang must send nothing and end only with the context")
	}
}
