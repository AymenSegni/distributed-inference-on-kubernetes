// Unit tests for the tenant-salt processor, driven through a fake ext_proc
// stream. Salts are generated per test run and never written to the repository.
package processor

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	corev3 "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
	extprocv3 "github.com/envoyproxy/go-control-plane/envoy/service/ext_proc/v3"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"

	"github.com/AymenSegni/distributed-inference-on-kubernetes/security/tenant-salt/internal/config"
)

const chatPath = "/support/support-assistant/v1/chat/completions"

// ---- fixtures -------------------------------------------------------------

type fixture struct {
	cfg   *config.Config
	salts map[string]string
	logs  *bytes.Buffer
	proc  *Processor
}

func entitlements(maxBody int64) string {
	return fmt.Sprintf(`{
  "schema_version": 1,
  "fairness_header": "x-llm-d-inference-fairness-id",
  "objective_header": "x-llm-d-inference-objective",
  "max_body_bytes": %d,
  "routes": {
    %q: "chat-completions",
    "/support/support-assistant/v1/completions": "completions"
  },
  "strip_fields": ["kv_transfer_params"],
  "tenants": {
    "helpdesk": {"objectives": ["support-chat"], "models": ["support-assistant"]},
    "contract-review": {"objectives": ["support-documents"], "models": ["support-assistant"]},
    "support-ops": {"objectives": ["support-batch"], "models": ["support-assistant", "support-assistant-summarizer-v2"]}
  }
}`, maxBody, chatPath)
}

func randomSalt(t *testing.T) string {
	t.Helper()
	b := make([]byte, config.SaltBytes)
	if _, err := rand.Read(b); err != nil {
		t.Fatal(err)
	}
	return hex.EncodeToString(b)
}

func newFixture(t *testing.T, maxBody int64, timeout time.Duration) *fixture {
	t.Helper()
	salts := map[string]string{}
	for _, id := range []string{"helpdesk", "contract-review", "support-ops"} {
		salts[id] = randomSalt(t)
	}
	cfg, err := config.Parse([]byte(entitlements(maxBody)), func(id string) ([]byte, error) {
		s, ok := salts[id]
		if !ok {
			return nil, errors.New("missing")
		}
		return []byte(s + "\n"), nil
	})
	if err != nil {
		t.Fatal(err)
	}
	logs := &bytes.Buffer{}
	log := slog.New(slog.NewJSONHandler(logs, &slog.HandlerOptions{Level: slog.LevelDebug}))
	return &fixture{cfg: cfg, salts: salts, logs: logs, proc: New(cfg, log, timeout)}
}

// ---- fake stream -----------------------------------------------------------

type fakeStream struct {
	grpc.ServerStream
	ctx  context.Context
	in   chan *extprocv3.ProcessingRequest
	mu   sync.Mutex
	sent []*extprocv3.ProcessingResponse
}

func newStream(ctx context.Context, reqs ...*extprocv3.ProcessingRequest) *fakeStream {
	s := &fakeStream{ctx: ctx, in: make(chan *extprocv3.ProcessingRequest, len(reqs))}
	for _, r := range reqs {
		s.in <- r
	}
	close(s.in)
	return s
}

func (s *fakeStream) Context() context.Context     { return s.ctx }
func (s *fakeStream) SetHeader(metadata.MD) error  { return nil }
func (s *fakeStream) SendHeader(metadata.MD) error { return nil }
func (s *fakeStream) SetTrailer(metadata.MD)       {}
func (s *fakeStream) Send(r *extprocv3.ProcessingResponse) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.sent = append(s.sent, r)
	return nil
}
func (s *fakeStream) Recv() (*extprocv3.ProcessingRequest, error) {
	select {
	case r, ok := <-s.in:
		if !ok {
			return nil, io.EOF
		}
		return r, nil
	case <-s.ctx.Done():
		return nil, s.ctx.Err()
	}
}

// blockingStream delivers its requests, then blocks until the context ends,
// like an Envoy that never sends the body.
type blockingStream struct{ *fakeStream }

func (s *blockingStream) Recv() (*extprocv3.ProcessingRequest, error) {
	select {
	case r, ok := <-s.in:
		if ok {
			return r, nil
		}
	case <-s.ctx.Done():
		return nil, s.ctx.Err()
	}
	<-s.ctx.Done()
	return nil, s.ctx.Err()
}

