# request-recorder: what reached the backend

A test-only HTTP backend for the CPU lab. It stands where vLLM would, behind the lab route in [tests/security/lab](../../tests/security/lab/), answers with a fixed minimal chat completion (streaming or not), and records for each request:

- the method, path and query as received, so the gateway's rewrite is visible;
- every header, with `authorization`, `proxy-authorization`, `x-api-key` and `cookie` stored as SHA-256 only;
- the body's size and SHA-256, its top-level field names, the `model`, whether `kv_transfer_params` is present, and the SHA-256 of `cache_salt`.

It never stores a body or a salt. Records are kept in memory (`--keep`, default 1000) and served on a separate admin listener (`--admin-listen`, default `:8081`; `GET /records?marker=ID`, `DELETE /records`, `GET /healthz`), which the lab reads through `kubectl port-forward` and which the gateway does not route to. The header `x-di-test-id` correlates a test request with its record.

```bash
# shellcheck disable=SC2164 # '|| exit' would close an interactive shell
cd security/request-recorder
go vet ./...
go test -race -count=1 ./...
```

Dependencies: Go standard library only (Go 1.26.4). Validation status: static-validated (4 unit tests with `httptest`). Built and run on the CPU lab on 15 December 2026 for the case `security-body-rewrite-reaches-backend`. Never deploy it where real traffic can reach it. Cost: none. Cleanup: delete the lab Deployment.
