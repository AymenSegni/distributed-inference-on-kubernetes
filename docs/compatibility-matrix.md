# Compatibility matrix

The versions the series pins, as of 30 November 2026, with the source of each pin. Digests and revisions were looked up on 1 December 2026. "Mutable" marks a reference that can resolve to different content later; nothing here invents a value for it.

## Compositions

The Operate parts (9 to 15) name a composition for every manifest, test and evidence record. [compositions/registry.yaml](../compositions/registry.yaml) defines them and each lock file holds the exact pins; an evidence record names its composition and the SHA-256 of the lock file it ran against.

| ID | Status | Lock | Meaning |
| --- | --- | --- | --- |
| B0 | historical | [b0-build-baseline.lock.yaml](../compositions/b0-build-baseline.lock.yaml) | The Build baseline of Parts 5 to 8, as the tables below describe it |
| B1 | proposed, not qualified | [b1-operating-target.lock.yaml](../compositions/b1-operating-target.lock.yaml) | B0's control plane with `vllm/vllm-openai:v0.35.0` by digest in both roles, a pinned model revision, and the Part 9 to 15 policies, verifiers and gates. Source analysis read vLLM v0.34.0; B1 runs v0.35.0. |
| B2 | not instantiated | none | B1 plus evidence of every required qualification gate. No lock exists, and no file, tool or article may claim it. |
| B3 | candidate | [b3-upgrade-candidate.lock.yaml](../compositions/b3-upgrade-candidate.lock.yaml) | The KServe v0.22.0-rc1 dependency set, recorded so that it can be qualified; no claim that its parts work together |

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

## Operate packages (Parts 9 to 15)

Pins introduced by the security, release and test packages. Python projects are uv projects on Python 3.12 (`requires-python = "==3.12.*"`); every transitive version and hash is in the project's `uv.lock`, and Go module hashes are in `go.sum`. Images are pinned by index digest, looked up with `crane digest` on 14 December 2026; none of these images has been built or pushed by this repository yet.

| Package | Pin | Notes |
| --- | --- | --- |
| [security/tenant-salt](../security/tenant-salt/) | Go 1.26.4; `github.com/envoyproxy/go-control-plane/envoy` v1.38.0; `google.golang.org/grpc` v1.84.0 | grpc v1.85.0 and later require an untagged go-control-plane pseudo-version; v1.84.0 (17 September 2026) postdates the September 2026 grpc-go advisories. The ext_proc v3 API matches Envoy v1.38.x, which Envoy Gateway v1.8.1 deploys. |
| security/tenant-salt, [security/request-recorder](../security/request-recorder/) images | `docker.io/library/golang:1.26.4-bookworm@sha256:b305420a68d0f229d91eb3b3ed9e519fcf2cf5461da4bef997bf927e8c0bfd2b` (build), `gcr.io/distroless/static-debian12:nonroot@sha256:afa5c872c891853ca7fcf1f12c3edb23f7eeef36189728842dd51042ff57f7ab` (runtime) | The recorder uses the Go standard library only |
| [security/artifact-verifier](../security/artifact-verifier/) | `model-signing` 1.1.1, `cryptography` 51.0.1, `certifi` 2026.11.20, `pyopenssl` 26.5.1; resolved `sigstore` 4.6.0, `sigstore-models` 0.0.6, `in-toto-attestation` 0.9.3, `blake3` 1.0.12; build backend `hatchling` 1.33.0 | model-signing 1.1.1 imports `certifi` and `OpenSSL` without declaring them; with sigstore 4.6.0 the import fails unless both are installed, so both are direct pins |
| security/artifact-verifier image | `docker.io/library/python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64`, `ghcr.io/astral-sh/uv:0.9.16@sha256:ae9ff79d095a61faf534a882ad6378e8159d2ce322691153d68d2afac7422840` | |
| [tests/security](../tests/security/), [operations/release-gate](../operations/release-gate/) | `pyyaml` 6.0.4, `jsonschema` 4.26.0, `pytest` 9.2.0 (release-gate builds with `hatchling` 1.33.0) | |
| [operations/failure-runner](../operations/failure-runner/) | `PyYAML` 6.0.4, `jsonschema` 4.26.0, `referencing` 0.37.0, `jsonschema-specifications` 2025.9.1, `rpds-py` 2026.9.1, `attrs` 26.1.0, `pytest` 9.2.0, `hatchling` 1.33.0; uv `required-version` 0.9.16 | |
| [benchmarks/finops](../benchmarks/finops/), [governance](../governance/), [quality](../quality/) | `jsonschema` 4.25.1, `PyYAML` 6.0.2, `pytest` 8.4.2 | promtool 3.16.0 for the FinOps rule tests (release archive checked against its published SHA-256) |
| Test tooling | uv 0.9.16, Go 1.26.4, kubeconform v0.8.0, promtool 3.16.0 | Pinned in [.github/workflows/validate.yml](../.github/workflows/validate.yml) |
| B1 model server | `docker.io/vllm/vllm-openai:v0.35.0@sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56` | Index digest, both roles ([90-support-assistant-hardened.yaml](../manifests/09-security/90-support-assistant-hardened.yaml)). Whether the image ships NIXL is unverified. |
| B1 model | `gs://MODEL_BUCKET/Qwen3.6-27B-FP8/a56219b8202864dc6d3e565be5ff1eea01f54cb4/` | A mirror of the pinned Hugging Face revision, verified by `fetch-and-verify` before vLLM starts |
| CPU tier simulator | `ghcr.io/llm-d/llm-d-inference-sim:v1.1.0@sha256:d7d53cae99338eee030d79dd511ad1874916e0700d14b9860c39c7dfe7c7f617` | Replaces the model server in the CPU lab only |
| KServe render test | KServe v0.21.0, commit `d1482554fc4f66dd41aee70e01f5174e24f265bd` | Opt-in through `KSERVE_V0210_CHECKOUT` |