func headersMsg(h map[string][]string, endOfStream bool) *extprocv3.ProcessingRequest {
	var hv []*corev3.HeaderValue
	for k, vs := range h {
		for _, v := range vs {
			hv = append(hv, &corev3.HeaderValue{Key: k, RawValue: []byte(v)})
		}
	}
	return &extprocv3.ProcessingRequest{Request: &extprocv3.ProcessingRequest_RequestHeaders{
		RequestHeaders: &extprocv3.HttpHeaders{Headers: &corev3.HeaderMap{Headers: hv}, EndOfStream: endOfStream},
	}}
}

func bodyMsg(b []byte, end bool) *extprocv3.ProcessingRequest {
	return &extprocv3.ProcessingRequest{Request: &extprocv3.ProcessingRequest_RequestBody{
		RequestBody: &extprocv3.HttpBody{Body: b, EndOfStream: end},
	}}
}

func validHeaders(tenant, objective string, body []byte) map[string][]string {
	return map[string][]string{
		":method":                       {"POST"},
		":path":                         {chatPath},
		"content-type":                  {"application/json"},
		"content-length":                {strconv.Itoa(len(body))},
		"x-llm-d-inference-fairness-id": {tenant},
		"x-llm-d-inference-objective":   {objective},
	}
}

func run(t *testing.T, f *fixture, reqs ...*extprocv3.ProcessingRequest) (*fakeStream, error) {
	t.Helper()
	s := newStream(context.Background(), reqs...)
	err := f.proc.Process(s)
	return s, err
}

func immediateStatus(t *testing.T, s *fakeStream) (int, string) {
	t.Helper()
	last := s.sent[len(s.sent)-1]
	ir := last.GetImmediateResponse()
	if ir == nil {
		t.Fatalf("last response is not an immediate response: %v", last)
	}
	return int(ir.GetStatus().GetCode()), ir.GetDetails()
}

func rewrittenBody(t *testing.T, s *fakeStream) (body []byte, contentLength string) {
	t.Helper()
	if len(s.sent) != 2 {
		t.Fatalf("want 2 responses (headers, body), got %d: %v", len(s.sent), s.sent)
	}
	if s.sent[0].GetRequestHeaders() == nil {
		t.Fatalf("first response is not a headers response")
	}
	br := s.sent[1].GetRequestBody().GetResponse()
	if br == nil || br.GetBodyMutation() == nil {
		t.Fatalf("second response carries no body mutation: %v", s.sent[1])
	}
	for _, h := range br.GetHeaderMutation().GetSetHeaders() {
		if h.GetHeader().GetKey() == "content-length" {
			contentLength = string(h.GetHeader().GetRawValue())
		}
	}
	return br.GetBodyMutation().GetBody(), contentLength
}

// ---- tests -----------------------------------------------------------------

func TestValidRequestSetsSaltAndStripsKVFields(t *testing.T) {
	f := newFixture(t, 1<<20, 5*time.Second)
	in := []byte(`{"model":"support-assistant","messages":[{"role":"user","content":"ping"}],` +
		`"max_tokens":1,"temperature":0.30000000000000004,"cache_salt":"attacker-chosen",` +
		`"kv_transfer_params":{"remote_host":"10.0.0.1","do_remote_prefill":true},"stream":true}`)
	s, err := run(t, f, headersMsg(validHeaders("helpdesk", "support-chat", in), false), bodyMsg(in, true))
	if err != nil {
		t.Fatal(err)
	}
	out, cl := rewrittenBody(t, s)
	if cl != strconv.Itoa(len(out)) {
		t.Fatalf("content-length %q does not match body length %d", cl, len(out))
	}
	var got map[string]json.RawMessage
	if err := json.Unmarshal(out, &got); err != nil {
		t.Fatalf("rewritten body is not JSON: %v", err)
	}
	if _, ok := got["kv_transfer_params"]; ok {
		t.Fatal("kv_transfer_params survived")
	}
	var salt string
	_ = json.Unmarshal(got["cache_salt"], &salt)
	if salt != f.salts["helpdesk"] {
		t.Fatal("cache_salt is not the helpdesk salt")
	}
	// Every other member is preserved byte for byte, numbers included.
	for key, want := range map[string]string{
		"model":       `"support-assistant"`,
		"messages":    `[{"role":"user","content":"ping"}]`,
		"max_tokens":  `1`,
		"temperature": `0.30000000000000004`,
		"stream":      `true`,
	} {
		if string(got[key]) != want {
			t.Errorf("%s: got %s, want %s", key, got[key], want)
		}
	}
	if len(got) != 6 {
		t.Errorf("want 6 members, got %d", len(got))
	}
}

