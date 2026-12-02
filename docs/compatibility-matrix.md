# Compatibility matrix

The versions the series pins, as of 30 November 2026, with the source of each pin. Digests and revisions were looked up on 1 December 2026. "Mutable" marks a reference that can resolve to different content later; nothing here invents a value for it.

KServe v0.21.0 is the anchor. Its [`kserve-deps.env`](https://github.com/kserve/kserve/blob/v0.21.0/kserve-deps.env) lists the versions it was tested with, and the series uses that set rather than the newest version of each project. Upgrade the set together.

## Serving stack

| Component | Version | Pinned by | Digest or revision | Notes |
| --- | --- | --- | --- | --- |
| KServe | v0.21.0 (released 25 September 2026) | The series | Release [v0.21.0](https://github.com/kserve/kserve/releases/tag/v0.21.0); CRD chart `helm-chart-kserve-llmisvc-crd-v0.21.0.tgz` sha256 `be27803c432cb8db70f1c9c1f72ee8f6d14eaa74393df572212b41f603db081e` | `LLMInferenceService` `serving.kserve.io/v1alpha2` (storage version; `v1alpha1` still served and converted by webhook). Do not set `keda.advanced.horizontalPodAutoscalerConfig`: the CRD rejects the block without a `name`, and rejects a filled-in `name`. An empty `name` is admitted, but then breaks the controller's own update. v0.22.0-rc0 has the same rule. Adding `spec.prefill` to an existing service changes an immutable selector. |
| Gateway API | v1.5.1 | `kserve-deps.env` `GATEWAY_API_VERSION` | `standard-install.yaml` sha256 `751002b3b91a87f7ae3bd2517c79a47a8d7ed6702901808a1cf9bd97d284f9b8` | `Gateway` `gateway.networking.k8s.io/v1` |
| Gateway API Inference Extension | v1.5.0 | `kserve-deps.env` `GIE_VERSION` | Release [v1.5.0](https://github.com/kubernetes-sigs/gateway-api-inference-extension/releases/tag/v1.5.0) | `InferencePool` `inference.networking.k8s.io/v1`, created by KServe; no file in this repository defines one |
| llm-d router | v0.10.0 | `kserve-deps.env` `LLMD_ROUTER_VERSION` | `manifests.yaml` sha256 `488c0f48f4d41067d2319e20761bae1e531cfcfc8c73ba979067365302ec1df0` | `InferenceObjective` `llm-d.ai/v1alpha2` |
| Endpoint Picker image | `ghcr.io/llm-d/llm-d-router-endpoint-picker:v0.10.0` | KServe preset `config-llm-scheduler.yaml` | `sha256:2e516fa1310da7be59b82beb1445362139597d6d553ef04d546716abe3aaaa70` | The preset references the tag, not the digest |
| P/D routing sidecar image | `ghcr.io/llm-d/llm-d-router-disagg-sidecar:v0.10.0` | KServe preset `config-llm-decode-template.yaml` | `sha256:fe7b0bbd09be6695e094ba9a512fb947532c28c6c3565408c8c28a9dc5423da0` | Tag in the preset |
| Model server image | `ghcr.io/llm-d/llm-d-cuda:v0.9.0` | KServe presets `config-llm-template.yaml`, decode and prefill templates | `sha256:094fb7bc018af54cb6a93999f72b0f38b7c89960f285f3718fbd95adc192fc27` | Contains vLLM v0.26.0, per the [llm-d v0.9.0 release notes](https://github.com/llm-d/llm-d/releases/tag/v0.9.0). KServe's `kvCacheOffloading` needs vLLM 0.22.0 or later, so it works with this image. |
| Upstream vLLM | v0.34.0, `docker.io/vllm/vllm-openai:v0.34.0` | The series (fallback image, Part 5) | `sha256:20fdb089454afbb324efa4110a2c025ff7b27cc1a086e07aa580b18df8ad1ce1` | Use only if the preset image cannot load the model; set `securityContext.runAsUser: 2000` |
| Envoy Gateway | v1.8.1 | `kserve-deps.env` `ENVOY_GATEWAY_VERSION` | Tag | Exposes each Gateway through a `LoadBalancer` Service by default (`KubernetesServiceSpec.Type` default in `api/v1alpha1/shared_types.go` at v1.8.1, applied in `envoyproxy_helpers.go`). KServe v0.21.0's GatewayClass and Gateway name no `EnvoyProxy`, so that default applies. On GKE 1.37 it creates an external passthrough Network Load Balancer. |
| Envoy AI Gateway | v1.1.0 | `kserve-deps.env` `ENVOY_AI_GATEWAY_VERSION` | Tag | |
| LeaderWorkerSet | v0.8.0 | `kserve-deps.env` `LWS_VERSION` | Tag | Installed by KServe's script; no manifest here uses a multi-node layout |
| cert-manager | v1.17.0 | `kserve-deps.env` `CERT_MANAGER_VERSION` | Tag | |
| KEDA | 2.20.2 (chart and app) | `kserve-deps.env` `KEDA_VERSION` | Chart digest `db60b1fa60f0565fefa4ce2f87e855b6a8854363ee82962fbe28a12a70d64c4c` in the [kedacore index](https://kedacore.github.io/charts/index.yaml) | KServe creates the `ScaledObject`; this repository defines none directly |
| kube-prometheus-stack | 94.2.2 | The series | CRD file sha256 `355fa811104a0b0b0366814b7d2df952a10a47549dd16989f245f4de20a3f649`; bundles Prometheus Operator CRDs v0.95.2 | **Not the version KServe tests with.** KServe v0.21.0's own setup script installs 83.4.0 (`kserve-deps.env` `PROMETHEUS_VERSION`, used in `hack/setup/infra/manage.prometheus-helm.sh`). The series chose 94.2.2. The `ServiceMonitor` here is validated against the 94.2.2 chart's CRD only; the combination with KServe is untested. |
| Workload Variant Autoscaler | v0.9.0 | `kserve-deps.env` `WVA_VERSION` | Tag | Not used by this repository |

## Models

| Model | Reference in the manifests | Revision on 1 December 2026 | Notes |
| --- | --- | --- | --- |
| Qwen3.6-27B-FP8 | `hf://Qwen/Qwen3.6-27B-FP8` | `a56219b8202864dc6d3e565be5ff1eea01f54cb4` (last modified 7 November 2026) | **Mutable**: the URI names no revision, so it downloads whatever the repository's default branch holds at start time. Not gated; licence `apache-2.0` according to the model card metadata. Whether KServe's `hf://` URI accepts a revision pin has not been verified. |
| `google/gemma-4-e2b` | OpenRL quickstart argument | Not looked up | Mutable, as above. Used only by the OpenRL example. |

## Platform and hardware

| Item | Value | Source | Notes |
| --- | --- | --- | --- |
| GKE release channel | rapid; default `1.37.1-gke.2097000` on 30 November 2026 | GKE release notes, as cited in Part 5 | **Mutable**: channel defaults change. Record the version your cluster gets. |
| GPU machine type | `a3-highgpu-1g`: 1x H100 80 GB, 26 vCPUs, 234 GB memory | Google Cloud accelerator-optimized machines | Spot or Flex-start required for the 1-, 2- and 4-GPU A3 High types. One physical NIC, no GPU data network, no GPUDirect: P/D KV transfer runs over TCP, lab only. |
| GPUs per pod | 1 (TP=1) | Part 2 | |
| GPUs per step | Part 5: 1, then 2. Part 6: 2. Part 7: 3 to 9. OpenRL: 2 or more. | The manifests | |
| Node memory per pod with the CPU tier | 160Gi request, 180Gi limit | Parts 6 and 7 | Needs a node with more memory than that; `a3-highgpu-1g` has 234 GB |
| Kubernetes for OpenRL | 1.35 or later, NVIDIA DRA driver, RWX storage | OpenRL getting-started guide | |

## Benchmarking and post-training

| Component | Version | Digest or revision | Notes |
| --- | --- | --- | --- |
| inference-perf | v0.7.1 (released 28 November 2026) | PyPI wheel sha256 `15a5088040a8d4200dbaffc8f9218413c1468a8780493c129f7404e2dcd702a5` | Requires Python 3.12 or later. CI installs it with the hash-pinned [tests/requirements-inference-perf.txt](../tests/requirements-inference-perf.txt). |
| OpenRL | v0.0.9 (released 7 November 2026) | Tag commit `80d4963a83ced0f071ac81efbe29ea4abab266df`; `openrl-lora.yaml` sha256 `9c20f4660d900260cc274aad3c66b2ee03865d6b4dc58979f0e8e8a0067374c9` | The article cites docs at `main` commit `eae6e40`, 7 commits after v0.0.9. The bundle's `redis:7-alpine` image is referenced by a mutable tag. |

## Next release line

KServe v0.22.0-rc0 (28 November 2026) moves to llm-d router v1.0.0, Inference Extension v1.6.2 and LeaderWorkerSet v1.0.0. llm-d 1.0.0 (20 October 2026) ships the same router and LeaderWorkerSet versions. The changes this brings are listed in [operations/runbook.md](../operations/runbook.md#what-changes-when-the-set-moves-to-router-v100). Nothing in this repository has been checked against that line except the experimental router v1.0.0 configuration, which is derived from its upstream file.
