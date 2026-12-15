# tenant-salt: the body processor for Part 9, Step 3

An Envoy external processor (ext_proc v3, gRPC) that Envoy Gateway calls for every request on the inference route. For each request it:

- requires `POST`, an exact configured path with no query string, `application/json`, and a declared length within the limit;
- takes the tenant from the fairness header (`x-llm-d-inference-fairness-id`) and the objective from `x-llm-d-inference-objective`, both set by the gateway from verified credentials; refuses a missing, repeated or unknown tenant, or an objective the tenant is not entitled to (403);
- parses the buffered body as exactly one JSON object, refusing invalid UTF-8, duplicate member names, trailing data and missing `model`, `messages` or `prompt` (400), and a body above the limit (413);
- refuses a `model` the tenant is not entitled to; an adapter is a model name and must be listed (403);
- removes `kv_transfer_params`, replaces any client `cache_salt` with the tenant's 256-bit salt, keeps every other member byte for byte, and sets `content-length` to the new size;
- answers every refusal with an immediate response that names a reason code and echoes nothing;
- fails closed: an unexpected phase, a streamed chunk or a stream that exceeds `--stream-timeout` ends the request, and the policy sets `failOpen: false`.

It logs decisions and reason codes, never bodies, header values or salts. The salt is a cache-sharing scope, not isolation.

## Envoy behavior it relies on

Read at the pinned tags, not observed on a gateway:

| Behavior | Source |
| --- | --- |
| Request headers are sent whenever `processingMode.request` is set; `body: Buffered` becomes `BUFFERED` | Envoy Gateway v1.8.1 `internal/xds/translator/extproc.go`, `internal/gatewayapi/envoyextensionpolicy.go` |
| ext_proc filters run at position 100 and up: after API key (6) and JWT (9), before authorization (301) and the rate limits (302, 303) | Envoy Gateway v1.8.1 `internal/xds/translator/httpfilters.go` |
| Header values arrive in `raw_value`; `set_headers` values are read from `raw_value` | Envoy v1.38.1 `source/extensions/filters/http/ext_proc/mutation_utils.cc` |
| In buffered mode with headers sent, a body response's header mutation is applied first, then a `content-length` that differs from the new body fails the request | Envoy v1.38.1 `processor_state.cc` (`handleBufferedBodyCallback`, `validateContentLength`) |

Because authorization and the rate limit run after the processor, authenticated requests that will be refused later still reach it. What the Endpoint Picker and vLLM receive is a CPU-lab check (`security-body-rewrite-reaches-backend` in [tests/security](../../tests/security/)).

## Configuration

- `--entitlements`: JSON, as in [testdata/entitlements.example.json](testdata/entitlements.example.json), mounted from the ConfigMap in [manifests/09-security/50-tenant-salt.yaml](../../manifests/09-security/50-tenant-salt.yaml). Unknown fields, a missing `kv_transfer_params` strip entry or a body limit above 16 MiB are refused at start.
- `--salt-dir`: one file per tenant, 64 hex characters (256 bits), from a Secret synced by External Secrets. Two tenants with the same salt are refused. Never commit salts; tests generate them.
- `--stream-timeout` (default 5s), `--max-concurrent-streams`, `--tls-cert` and `--tls-key` (plaintext when empty; NetworkPolicy admits only the gateway's proxies on 9000).
- Health: gRPC health for `""` and `envoy.service.ext_proc.v3.ExternalProcessor`, NOT_SERVING until the configuration is loaded and again on SIGTERM.

`cmd/fault-processor` is a separate, test-only server that answers with the wrong phase, a bad length, never, or an error. The failure exercises `tenant-processor-timeout` and `tenant-processor-malformed` (operations/failure-contract.yaml) can deploy it in place of tenant-salt to test fail-closed behavior. It is never part of the tenant-salt image.

## Build and test

```bash
# shellcheck disable=SC2164 # '|| exit' would close an interactive shell
cd security/tenant-salt
go vet ./...
go test -race -count=1 ./...
```

Pins: Go 1.26.4, `github.com/envoyproxy/go-control-plane/envoy` v1.38.0, `google.golang.org/grpc` v1.84.0 (later grpc releases require an untagged go-control-plane pseudo-version; v1.84.0 postdates the September 2026 grpc-go advisories). [Dockerfile](Dockerfile) bases: `golang:1.26.4-bookworm` and `gcr.io/distroless/static-debian12:nonroot`, both by digest. The image has not been built.

Validation status: static-validated, 77 unit tests and subtests (fake processing stream and an in-memory gRPC server). Run with Envoy Gateway v1.8.1 on the CPU lab on 15 December 2026, where the security cases for identity, entitlements, malformed and oversized bodies and the body at the backend passed. Cost: none. Cleanup: none.