func TestEachTenantGetsItsOwnSalt(t *testing.T) {
	f := newFixture(t, 1<<20, 5*time.Second)
	seen := map[string]string{}
	for tenant, objective := range map[string]string{"helpdesk": "support-chat", "contract-review": "support-documents", "support-ops": "support-batch"} {
		in := []byte(`{"model":"support-assistant","messages":[{"role":"user","content":"x"}]}`)
		s, err := run(t, f, headersMsg(validHeaders(tenant, objective, in), false), bodyMsg(in, true))
		if err != nil {
			t.Fatal(err)
		}
		out, _ := rewrittenBody(t, s)
		var got struct {
			CacheSalt string `json:"cache_salt"`
		}
		_ = json.Unmarshal(out, &got)
		if got.CacheSalt != f.salts[tenant] {
			t.Fatalf("%s: wrong salt", tenant)
		}
		if other, dup := seen[got.CacheSalt]; dup {
			t.Fatalf("%s and %s share a salt", tenant, other)
		}
		seen[got.CacheSalt] = tenant
	}
}

func TestCompletionsRoute(t *testing.T) {
	f := newFixture(t, 1<<20, 5*time.Second)
	for name, c := range map[string]struct {
		body string
		want int // 0: allowed
	}{
		"string prompt": {`{"model":"support-assistant","prompt":"hi"}`, 0},
		"list prompt":   {`{"model":"support-assistant","prompt":[1,2,3]}`, 0},
		"empty prompt":  {`{"model":"support-assistant","prompt":""}`, 400},
		"no prompt":     {`{"model":"support-assistant","messages":[{"role":"user","content":"x"}]}`, 400},
	} {
		t.Run(name, func(t *testing.T) {
			in := []byte(c.body)
			h := validHeaders("helpdesk", "support-chat", in)
			h[":path"] = []string{"/support/support-assistant/v1/completions"}
			s, err := run(t, f, headersMsg(h, false), bodyMsg(in, true))
			if err != nil {
				t.Fatal(err)
			}
			if c.want == 0 {
				rewrittenBody(t, s)
				return
			}
			if code, _ := immediateStatus(t, s); code != c.want {
				t.Fatalf("got %d, want %d", code, c.want)
			}
		})
	}
}

func TestHeaderPhaseRefusals(t *testing.T) {
	f := newFixture(t, 1024, 5*time.Second)
	body := []byte(`{"model":"support-assistant","messages":[{"role":"user","content":"x"}]}`)
	cases := map[string]struct {
		mutate func(h map[string][]string)
		eos    bool
		want   int
		reason string
	}{
		"GET":                     {func(h map[string][]string) { h[":method"] = []string{"GET"} }, false, 405, "method_not_allowed"},
		"unknown path":            {func(h map[string][]string) { h[":path"] = []string{"/support/support-assistant/tokenize"} }, false, 404, "route_not_found"},
		"path suffix":             {func(h map[string][]string) { h[":path"] = []string{chatPath + "/x"} }, false, 404, "route_not_found"},
		"encoded path":            {func(h map[string][]string) { h[":path"] = []string{"/support/support-assistant/v1/chat%2Fcompletions"} }, false, 404, "route_not_found"},
		"query string":            {func(h map[string][]string) { h[":path"] = []string{chatPath + "?debug=1"} }, false, 400, "query_not_allowed"},
		"text/plain":              {func(h map[string][]string) { h["content-type"] = []string{"text/plain"} }, false, 415, "content_type_invalid"},
		"no content type":         {func(h map[string][]string) { delete(h, "content-type") }, false, 415, "content_type_invalid"},
		"declared too large":      {func(h map[string][]string) { h["content-length"] = []string{"1025"} }, false, 413, "body_too_large"},
		"bad content length":      {func(h map[string][]string) { h["content-length"] = []string{"-1"} }, false, 400, "content_length_invalid"},
		"no body":                 {func(map[string][]string) {}, true, 400, "body_missing"},
		"tenant missing":          {func(h map[string][]string) { delete(h, "x-llm-d-inference-fairness-id") }, false, 403, "tenant_missing"},
		"tenant empty":            {func(h map[string][]string) { h["x-llm-d-inference-fairness-id"] = []string{""} }, false, 403, "tenant_missing"},
		"tenant repeated":         {func(h map[string][]string) { h["x-llm-d-inference-fairness-id"] = []string{"helpdesk", "support-ops"} }, false, 403, "tenant_missing"},
		"tenant unknown":          {func(h map[string][]string) { h["x-llm-d-inference-fairness-id"] = []string{"quality-eval"} }, false, 403, "tenant_unknown"},
		"objective of other":      {func(h map[string][]string) { h["x-llm-d-inference-objective"] = []string{"support-batch"} }, false, 403, "objective_denied"},
		"objective missing":       {func(h map[string][]string) { delete(h, "x-llm-d-inference-objective") }, false, 403, "objective_denied"},
		"objective repeated":      {func(h map[string][]string) { h["x-llm-d-inference-objective"] = []string{"support-chat", "support-chat"} }, false, 403, "objective_denied"},
		"uppercase header copies": {func(h map[string][]string) { h["X-LLM-D-INFERENCE-FAIRNESS-ID"] = []string{"support-ops"} }, false, 403, "tenant_missing"},
	}
	for name, c := range cases {
		t.Run(name, func(t *testing.T) {
			h := validHeaders("helpdesk", "support-chat", body)
			c.mutate(h)
			s, err := run(t, f, headersMsg(h, c.eos), bodyMsg(body, true))
			if err != nil {
				t.Fatal(err)
			}
			if len(s.sent) != 1 {
				t.Fatalf("want exactly one (immediate) response, got %d", len(s.sent))
			}
			code, details := immediateStatus(t, s)
			if code != c.want || details != "tenant_salt_"+c.reason {
				t.Fatalf("got %d %s, want %d %s", code, details, c.want, c.reason)
			}
		})
	}
}

