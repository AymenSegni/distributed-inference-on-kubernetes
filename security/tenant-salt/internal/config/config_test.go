package config

import (
	"crypto/rand"
	"encoding/hex"
	"errors"
	"os"
	"strings"
	"testing"
)

func salt(t *testing.T) string {
	t.Helper()
	b := make([]byte, SaltBytes)
	if _, err := rand.Read(b); err != nil {
		t.Fatal(err)
	}
	return hex.EncodeToString(b)
}

const doc = `{
  "schema_version": 1,
  "fairness_header": "x-llm-d-inference-fairness-id",
  "objective_header": "x-llm-d-inference-objective",
  "max_body_bytes": 4194304,
  "routes": {"/support/support-assistant/v1/chat/completions": "chat-completions"},
  "strip_fields": ["kv_transfer_params"],
  "tenants": {
    "helpdesk": {"objectives": ["support-chat"], "models": ["support-assistant"]},
    "support-ops": {"objectives": ["support-batch"], "models": ["support-assistant"]}
  }
}`

func TestParseValid(t *testing.T) {
	salts := map[string]string{"helpdesk": salt(t), "support-ops": strings.ToUpper(salt(t))}
	cfg, err := Parse([]byte(doc), func(id string) ([]byte, error) { return []byte(salts[id]), nil })
	if err != nil {
		t.Fatal(err)
	}
	if got, ok := cfg.Lookup("support-ops"); !ok || got != strings.ToLower(salts["support-ops"]) {
		t.Fatal("salt not normalized to lowercase hex")
	}
	if !cfg.ModelAllowed("helpdesk", "support-assistant") || cfg.ModelAllowed("helpdesk", "other") {
		t.Fatal("model entitlement wrong")
	}
	if cfg.ObjectiveAllowed("helpdesk", "support-batch") {
		t.Fatal("objective entitlement wrong")
	}
	if _, ok := cfg.Lookup("nobody"); ok {
		t.Fatal("unknown tenant resolved")
	}
}

func TestParseRejects(t *testing.T) {
	good := func(string) ([]byte, error) { return []byte(salt(t)), nil }
	cases := map[string]struct {
		doc  string
		read func(string) ([]byte, error)
	}{
		"unknown field":        {strings.Replace(doc, `"schema_version": 1,`, `"schema_version": 1, "fail_open": true,`, 1), good},
		"schema version":       {strings.Replace(doc, `"schema_version": 1`, `"schema_version": 2`, 1), good},
		"no kv strip":          {strings.Replace(doc, `["kv_transfer_params"]`, `[]`, 1), good},
		"strip cache_salt":     {strings.Replace(doc, `["kv_transfer_params"]`, `["kv_transfer_params","cache_salt"]`, 1), good},
		"route with query":     {strings.Replace(doc, `completions": "chat`, `completions?x=1": "chat`, 1), good},
		"unknown operation":    {strings.Replace(doc, `"chat-completions"`, `"embeddings"`, 1), good},
		"zero body limit":      {strings.Replace(doc, `4194304`, `0`, 1), good},
		"huge body limit":      {strings.Replace(doc, `4194304`, `1073741824`, 1), good},
		"same header":          {strings.Replace(doc, `x-llm-d-inference-objective`, `x-llm-d-inference-fairness-id`, 1), good},
		"bad tenant id":        {strings.Replace(doc, `"helpdesk"`, `"Help_Desk"`, 1), good},
		"no models":            {strings.Replace(doc, `"models": ["support-assistant"]}`, `"models": []}`, 1), good},
		"trailing data":        {doc + `{}`, good},
		"missing salt":         {doc, func(id string) ([]byte, error) { return nil, errors.New("no file") }},
		"short salt":           {doc, func(string) ([]byte, error) { return []byte("abcd"), nil }},
		"non-hex salt":         {doc, func(string) ([]byte, error) { return []byte(strings.Repeat("zz", SaltBytes)), nil }},
		"shared salt":          {doc, func(string) ([]byte, error) { return []byte(strings.Repeat("ab", SaltBytes)), nil }},
		"empty tenants object": {strings.Replace(doc, doc[strings.Index(doc, `"tenants"`):], `"tenants": {}}`, 1), good},
	}
	for name, c := range cases {
		t.Run(name, func(t *testing.T) {
			if _, err := Parse([]byte(c.doc), c.read); err == nil {
				t.Fatal("accepted")
			}
		})
	}
}

func TestErrorsNeverCarrySaltContents(t *testing.T) {
	secret := strings.Repeat("q", 2*SaltBytes) // wrong alphabet, so it is rejected
	_, err := Parse([]byte(doc), func(string) ([]byte, error) { return []byte(secret), nil })
	if err == nil || strings.Contains(err.Error(), secret) {
		t.Fatalf("error must not echo the salt file: %v", err)
	}
}

// The example shipped in testdata, which manifests/09-security embeds in the
// tenant-salt ConfigMap, must load.
func TestShippedExampleLoads(t *testing.T) {
	raw, err := os.ReadFile("../../testdata/entitlements.example.json")
	if err != nil {
		t.Fatal(err)
	}
	salts := map[string]string{}
	cfg, err := Parse(raw, func(id string) ([]byte, error) {
		salts[id] = salt(t)
		return []byte(salts[id]), nil
	})
	if err != nil {
		t.Fatal(err)
	}
	if got := strings.Join(cfg.TenantIDs(), ","); got != "contract-review,helpdesk,support-ops" {
		t.Fatalf("tenants: %s", got)
	}
}