### Schemas used for validation

`scripts/fetch-schemas.sh` downloads and checks these by SHA-256; `security/kubeconform/fetch-schemas.sh` fetches the same Envoy Gateway, Argo CD and core files for the package scripts.

| Source | Version | SHA-256 |
| --- | --- | --- |
| Envoy Gateway CRDs (`envoy-gateway-crds.yaml` release asset) | v1.8.1 | `702c25778b0cdc89b5ccc1496c7f82000ebafd58045e2c1be5e28fdade1bc4c3` |
| Argo CD Application CRD | v3.6.6 | `9fd0da3e7097ad6d1af614fabd5c960bc7ddb00d768c3ef485a2fda6e9460df8` |
| Argo CD AppProject CRD | v3.6.6 | `084150a2feccd188a1dee09cd8a3a259dfacecdfb7e10037df78900f60816482` |
| Gateway API Inference Extension `manifests.yaml` | v1.5.0 | `48e72a66bcc59f62d83dcd5faaa59a35763a5f7d7ad60071cfa924e41ea41247` |
| KEDA CRDs (`keda-2.20.2-crds.yaml`) | 2.20.2 | `2356c9ca2aafe42d3171af49064865298c340385fd866b35ef66fc1c00172fba` |
| Kubernetes core schemas | v1.36.2-standalone-strict, `yannh/kubernetes-json-schema` at `8f3a9bddccbbf525cf0ec3580f752659011e1fa8` | One checksum per file in the script |

## Observed in the CPU lab

The CPU lab of 14 December 2026 (kind v0.30.0, `kindest/node:v1.34.0`, CNI kindnet) found these differences between what KServe v0.21.0 declares and what its one-shot installer does. They concern the installer asset `llmisvc-full-install-with-manifests.sh` of the v0.21.0 release (SHA-256 `a81ad8b261149c82f9c65f11fc99f702ef7f7a6324c3b0d514a178e52acaec47`, built 24 September 2026):

- It installs LeaderWorkerSet v0.10.0 (`registry.k8s.io/lws/lws:v0.10.0` was running), although `kserve-deps.env` says v0.8.0.
- It ships a `kserve-config-sglang-template` preset that uses `.Spec.TrustRemoteCode`, which the v0.21.0 webhook rejects, so the script exits non-zero.
- It installs the Inference Extension's v1 manifests only, without the `inference.networking.x-k8s.io` InferencePool CRD that the decode preset's routing sidecar needs. The tag's `config/llmisvc/gateway-inference-extension.yaml` (SHA-256 `32f0e091d4f4d0aa59521808e9b9387d7f2ea0c19891122940b1a88965acf595`) carries it.

Effective images that ran, from the evidence record [result.json](operate-closure/evidence/20261214T230157Z-e07cd2/B1/picker-unavailable/result.json) of the `picker-unavailable` run (Kubernetes server v1.34.0):