func TestBodyPhaseRefusals(t *testing.T) {
	f := newFixture(t, 256, 5*time.Second)
	cases := map[string]struct {
		body   string
		tenant string
		want   int
		reason string
	}{
		"not JSON":           {`{"model":`, "helpdesk", 400, "body_malformed"},
		"array":              {`[{"model":"support-assistant"}]`, "helpdesk", 400, "body_malformed"},
		"trailing data":      {`{"model":"support-assistant","messages":[1]}{}`, "helpdesk", 400, "body_malformed"},
		"duplicate model":    {`{"model":"support-assistant","model":"other","messages":[1]}`, "helpdesk", 400, "body_malformed"},
		"escaped duplicate":  {`{"model":"support-assistant","model":"other","messages":[1]}`, "helpdesk", 400, "body_malformed"},
		"invalid UTF-8":      {"{\"model\":\"support-assistant\",\"messages\":[\"\xff\"]}", "helpdesk", 400, "body_malformed"},
		"model missing":      {`{"messages":[{"role":"user","content":"x"}]}`, "helpdesk", 400, "body_model_missing"},
		"model not string":   {`{"model":7,"messages":[1]}`, "helpdesk", 400, "body_model_invalid"},
		"model empty":        {`{"model":"","messages":[1]}`, "helpdesk", 400, "body_model_invalid"},
		"model not entitled": {`{"model":"support-assistant-ref-bf16","messages":[1]}`, "helpdesk", 403, "model_denied"},
		"adapter of other":   {`{"model":"support-assistant-summarizer-v2","messages":[1]}`, "helpdesk", 403, "model_denied"},
		"messages missing":   {`{"model":"support-assistant"}`, "helpdesk", 400, "body_messages_invalid"},
		"messages empty":     {`{"model":"support-assistant","messages":[]}`, "helpdesk", 400, "body_messages_invalid"},
		"messages object":    {`{"model":"support-assistant","messages":{}}`, "helpdesk", 400, "body_messages_invalid"},
		"too large":          {`{"model":"support-assistant","messages":["` + strings.Repeat("a", 300) + `"]}`, "helpdesk", 413, "body_too_large"},
	}
	for name, c := range cases {
		t.Run(name, func(t *testing.T) {
			in := []byte(c.body)
			h := validHeaders(c.tenant, "support-chat", in)
			delete(h, "content-length") // exercise the body-phase checks
			s, err := run(t, f, headersMsg(h, false), bodyMsg(in, true))
			if err != nil {
				t.Fatal(err)
			}
			code, details := immediateStatus(t, s)
			if code != c.want || details != "tenant_salt_"+c.reason {
				t.Fatalf("got %d %s, want %d %s", code, details, c.want, c.reason)
			}
		})
	}
}

func TestAdapterEntitlementAllowsListedAdapter(t *testing.T) {
	f := newFixture(t, 1<<20, 5*time.Second)
	in := []byte(`{"model":"support-assistant-summarizer-v2","messages":[{"role":"user","content":"x"}]}`)
	s, err := run(t, f, headersMsg(validHeaders("support-ops", "support-batch", in), false), bodyMsg(in, true))
	if err != nil {
		t.Fatal(err)
	}
	rewrittenBody(t, s)
}

