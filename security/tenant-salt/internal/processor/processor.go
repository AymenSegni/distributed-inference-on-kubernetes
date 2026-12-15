// Package processor implements the tenant-salt Envoy external processor.
//
// Provenance: composed for DI-OPERATE-01 (Part 9, Step 3). Protocol from
// envoyproxy/go-control-plane/envoy v1.38.0, service/ext_proc/v3. Envoy
// behavior relied on, read at envoyproxy/envoy v1.38.1:
//   - source/extensions/filters/http/ext_proc/mutation_utils.cc: header values
//     arrive in raw_value, and set_headers values are read from raw_value.
//   - source/extensions/filters/http/ext_proc/processor_state.cc
//     (handleBufferedBodyCallback, validateContentLength): in BUFFERED body
//     mode with request headers sent, header mutations in the body response are
//     applied first, then a content-length that differs from the mutated body
//     fails the request. The processor therefore sets content-length.
//
// Envoy Gateway v1.8.1 (internal/xds/translator/extproc.go, buildProcessingMode)
// sends request headers whenever processingMode.request is set, and maps
// body: Buffered to BUFFERED. Any other phase reaching this processor is a
// misconfiguration and fails the request.
//
// Validation status: static-validated (unit tests with a fake stream and an
// in-memory gRPC server). Not integration-validated: whether the Endpoint
// Picker and vLLM see the rewritten body is a CPU-lab test
// (tests/security, case body-rewrite-reaches-backend).
package processor

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"mime"
	"strconv"
	"strings"
	"time"

	corev3 "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	extprocv3 "github.com/envoyproxy/go-control-plane/envoy/service/ext_proc/v3"
	typev3 "github.com/envoyproxy/go-control-plane/envoy/type/v3"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	"github.com/AymenSegni/distributed-inference-on-kubernetes/security/tenant-salt/internal/config"
)

// Processor is the ext_proc service. It holds no per-request state between
// streams; one stream is one HTTP request.
type Processor struct {
	extprocv3.UnimplementedExternalProcessorServer

	cfg           *config.Config
	log           *slog.Logger
	streamTimeout time.Duration
}

// New returns a processor. streamTimeout bounds one whole request exchange.
func New(cfg *config.Config, log *slog.Logger, streamTimeout time.Duration) *Processor {
	return &Processor{cfg: cfg, log: log, streamTimeout: streamTimeout}
}

type denial struct {
	status int
	reason string
}

func deny(status int, reason string) *denial { return &denial{status: status, reason: reason} }

// requestState is what the header phase learned and the body phase needs.
type requestState struct {
	op     config.Operation
	tenant string
	salt   string
}

// Process handles one HTTP request. It fails closed: any protocol error,
// timeout or unexpected phase ends the stream with an error or an immediate
// error response, and Envoy (failOpen: false) refuses the request.
func (p *Processor) Process(stream extprocv3.ExternalProcessor_ProcessServer) error {
	ctx, cancel := context.WithTimeout(stream.Context(), p.streamTimeout)
	defer cancel()

	done := make(chan error, 1)
	go func() { done <- p.run(stream) }()
	select {
	case err := <-done:
		return err
	case <-ctx.Done():
		p.log.Warn("stream ended", "decision", "deny", "reason", "stream_timeout")
		return status.Error(codes.DeadlineExceeded, "tenant-salt: request exchange timed out")
	}
}

func (p *Processor) run(stream extprocv3.ExternalProcessor_ProcessServer) error {
	var state *requestState
	for {
		req, err := stream.Recv()
		if errors.Is(err, io.EOF) {
			return nil
		}
		if err != nil {
			return err
		}
		switch msg := req.Request.(type) {
		case *extprocv3.ProcessingRequest_RequestHeaders:
			if state != nil {
				return p.protocolError("request_headers_repeated")
			}
			s, d := p.onHeaders(msg.RequestHeaders)
			if d != nil {
				return p.reject(stream, d, "")
			}
			state = s
			if err := stream.Send(continueHeaders()); err != nil {
				return err
			}
		case *extprocv3.ProcessingRequest_RequestBody:
			if state == nil {
				return p.protocolError("body_before_headers")
			}
			if !msg.RequestBody.GetEndOfStream() {
				// Only BUFFERED delivers the whole body in one message.
				return p.reject(stream, deny(500, "processing_mode_unsupported"), state.tenant)
			}
			body := msg.RequestBody.GetBody()
			if int64(len(body)) > p.cfg.MaxBodyBytes {
				return p.reject(stream, deny(413, "body_too_large"), state.tenant)
			}
			newBody, d := rewrite(p.cfg, state.op, state.tenant, state.salt, body)
			if d != nil {
				return p.reject(stream, d, state.tenant)
			}
			p.log.Info("request processed", "decision", "allow", "tenant", state.tenant)
			return stream.Send(replaceBody(newBody))
		default:
			return p.protocolError("unexpected_phase")
		}
	}
}