| Workload | Reference | Running image |
| --- | --- | --- |
| Envoy proxy | `docker.io/envoyproxy/envoy:distroless-v1.38.1` | `sha256:5484ea0d443278cacd66a20efb7f21db02bbcae12153b487ea470cdadf8a4d02` |
| Envoy Gateway controller and shutdown manager | `docker.io/envoyproxy/gateway:v1.8.1` | `sha256:497df13b71f4e544c7e80414873041e291776c28cd788bcbee0d18421fa5db98` |
| KServe LLMInferenceService controller | `kserve/llmisvc-controller:v0.21.0` | `sha256:be2261cc76509324d80a5b9998cd35c9d9e8d681453f21223c37fe0b5ea9f52c` |
| Endpoint Picker | `ghcr.io/llm-d/llm-d-router-endpoint-picker:v0.10.0` | `sha256:2e516fa1310da7be59b82beb1445362139597d6d553ef04d546716abe3aaaa70` |
| Routing sidecar | `ghcr.io/llm-d/llm-d-router-disagg-sidecar:v0.10.0` | `sha256:fe7b0bbd09be6695e094ba9a512fb947532c28c6c3565408c8c28a9dc5423da0` |
| Simulator, both roles | `ghcr.io/llm-d/llm-d-inference-sim:v1.1.0` | `sha256:d7d53cae99338eee030d79dd511ad1874916e0700d14b9860c39c7dfe7c7f617` |

The lab operator also saw the Envoy AI Gateway v1.1.0 controller running; that record does not capture its namespace or digest.

The security cases of 15 December 2026 added these images to the lab ([environment.yaml](operate-closure/evidence/security-20261215T101307Z-05468d/environment.yaml)):

| Workload | Reference |
| --- | --- |
| Rate limit service, deployed by Envoy Gateway | `docker.io/envoyproxy/ratelimit:ff287602` |
| Rate limit store | `docker.io/valkey/valkey:8.1-alpine@sha256:bed06242130285d540e3ab29a3a4128b72a05aeef0753d89320d5c1bd9a3998f` (Valkey 8.1.13) |
| Probe and artifact pods | `docker.io/library/busybox:1.37.0@sha256:5b0da975d434fb4475a57a353c505122dffbe8b066b7414a3a4391e20bc41028` |
| Test client forwarder, outside the cluster | `docker.io/alpine/socat:1.8.0.3@sha256:beb4a68d9e4fe6b0f21ea774a0fde6c31f580dde6368939ed70100c5385b015e` |
| tenant-salt, request recorder, artifact verifier | built from this repository's Dockerfiles for linux/arm64; image IDs in the record |

## Next release line

KServe v0.22.0-rc0 (28 November 2026) moved to llm-d router v1.0.0, Inference Extension v1.6.2 and LeaderWorkerSet v1.0.0. llm-d 1.0.0 (20 October 2026) ships the same router and LeaderWorkerSet versions. The changes this brings are listed in [operations/runbook.md](../operations/runbook.md#what-changes-when-the-set-moves-to-router-v100).

KServe v0.22.0-rc1 (9 December 2026, pre-release) is composition B3. Its `kserve-deps.env` at the tag pins:

| Component | v0.22.0-rc1 |
| --- | --- |
| Envoy Gateway | v1.8.1 |
| Envoy AI Gateway (Agent Router since v1.2.0) | v1.3.0 |
| Gateway API | v1.6.2 |
| Gateway API Inference Extension | v1.6.2 |
| llm-d router | v1.0.0 |
| LeaderWorkerSet | v1.0.0 |
| KEDA | 2.20.2 |
| cert-manager | v1.17.0 |
| kube-prometheus-stack chart | 83.4.0 |

Agent Router v1.3.0's release notes say weighted routing across several InferencePools needs Envoy Gateway v1.11 or later, and that on v1.10 a rule with more than one InferencePool returns HTTP 500; its upgrade guide moves Envoy Gateway to v1.10.0. No Envoy Gateway v1.11 has been released (the latest release on 14 December 2026 is v1.10.1), so no released Envoy Gateway supports weighted pool canaries, and rc1 pairs Agent Router v1.3.0 with Envoy Gateway v1.8.1, outside that documented dependency. Nothing in this repository has been checked against the rc1 line except the experimental router v1.0.0 configuration, which is derived from its upstream file.