func TestProtocolViolationsFailClosed(t *testing.T) {
	f := newFixture(t, 1<<20, 5*time.Second)
	in := []byte(`{"model":"support-assistant","messages":[1]}`)
	h := validHeaders("helpdesk", "support-chat", in)

	t.Run("body before headers", func(t *testing.T) {
		_, err := run(t, f, bodyMsg(in, true))
		if status.Code(err) != codes.FailedPrecondition {
			t.Fatalf("got %v", err)
		}
	})
	t.Run("headers twice", func(t *testing.T) {
		_, err := run(t, f, headersMsg(h, false), headersMsg(h, false))
		if status.Code(err) != codes.FailedPrecondition {
			t.Fatalf("got %v", err)
		}
	})
	t.Run("streamed chunk", func(t *testing.T) {
		s, err := run(t, f, headersMsg(h, false), bodyMsg(in[:10], false))
		if err != nil {
			t.Fatal(err)
		}
		if code, details := immediateStatus(t, s); code != 500 || details != "tenant_salt_processing_mode_unsupported" {
			t.Fatalf("got %d %s", code, details)
		}
	})
	t.Run("response phase", func(t *testing.T) {
		resp := &extprocv3.ProcessingRequest{Request: &extprocv3.ProcessingRequest_ResponseHeaders{ResponseHeaders: &extprocv3.HttpHeaders{}}}
		_, err := run(t, f, headersMsg(h, false), resp)
		if status.Code(err) != codes.FailedPrecondition {
			t.Fatalf("got %v", err)
		}
	})
	t.Run("request trailers", func(t *testing.T) {
		tr := &extprocv3.ProcessingRequest{Request: &extprocv3.ProcessingRequest_RequestTrailers{RequestTrailers: &extprocv3.HttpTrailers{}}}
		_, err := run(t, f, headersMsg(h, false), tr)
		if status.Code(err) != codes.FailedPrecondition {
			t.Fatalf("got %v", err)
		}
	})
}

func TestStreamTimeout(t *testing.T) {
	f := newFixture(t, 1<<20, 50*time.Millisecond)
	in := []byte(`{"model":"support-assistant","messages":[1]}`)
	s := &blockingStream{newStream(context.Background(), headersMsg(validHeaders("helpdesk", "support-chat", in), false))}
	start := time.Now()
	err := f.proc.Process(s)
	if status.Code(err) != codes.DeadlineExceeded {
		t.Fatalf("got %v", err)
	}
	if time.Since(start) > 2*time.Second {
		t.Fatal("timeout not enforced")
	}
}

func TestLogsCarryNoBodyOrSalt(t *testing.T) {
	f := newFixture(t, 1<<20, 5*time.Second)
	marker := "CONFIDENTIAL-CONTRACT-MARKER-7f3a"
	allowed := []byte(`{"model":"support-assistant","messages":[{"role":"user","content":"` + marker + `"}]}`)
	if _, err := run(t, f, headersMsg(validHeaders("contract-review", "support-documents", allowed), false), bodyMsg(allowed, true)); err != nil {
		t.Fatal(err)
	}
	denied := []byte(`{"model":"not-entitled","messages":[{"role":"user","content":"` + marker + `"}]}`)
	if _, err := run(t, f, headersMsg(validHeaders("contract-review", "support-documents", denied), false), bodyMsg(denied, true)); err != nil {
		t.Fatal(err)
	}
	malformed := []byte(`{"model":"` + marker)
	if _, err := run(t, f, headersMsg(validHeaders("contract-review", "support-documents", malformed), false), bodyMsg(malformed, true)); err != nil {
		t.Fatal(err)
	}
	logs := f.logs.String()
	if logs == "" {
		t.Fatal("expected decision logs")
	}
	for _, secret := range append([]string{marker, "not-entitled"}, f.salts["contract-review"], f.salts["helpdesk"]) {
		if strings.Contains(logs, secret) {
			t.Fatalf("logs contain a body value or a salt")
		}
	}
}

func TestImmediateResponseEchoesNothing(t *testing.T) {
	f := newFixture(t, 1<<20, 5*time.Second)
	in := []byte(`{"model":"evil<script>","messages":[1]}`)
	s, err := run(t, f, headersMsg(validHeaders("helpdesk", "support-chat", in), false), bodyMsg(in, true))
	if err != nil {
		t.Fatal(err)
	}
	ir := s.sent[len(s.sent)-1].GetImmediateResponse()
	if bytes.Contains(ir.GetBody(), []byte("evil")) {
		t.Fatal("error body echoes input")
	}
	var parsed map[string]map[string]string
	if err := json.Unmarshal(ir.GetBody(), &parsed); err != nil || parsed["error"]["code"] != "model_denied" {
		t.Fatalf("unexpected error body %s", ir.GetBody())
	}
}