func (p *Processor) protocolError(reason string) error {
	p.log.Warn("stream ended", "decision", "deny", "reason", reason)
	return status.Error(codes.FailedPrecondition, "tenant-salt: "+reason)
}

func (p *Processor) reject(stream extprocv3.ExternalProcessor_ProcessServer, d *denial, tenant string) error {
	if tenant == "" {
		tenant = "-"
	}
	p.log.Info("request refused", "decision", "deny", "reason", d.reason, "status", d.status, "tenant", tenant)
	return stream.Send(immediate(d))
}

// onHeaders validates method, path, content type, declared length and the
// trusted identity headers. It runs before Envoy has buffered the body, so a
// refusal here costs no body transfer.
func (p *Processor) onHeaders(h *extprocv3.HttpHeaders) (*requestState, *denial) {
	headers := map[string][]string{}
	for _, hv := range h.GetHeaders().GetHeaders() {
		key := strings.ToLower(hv.GetKey())
		value := string(hv.GetRawValue())
		if value == "" {
			value = hv.GetValue()
		}
		headers[key] = append(headers[key], value)
	}
	single := func(name string) (string, bool) {
		v := headers[name]
		if len(v) != 1 || v[0] == "" {
			return "", false
		}
		return v[0], true
	}

	method, _ := single(":method")
	if method != "POST" {
		return nil, deny(405, "method_not_allowed")
	}
	path, ok := single(":path")
	if !ok {
		return nil, deny(400, "path_missing")
	}
	if strings.ContainsAny(path, "?#") {
		return nil, deny(400, "query_not_allowed")
	}
	op, ok := p.cfg.Routes[path]
	if !ok {
		return nil, deny(404, "route_not_found")
	}
	ctype, ok := single("content-type")
	if !ok {
		return nil, deny(415, "content_type_invalid")
	}
	if mt, _, err := mime.ParseMediaType(ctype); err != nil || mt != "application/json" {
		return nil, deny(415, "content_type_invalid")
	}
	if cl, present := headers["content-length"]; present {
		if len(cl) != 1 {
			return nil, deny(400, "content_length_invalid")
		}
		n, err := strconv.ParseInt(cl[0], 10, 64)
		if err != nil || n < 0 {
			return nil, deny(400, "content_length_invalid")
		}
		if n > p.cfg.MaxBodyBytes {
			return nil, deny(413, "body_too_large")
		}
	}
	if h.GetEndOfStream() {
		return nil, deny(400, "body_missing")
	}

	tenant, ok := single(p.cfg.FairnessHeader)
	if !ok {
		return nil, deny(403, "tenant_missing")
	}
	salt, ok := p.cfg.Lookup(tenant)
	if !ok {
		return nil, deny(403, "tenant_unknown")
	}
	objective, ok := single(p.cfg.ObjectiveHeader)
	if !ok || !p.cfg.ObjectiveAllowed(tenant, objective) {
		return nil, deny(403, "objective_denied")
	}
	return &requestState{op: op, tenant: tenant, salt: salt}, nil
}

func continueHeaders() *extprocv3.ProcessingResponse {
	return &extprocv3.ProcessingResponse{
		Response: &extprocv3.ProcessingResponse_RequestHeaders{
			RequestHeaders: &extprocv3.HeadersResponse{
				Response: &extprocv3.CommonResponse{Status: extprocv3.CommonResponse_CONTINUE},
			},
		},
	}
}

func replaceBody(body []byte) *extprocv3.ProcessingResponse {
	return &extprocv3.ProcessingResponse{
		Response: &extprocv3.ProcessingResponse_RequestBody{
			RequestBody: &extprocv3.BodyResponse{
				Response: &extprocv3.CommonResponse{
					Status: extprocv3.CommonResponse_CONTINUE,
					HeaderMutation: &extprocv3.HeaderMutation{
						SetHeaders: []*corev3.HeaderValueOption{{
							Header: &corev3.HeaderValue{
								Key:      "content-length",
								RawValue: []byte(strconv.Itoa(len(body))),
							},
						}},
					},
					BodyMutation: &extprocv3.BodyMutation{
						Mutation: &extprocv3.BodyMutation_Body{Body: body},
					},
				},
			},
		},
	}
}

// immediate builds the error response. The body names the reason code only;
// it never echoes headers, body content or salts.
func immediate(d *denial) *extprocv3.ProcessingResponse {
	body, _ := json.Marshal(map[string]map[string]string{
		"error": {"type": "request_refused", "code": d.reason},
	})
	return &extprocv3.ProcessingResponse{
		Response: &extprocv3.ProcessingResponse_ImmediateResponse{
			ImmediateResponse: &extprocv3.ImmediateResponse{
				Status: &typev3.HttpStatus{Code: typev3.StatusCode(d.status)},
				Headers: &extprocv3.HeaderMutation{
					SetHeaders: []*corev3.HeaderValueOption{{
						Header: &corev3.HeaderValue{Key: "content-type", RawValue: []byte("application/json")},
					}},
				},
				Body:    body,
				Details: "tenant_salt_" + d.reason,
			},
		},
	}
}
