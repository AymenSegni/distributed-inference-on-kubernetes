// Provenance: composed for DI-OPERATE-01 (Part 9, Step 3). Field names from
// vLLM v0.34.0 vllm/entrypoints/openai/chat_completion/protocol.py (cache_salt,
// kv_transfer_params). Validation status: static-validated (unit tests).
package processor

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"unicode/utf8"

	"github.com/AymenSegni/distributed-inference-on-kubernetes/security/tenant-salt/internal/config"
)

const maxModelNameBytes = 256

type field struct {
	key string
	raw json.RawMessage
}

// errMalformed is the only error parseObject returns; callers map it to 400
// without echoing any part of the input.
var errMalformed = errors.New("malformed request body")

// parseObject reads exactly one top-level JSON object and returns its members
// in input order. It rejects invalid UTF-8, non-object documents, duplicate
// member names (after unescaping) and trailing data, so that the processor and
// the engine cannot disagree about which value a field has.
func parseObject(body []byte) ([]field, error) {
	if !utf8.Valid(body) {
		return nil, errMalformed
	}
	dec := json.NewDecoder(bytes.NewReader(body))
	dec.UseNumber()
	tok, err := dec.Token()
	if err != nil {
		return nil, errMalformed
	}
	if d, ok := tok.(json.Delim); !ok || d != '{' {
		return nil, errMalformed
	}
	var fields []field
	seen := map[string]struct{}{}
	for dec.More() {
		tok, err := dec.Token()
		if err != nil {
			return nil, errMalformed
		}
		key, ok := tok.(string)
		if !ok {
			return nil, errMalformed
		}
		if _, dup := seen[key]; dup {
			return nil, errMalformed
		}
		seen[key] = struct{}{}
		var raw json.RawMessage
		if err := dec.Decode(&raw); err != nil {
			return nil, errMalformed
		}
		fields = append(fields, field{key: key, raw: raw})
	}
	if tok, err := dec.Token(); err != nil || tok != json.Delim('}') {
		return nil, errMalformed
	}
	if _, err := dec.Token(); !errors.Is(err, io.EOF) {
		return nil, errMalformed
	}
	return fields, nil
}

func lookup(fields []field, key string) (json.RawMessage, bool) {
	for _, f := range fields {
		if f.key == key {
			return f.raw, true
		}
	}
	return nil, false
}

// rewrite validates the request body for the operation and the tenant, then
// returns the body with the strip fields and any client cache_salt removed and
// the tenant's salt appended. Every other member is kept byte for byte.
func rewrite(cfg *config.Config, op config.Operation, tenant, salt string, body []byte) ([]byte, *denial) {
	fields, err := parseObject(body)
	if err != nil {
		return nil, deny(400, "body_malformed")
	}

	rawModel, ok := lookup(fields, "model")
	if !ok {
		return nil, deny(400, "body_model_missing")
	}
	var model string
	if err := json.Unmarshal(rawModel, &model); err != nil || model == "" || len(model) > maxModelNameBytes {
		return nil, deny(400, "body_model_invalid")
	}
	if !cfg.ModelAllowed(tenant, model) {
		return nil, deny(403, "model_denied")
	}

	switch op {
	case config.OpChatCompletions:
		raw, ok := lookup(fields, "messages")
		var messages []json.RawMessage
		if !ok || json.Unmarshal(raw, &messages) != nil || len(messages) == 0 {
			return nil, deny(400, "body_messages_invalid")
		}
	case config.OpCompletions:
		raw, ok := lookup(fields, "prompt")
		if !ok || !nonEmptyPrompt(raw) {
			return nil, deny(400, "body_prompt_invalid")
		}
	default:
		return nil, deny(500, "operation_unknown")
	}

	drop := map[string]struct{}{"cache_salt": {}}
	for _, f := range cfg.StripFields {
		drop[f] = struct{}{}
	}

	var out bytes.Buffer
	out.Grow(len(body) + 96)
	out.WriteByte('{')
	first := true
	write := func(key string, raw []byte) {
		if !first {
			out.WriteByte(',')
		}
		first = false
		k, _ := json.Marshal(key) // a string always marshals
		out.Write(k)
		out.WriteByte(':')
		out.Write(raw)
	}
	for _, f := range fields {
		if _, skip := drop[f.key]; skip {
			continue
		}
		write(f.key, f.raw)
	}
	saltJSON, _ := json.Marshal(salt)
	write("cache_salt", saltJSON)
	out.WriteByte('}')
	return out.Bytes(), nil
}

func nonEmptyPrompt(raw json.RawMessage) bool {
	var s string
	if json.Unmarshal(raw, &s) == nil {
		return s != ""
	}
	var list []json.RawMessage
	if json.Unmarshal(raw, &list) == nil {
		return len(list) > 0
	}
	return false
}
