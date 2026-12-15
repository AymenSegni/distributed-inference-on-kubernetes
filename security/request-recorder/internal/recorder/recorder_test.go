package recorder

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func sha(s string) string {
	sum := sha256.Sum256([]byte(s))
	return hex.EncodeToString(sum[:])
}

func post(t *testing.T, url, body string, headers map[string]string) *http.Response {
	t.Helper()
	req, _ := http.NewRequest(http.MethodPost, url, strings.NewReader(body))
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = resp.Body.Close() })
	return resp
}

func records(t *testing.T, adminURL, marker string) []Record {
	t.Helper()
	resp, err := http.Get(adminURL + "/records?marker=" + marker)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	var out []Record
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		t.Fatal(err)
	}
	return out
}

func TestRecordsWhatArrives(t *testing.T) {
	store := NewStore(10)
	backend := httptest.NewServer(Backend(store, "inference", 1<<20))
	defer backend.Close()
	admin := httptest.NewServer(Admin(store))
	defer admin.Close()

	salt := "4f1c" + strings.Repeat("0", 60)
	body := `{"model":"support-assistant","messages":[{"role":"user","content":"SECRET-PROMPT"}],"cache_salt":"` + salt + `"}`
	resp := post(t, backend.URL+"/v1/chat/completions", body, map[string]string{
		MarkerHeader:                    "case-1",
		"Content-Type":                  "application/json",
		"Authorization":                 "Bearer synthetic-token",
		"X-Llm-D-Inference-Fairness-Id": "helpdesk",
	})
	if resp.StatusCode != 200 {
		t.Fatalf("status %d", resp.StatusCode)
	}

	got := records(t, admin.URL, "case-1")
	if len(got) != 1 {
		t.Fatalf("want 1 record, got %d", len(got))
	}
	r := got[0]
	if r.Method != "POST" || r.Path != "/v1/chat/completions" || r.Listener != "inference" {
		t.Fatalf("request line: %+v", r)
	}
	if r.BodySHA256 != sha(body) || r.BodyBytes != len(body) {
		t.Fatal("body digest wrong")
	}
	if !r.CacheSaltPresent || r.CacheSaltSHA256 != sha(salt) || r.KVTransferParamsSet {
		t.Fatalf("salt or KV fields wrong: %+v", r)
	}
	if r.Model != "support-assistant" || strings.Join(r.TopLevelFields, ",") != "cache_salt,messages,model" {
		t.Fatalf("fields: %+v", r)
	}
	var fairness, auth Header
	for _, h := range r.Headers {
		switch h.Name {
		case "x-llm-d-inference-fairness-id":
			fairness = h
		case "authorization":
			auth = h
		}
	}
	if fairness.Value != "helpdesk" {
		t.Fatal("fairness header not recorded")
	}
	if auth.Value != "" || auth.SHA256 != sha("Bearer synthetic-token") {
		t.Fatal("authorization must be stored as a digest only")
	}
	raw, _ := json.Marshal(got)
	for _, secret := range []string{"SECRET-PROMPT", salt, "synthetic-token"} {
		if strings.Contains(string(raw), secret) {
			t.Fatalf("records expose %q", secret)
		}
	}
}

func TestKVFieldsAndNonJSON(t *testing.T) {
	store := NewStore(10)
	backend := httptest.NewServer(Backend(store, "direct", 1<<20))
	defer backend.Close()
	post(t, backend.URL+"/v1/chat/completions", `{"model":"m","kv_transfer_params":{"x":1}}`, map[string]string{MarkerHeader: "kv"})
	post(t, backend.URL+"/tokenize", `not json`, map[string]string{MarkerHeader: "raw"})
	kv := store.Find("kv")
	if len(kv) != 1 || !kv[0].KVTransferParamsSet || kv[0].CacheSaltPresent || kv[0].Listener != "direct" {
		t.Fatalf("kv record: %+v", kv)
	}
	raw := store.Find("raw")
	if len(raw) != 1 || raw[0].BodyIsJSONObject || raw[0].Path != "/tokenize" {
		t.Fatalf("raw record: %+v", raw)
	}
}

func TestStreamingResponseAndLimits(t *testing.T) {
	store := NewStore(2)
	backend := httptest.NewServer(Backend(store, "inference", 64))
	defer backend.Close()
	resp := post(t, backend.URL+"/v1/chat/completions", `{"model":"m","stream":true}`, nil)
	b, _ := io.ReadAll(resp.Body)
	if resp.Header.Get("Content-Type") != "text/event-stream" || !strings.HasSuffix(string(b), "data: [DONE]\n\n") {
		t.Fatalf("stream response: %q", b)
	}
	if resp := post(t, backend.URL+"/x", strings.Repeat("a", 65), nil); resp.StatusCode != http.StatusRequestEntityTooLarge {
		t.Fatalf("oversized body: %d", resp.StatusCode)
	}
	for i := 0; i < 5; i++ {
		post(t, backend.URL+"/x", "{}", nil)
	}
	if n := len(store.Find("")); n != 2 {
		t.Fatalf("ring must keep 2 records, has %d", n)
	}
}

func TestAdminReset(t *testing.T) {
	store := NewStore(10)
	store.add(Record{Marker: "a"})
	admin := httptest.NewServer(Admin(store))
	defer admin.Close()
	req, _ := http.NewRequest(http.MethodDelete, admin.URL+"/records", nil)
	resp, err := http.DefaultClient.Do(req)
	if err != nil || resp.StatusCode != http.StatusNoContent {
		t.Fatalf("reset: %v %v", resp, err)
	}
	resp.Body.Close()
	if len(store.Find("")) != 0 {
		t.Fatal("records survived reset")
	}
	if r, _ := http.Get(admin.URL + "/healthz"); r.StatusCode != 200 {
		t.Fatal("healthz")
	}
}
