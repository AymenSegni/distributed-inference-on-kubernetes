// Package config loads the tenant-salt entitlement map and the per-tenant
// salts. Loading is all-or-nothing: any missing, malformed or weak value makes
// Load return an error, and the server never reports SERVING.
//
// Provenance: composed for DI-OPERATE-01 (Part 9, Step 3). Validation status:
// static-validated by the unit tests in this module; not integration-validated.
package config

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
)

// SaltBytes is the size of every tenant salt: 256 bits, hex-encoded on disk.
const SaltBytes = 32

// Hard upper bound on the configurable body limit. Envoy buffers the whole
// body before it calls the processor, so the limit also bounds memory.
const maxBodyLimit = 16 << 20

var (
	tenantPattern = regexp.MustCompile(`^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$`)
	headerPattern = regexp.MustCompile(`^[a-z0-9][a-z0-9-]*$`)
	fieldPattern  = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_]*$`)
)

// Operation is the kind of inference request a route serves. It decides which
// body fields are required.
type Operation string

const (
	OpChatCompletions Operation = "chat-completions"
	OpCompletions     Operation = "completions"
)

// Tenant is one entitlement entry. A tenant may use only the listed objectives
// and model names; an adapter is a model name and must be listed explicitly.
type Tenant struct {
	Objectives []string `json:"objectives"`
	Models     []string `json:"models"`
}

// File is the JSON document mounted from a ConfigMap.
type File struct {
	SchemaVersion   int                  `json:"schema_version"`
	FairnessHeader  string               `json:"fairness_header"`
	ObjectiveHeader string               `json:"objective_header"`
	MaxBodyBytes    int64                `json:"max_body_bytes"`
	Routes          map[string]Operation `json:"routes"`
	StripFields     []string             `json:"strip_fields"`
	Tenants         map[string]Tenant    `json:"tenants"`
}

// Config is the validated, immutable runtime configuration.
type Config struct {
	FairnessHeader  string
	ObjectiveHeader string
	MaxBodyBytes    int64
	Routes          map[string]Operation
	StripFields     []string
	tenants         map[string]tenantEntry
}

type tenantEntry struct {
	objectives map[string]struct{}
	models     map[string]struct{}
	salt       string // hex, never logged
}

// TenantIDs returns the configured tenant IDs in sorted order.
func (c *Config) TenantIDs() []string {
	ids := make([]string, 0, len(c.tenants))
	for id := range c.tenants {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	return ids
}

// Lookup returns the salt and whether the tenant exists.
func (c *Config) Lookup(tenant string) (salt string, ok bool) {
	t, ok := c.tenants[tenant]
	if !ok {
		return "", false
	}
	return t.salt, true
}

// ObjectiveAllowed reports whether the tenant may use the objective.
func (c *Config) ObjectiveAllowed(tenant, objective string) bool {
	t, ok := c.tenants[tenant]
	if !ok {
		return false
	}
	_, ok = t.objectives[objective]
	return ok
}

// ModelAllowed reports whether the tenant may call the model or adapter name.
func (c *Config) ModelAllowed(tenant, model string) bool {
	t, ok := c.tenants[tenant]
	if !ok {
		return false
	}
	_, ok = t.models[model]
	return ok
}

// Load reads the entitlement file and one salt file per tenant from saltDir.
func Load(entitlementsPath, saltDir string) (*Config, error) {
	raw, err := os.ReadFile(entitlementsPath)
	if err != nil {
		return nil, fmt.Errorf("read entitlements: %w", err)
	}
	return Parse(raw, func(tenant string) ([]byte, error) {
		return os.ReadFile(filepath.Join(saltDir, tenant))
	})
}

// Parse validates an entitlement document. readSalt returns the salt file for
// a tenant; it is a parameter so that tests need no files.
func Parse(raw []byte, readSalt func(tenant string) ([]byte, error)) (*Config, error) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	var f File
	if err := dec.Decode(&f); err != nil {
		return nil, fmt.Errorf("parse entitlements: %w", err)
	}
	if dec.More() {
		return nil, errors.New("parse entitlements: trailing data")
	}
	if f.SchemaVersion != 1 {
		return nil, fmt.Errorf("entitlements: unsupported schema_version %d", f.SchemaVersion)
	}
	for name, h := range map[string]string{"fairness_header": f.FairnessHeader, "objective_header": f.ObjectiveHeader} {
		if !headerPattern.MatchString(h) {
			return nil, fmt.Errorf("entitlements: %s must be a lowercase header name", name)
		}
	}
	if f.FairnessHeader == f.ObjectiveHeader {
		return nil, errors.New("entitlements: fairness_header and objective_header must differ")
	}
	if f.MaxBodyBytes <= 0 || f.MaxBodyBytes > maxBodyLimit {
		return nil, fmt.Errorf("entitlements: max_body_bytes must be in 1..%d", maxBodyLimit)
	}
	if len(f.Routes) == 0 {
		return nil, errors.New("entitlements: at least one route is required")
	}
	for path, op := range f.Routes {
		if !strings.HasPrefix(path, "/") || strings.ContainsAny(path, "?#%") || strings.Contains(path, "//") || strings.Contains(path, "/../") || strings.HasSuffix(path, "/..") {
			return nil, fmt.Errorf("entitlements: route %q must be an absolute, normalized path without query", path)
		}
		if op != OpChatCompletions && op != OpCompletions {
			return nil, fmt.Errorf("entitlements: route %q has unknown operation %q", path, op)
		}
	}
	strip := map[string]struct{}{}
	for _, field := range f.StripFields {
		if !fieldPattern.MatchString(field) || field == "cache_salt" || field == "model" {
			return nil, fmt.Errorf("entitlements: strip_fields entry %q is not allowed", field)
		}
		strip[field] = struct{}{}
	}
	if _, ok := strip["kv_transfer_params"]; !ok {
		return nil, errors.New("entitlements: strip_fields must include kv_transfer_params")
	}
	if len(f.Tenants) == 0 {
		return nil, errors.New("entitlements: at least one tenant is required")
	}

	cfg := &Config{
		FairnessHeader:  f.FairnessHeader,
		ObjectiveHeader: f.ObjectiveHeader,
		MaxBodyBytes:    f.MaxBodyBytes,
		Routes:          f.Routes,
		StripFields:     append([]string(nil), f.StripFields...),
		tenants:         map[string]tenantEntry{},
	}
	seenSalts := map[string]string{}
	for id, t := range f.Tenants {
		if !tenantPattern.MatchString(id) {
			return nil, fmt.Errorf("entitlements: tenant ID %q is not a DNS label", id)
		}
		if len(t.Objectives) == 0 || len(t.Models) == 0 {
			return nil, fmt.Errorf("entitlements: tenant %q needs at least one objective and one model", id)
		}
		entry := tenantEntry{objectives: set(t.Objectives), models: set(t.Models)}
		if _, empty := entry.objectives[""]; empty {
			return nil, fmt.Errorf("entitlements: tenant %q has an empty objective", id)
		}
		if _, empty := entry.models[""]; empty {
			return nil, fmt.Errorf("entitlements: tenant %q has an empty model", id)
		}
		rawSalt, err := readSalt(id)
		if err != nil {
			// The error names the tenant only; it never carries file contents.
			return nil, fmt.Errorf("salt for tenant %q: unreadable", id)
		}
		salt := strings.TrimSpace(string(rawSalt))
		decoded, err := hex.DecodeString(salt)
		if err != nil || len(decoded) != SaltBytes {
			return nil, fmt.Errorf("salt for tenant %q: must be %d bytes, hex-encoded", id, SaltBytes)
		}
		salt = strings.ToLower(salt)
		if other, dup := seenSalts[salt]; dup {
			return nil, fmt.Errorf("salt for tenant %q: identical to the salt of tenant %q", id, other)
		}
		seenSalts[salt] = id
		entry.salt = salt
		cfg.tenants[id] = entry
	}
	return cfg, nil
}

func set(values []string) map[string]struct{} {
	out := make(map[string]struct{}, len(values))
	for _, v := range values {
		out[v] = struct{}{}
	}
	return out
}
