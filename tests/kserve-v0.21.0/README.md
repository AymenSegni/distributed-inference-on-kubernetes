# KServe v0.21.0 render and envtest checks

Two Go tests that run the series' manifests through KServe v0.21.0's own code. A maintainer runs them; CI does not. They need a KServe checkout, its Go modules, and the envtest binaries (a local `kube-apiserver` and `etcd`). They use no cluster, no nodes, no pods and no GPU, so nothing here is runtime validation.

| File | What it checks |
| --- | --- |
| [series_render_test.go](series_render_test.go) | Renders KServe's decode and prefill presets with the Part 7 manifest and seven variations. Runs the rendered launch script with stub `vllm` and `python3` commands and checks the `--kv-transfer-config` arguments vLLM would receive. |
| [series_transition_int_test.go](series_transition_int_test.go) | Checks whether the API server admits the Part 7 manifest, with and without an HPA behavior block. Then checks what KServe's controller does when Part 7 replaces the Part 6 service: in place, after deleting only the main Deployment, and with stop, apply, start. |

## Run them

`REPO` is this repository's checkout. The `setup-envtest` line downloads the Kubernetes 1.36 test binaries that KServe v0.21.0's Makefile selects:

```bash
REPO=/path/to/distributed-inference-on-kubernetes
git clone --depth 1 --branch v0.21.0 https://github.com/kserve/kserve kserve-v0.21.0
# shellcheck disable=SC2164 # '|| exit' would close an interactive shell
cd kserve-v0.21.0
cp "$REPO"/tests/kserve-v0.21.0/*_test.go pkg/controller/v1alpha2/llmisvc/

export SERIES_PART6="$REPO/manifests/06-routing-cache/cells/cell-d-routing-cpu-tier.yaml"
export SERIES_PART7="$REPO/manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml"

go test ./pkg/controller/v1alpha2/llmisvc/ -run '^TestSeriesConnectorFlags$' -count=1 -v

KUBEBUILDER_ASSETS="$(go run sigs.k8s.io/controller-runtime/tools/setup-envtest@release-0.24 use 1.36 -p path)"
export KUBEBUILDER_ASSETS
go test ./pkg/controller/v1alpha2/llmisvc/ -run '^TestLLMInferenceServiceController$' -ginkgo.focus='series:' -ginkgo.v -count=1 -timeout 12m
```

## Last run

2 December 2026, macOS on Apple silicon, go 1.26.8, KServe v0.21.0 (`d1482554fc4f66dd41aee70e01f5174e24f265bd`), envtest Kubernetes 1.36.2, with the manifests in this repository.

| Test | Result |
| --- | --- |
| `TestSeriesConnectorFlags` | 16 of 16 cases pass |
| `series:` specs in `TestLLMInferenceServiceController` | 6 of 6 pass |
| KServe's own `TestPreserveSchedulerConfig`, `TestReplaceVariables_NixlTransferConfigBashSafe`, `TestPresetsInlineNixlConnector` | Pass, unmodified |

The connector vLLM would receive, from the first test:

| Case | Decode | Prefill |
| --- | --- | --- |
| Part 7 manifest as published | `MultiConnector` | `NixlConnector` |
| Own flag, and `kvCacheOffloading` on both roles | `MultiConnector` | `NixlConnector` |
| No flag, NIXL importable | `NixlConnector` | `NixlConnector` |
| No flag, NIXL missing | No flag | No flag |
| No flag, top-level `kvCacheOffloading` only | `OffloadingConnector` | `NixlConnector` |
| No flag, `kvCacheOffloading` on both roles (vLLM 0.26 or 0.34) | `OffloadingConnector` | `OffloadingConnector` |
| No flag, `kvCacheOffloading` on both roles (vLLM 0.21) | `NixlConnector` | `NixlConnector` |
