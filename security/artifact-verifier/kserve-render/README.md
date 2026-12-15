# Rendered init-container order for the verified download (KServe v0.21.0)

A Go test that runs inside KServe v0.21.0's own `llmisvc` package. It merges KServe's prefill and decode presets with [manifests/09-security/90-support-assistant-hardened.yaml](../../../manifests/09-security/90-support-assistant-hardened.yaml) in the order `combineBaseRefsConfig` uses (presets first, the service last), renders the preset variables with `ReplaceVariables`, and calls the controller's `attachModelArtifacts` for each role. That function is the one that adds or skips the storage-initializer.

| Test | What it checks |
| --- | --- |
| `TestSeriesVerifierRunsAfterDownloadInBothRoles` | With `storageInitializer.enabled: false`, no role gets a storage-initializer; `fetch-and-verify` stays a regular init container; only it can write the model volume; `main` mounts the verified tree read-only at `/mnt/models` |
| `TestSeriesInitializerLeftOnRunsAfterVerifier` | With the initializer left on and an `hf://` URI, KServe appends `storage-initializer` after `fetch-and-verify` in both roles, which is why the verifier cannot stay in the template with the initializer on |

Scope: unit-level rendering through KServe's code. It uses no API server and no cluster, and does not exercise the reconciler's Deployment write or the kubelet. The kubelet runs regular init containers one after another in list order (Kubernetes init-container contract), so a failing `fetch-and-verify` keeps `main` from starting; that last step is a CPU-lab check, not shown here.

## Run it

Dependencies: Go 1.26, git, network access to clone KServe and download its modules once. No cluster, no GPU, no cost.

```bash
REPO=/path/to/distributed-inference-on-kubernetes
git clone --depth 1 --branch v0.21.0 https://github.com/kserve/kserve kserve-v0.21.0
# shellcheck disable=SC2164 # '|| exit' would close an interactive shell
cd kserve-v0.21.0
cp "$REPO"/security/artifact-verifier/kserve-render/verifier_order_test.go \
  pkg/controller/v1alpha2/llmisvc/zz_series_verifier_order_test.go
SERIES_PART9="$REPO/manifests/09-security/90-support-assistant-hardened.yaml" \
  go test ./pkg/controller/v1alpha2/llmisvc/ \
  -run '^TestSeries(VerifierRunsAfterDownloadInBothRoles|InitializerLeftOnRunsAfterVerifier)$' -count=1 -v
```

Cleanup: delete the `kserve-v0.21.0` checkout.

## Last run

14 December 2026, macOS on Apple silicon, go 1.26.4, KServe v0.21.0 (`d1482554fc4f66dd41aee70e01f5174e24f265bd`). Both tests pass (4 of 4 role subtests). Rendered init containers:

| Case | Decode | Prefill |
| --- | --- | --- |
| B1 manifest (`enabled: false`) | `fetch-and-verify`, `llm-d-routing-sidecar` (restartable sidecar) | `fetch-and-verify` |
| Initializer left on, `hf://` URI | `fetch-and-verify`, `llm-d-routing-sidecar`, `storage-initializer` | `fetch-and-verify`, `storage-initializer` |

The merge places the template's `fetch-and-verify` before the preset's routing sidecar, so the sidecar starts only after verification has succeeded.
