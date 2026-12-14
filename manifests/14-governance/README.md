# Part 14 manifests: placement and admission

| File | What it does | Form |
| --- | --- | --- |
| [contract-review-pool.yaml](contract-review-pool.yaml) | A dedicated, aggregated `LLMInferenceService` for `contract-review`: GPU prefix cache only, no connector, no KV events, no NIXL, no generated route | Composed |
| [no-prompt-logging.yaml](no-prompt-logging.yaml) | Part 14's admission policy, extended to presets (`llminferenceserviceconfigs`), worker templates, init containers, `VLLM_SERVER_DEV_MODE` and arguments taken from `valueFrom` | Derived |
| [volatile-cache-pools.yaml](volatile-cache-pools.yaml) | Rejects any KV connector, KV events or prefill role on a pool labeled `governance.dik8s.io/cache-persistence: volatile` | Composed |

Composition: B1 (proposed). Validation status: design. All three files validate with kubeconform (`-strict`, core schemas for Kubernetes 1.33.0 and the repository's pinned KServe v0.21.0 CRD). The CEL expressions have not been evaluated by an API server. `governance/govtools/placement.py` applies the same rules in Python and is unit-tested (`scripts/test-governance.sh`). Nothing has been applied to a cluster.

## Apply order

The admission policies first, then the pool. The route that sends `contract-review` to `support-assistant-contract-review-inference-pool` belongs to the tenant routes in `manifests/09-security`; check it with `python -m govtools placement --httproutes FILE`.

## Cost and cleanup

The admission policies cost nothing. The pool holds one GPU while it exists; `kubectl delete llminferenceservice support-assistant-contract-review -n support` releases it. Deleting the pool replaces nothing else and is not erasure of what its GPU memory held; see `governance/data-inventory.yaml`.
