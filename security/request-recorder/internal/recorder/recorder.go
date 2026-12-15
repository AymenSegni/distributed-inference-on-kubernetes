// Package recorder is a TEST-ONLY inference backend for the CPU lab. It stands
// where vLLM would, answers with a minimal OpenAI-shaped response, and records
// what reached it after the gateway and the tenant-salt processor: the request
// line, the headers and digests of the body. It never stores the body itself,
// and it stores credentials and the cache salt only as SHA-256 digests.
//
// Provenance: composed for DI-OPERATE-01 (spec 5.1, "a request-recording
// simulator or fixture with synthetic data"). Validation status:
// static-validated (unit tests). Not run on a cluster.
package recorder

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"sort"
	"strings"
	"sync"
	"time"
)

// MarkerHeader correlates a test request with its record. The gateway does not
// strip it, and it carries no authority.
const MarkerHeader = "x-di-test-id"

// Headers stored only as digests.
var digestOnly = map[string]bool{
	"authorization":       true,
	"proxy-authorization": true,
	"x-api-key":           true,
	"cookie":              true,
}

// Header is one received header. Sensitive values are replaced by a digest.
type Header struct {
	Name   string `json:"name"`
	Value  string `json:"value,omitempty"`
	SHA256 string `json:"sha256,omitempty"`
}

// Record is what reached the backend for one request.
type Record struct {
	Seq                 uint64   `json:"seq"`
	ReceivedAt          string   `json:"received_at"`
	Listener            string   `json:"listener"`
	Method              string   `json:"method"`
	Path                string   `json:"path"`
	Marker              string   `json:"marker"`
	Headers             []Header `json:"headers"`
	BodyBytes           int      `json:"body_bytes"`
	BodySHA256          string   `json:"body_sha256"`
	BodyIsJSONObject    bool     `json:"body_is_json_object"`
	TopLevelFields      []string `json:"top_level_fields"`
	Model               string   `json:"model,omitempty"`
	CacheSaltPresent    bool     `json:"cache_salt_present"`
	CacheSaltSHA256     string   `json:"cache_salt_sha256,omitempty"`
	KVTransferParamsSet bool     `json:"kv_transfer_params_present"`
}

// Store is a bounded, concurrency-safe ring of records.
type Store struct {
	mu      sync.Mutex
	records []Record
	limit   int
	seq     uint64
	now     func() time.Time
}

// NewStore keeps at most limit records; older ones are dropped.
func NewStore(limit int) *Store {
	return &Store{limit: limit, now: time.Now}
}

func (s *Store) add(r Record) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.seq++
	r.Seq = s.seq
	r.ReceivedAt = s.now().UTC().Format(time.RFC3339Nano)
	s.records = append(s.records, r)
	if len(s.records) > s.limit {
		s.records = s.records[len(s.records)-s.limit:]
	}
}

// Find returns the records with the marker, or all records when marker is "".
func (s *Store) Find(marker string) []Record {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []Record{}
	for _, r := range s.records {
		if marker == "" || r.Marker == marker {
			out = append(out, r)
		}
	}
	return out
}

// Reset drops every record.
func (s *Store) Reset() {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.records = nil
}

func digest(b []byte) string {
	sum := sha256.Sum256(b)
	return hex.EncodeToString(sum[:])
}

// Backend returns the handler for the inference listener. listener names it in
// records, so a test can tell the gateway path from a direct connection.
func Backend(store *Store, listener string, maxBody int64) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxBody))
		if err != nil {
			var tooLarge *http.MaxBytesError
			if errors.As(err, &tooLarge) {
				http.Error(w, "body too large", http.StatusRequestEntityTooLarge)
				return
			}
			http.Error(w, "read error", http.StatusBadRequest)
			return
		}
		rec := Record{
			Listener:   listener,
			Method:     r.Method,
			Path:       r.URL.RequestURI(),
			Marker:     r.Header.Get(MarkerHeader),
			BodyBytes:  len(body),
			BodySHA256: digest(body),
		}
		names := make([]string, 0, len(r.Header))
		for name := range r.Header {
			names = append(names, name)
		}
		sort.Strings(names)
		for _, name := range names {
			lower := strings.ToLower(name)
			for _, v := range r.Header.Values(name) {
				if digestOnly[lower] {
					rec.Headers = append(rec.Headers, Header{Name: lower, SHA256: digest([]byte(v))})
				} else {
					rec.Headers = append(rec.Headers, Header{Name: lower, Value: v})
				}
			}
		}
		if r.Host != "" {
			rec.Headers = append(rec.Headers, Header{Name: ":authority", Value: r.Host})
		}

		stream := false
		var fields map[string]json.RawMessage
		if json.Unmarshal(body, &fields) == nil && fields != nil {
			rec.BodyIsJSONObject = true
			for k := range fields {
				rec.TopLevelFields = append(rec.TopLevelFields, k)
			}
			sort.Strings(rec.TopLevelFields)
			_ = json.Unmarshal(fields["model"], &rec.Model)
			if raw, ok := fields["cache_salt"]; ok {
				rec.CacheSaltPresent = true
				var salt string
				if json.Unmarshal(raw, &salt) == nil {
					rec.CacheSaltSHA256 = digest([]byte(salt))
				} else {
					rec.CacheSaltSHA256 = digest(raw)
				}
			}
			_, rec.KVTransferParamsSet = fields["kv_transfer_params"]
			_ = json.Unmarshal(fields["stream"], &stream)
		}
		store.add(rec)
		respond(w, rec.Model, stream)
	})
}

// respond writes a fixed, minimal chat completion. Its content is constant so
// that it can never reflect request data.
func respond(w http.ResponseWriter, model string, stream bool) {
	if model == "" {
		model = "recorder"
	}
	if stream {
		w.Header().Set("Content-Type", "text/event-stream")
		chunk, _ := json.Marshal(map[string]any{
			"id": "rec-0", "object": "chat.completion.chunk", "model": model,
			"choices": []map[string]any{{"index": 0, "delta": map[string]string{"content": "ok"}, "finish_reason": "stop"}},
		})
		var buf bytes.Buffer
		buf.WriteString("data: ")
		buf.Write(chunk)
		buf.WriteString("\n\ndata: [DONE]\n\n")
		_, _ = w.Write(buf.Bytes())
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]any{
		"id": "rec-0", "object": "chat.completion", "model": model,
		"choices": []map[string]any{{"index": 0, "message": map[string]string{"role": "assistant", "content": "ok"}, "finish_reason": "stop"}},
		"usage":   map[string]int{"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
	})
}

// Admin returns the handler for the records listener, which must not be
// reachable through the gateway.
func Admin(store *Store) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte("ok\n"))
	})
	mux.HandleFunc("GET /records", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(store.Find(r.URL.Query().Get("marker")))
	})
	mux.HandleFunc("DELETE /records", func(w http.ResponseWriter, _ *http.Request) {
		store.Reset()
		w.WriteHeader(http.StatusNoContent)
	})
	return mux
}
