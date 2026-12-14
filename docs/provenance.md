# Provenance

Where every artifact came from, what changed on the way, and what the reconciliation against upstream release tags found. Each file also carries its provenance in a header comment.

Series revision: blog commit `848834a5bf3a842c0bdafd1e832c8b617b780085` (2 December 2026). All eleven "as published" files match it, and release v0.1.1 carries them. Release v0.1.0 was extracted from blog commit `6807b4c1aa64bcced71316c5fad2194e5b67ac38` (30 November 2026). Two of the eleven have changed since then: `benchmarks/configs/chat-baseline.yml` and `manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml`.

Upstream files were fetched at the tags below on 1 December 2026, and again on 2 December for the corrections.

## Forms

| Form | Meaning |
| --- | --- |
| As published | The code block from the article, byte for byte, below a provenance header. `scripts/check_against_series.py` confirms this against the series revision. |
| Derived | An upstream file or an article block with a stated, minimal change (for example, script variables substituted) |
| Composed | Written for this repository from the article's description, its tables or its excerpts. The header says what was composed and from what. |

## Files

| File | Article section | Form | Upstream sources (Apache-2.0 unless noted) | Change from the article |
| --- | --- | --- | --- | --- |
| `manifests/05-baseline/support-assistant-baseline.yaml` | Part 5, Step 3 | As published | KServe v0.21.0 samples `single-node-gpu/llm-inference-service-qwen2-7b-gpu-no-scheduler.yaml`, `agentic-tool-calling/llmisvc-single-gpu.yaml` | None |
| `manifests/05-baseline/servicemonitor.yaml` | Part 5, Step 5 | As published | KServe v0.21.0 `docs/samples/llmisvc/e2e-gpt-oss/service_monitor.yaml` (namespace set, as its comment instructs) | None |
| `manifests/05-baseline/gateway.yaml` | Part 5, Step 2 | Derived | KServe v0.21.0 `hack/setup/infra/gateway-api/manage.gateway-api-gw.sh` | Script variables substituted with the values the article states |
| `manifests/06-routing-cache/cells/cell-a-baseline-two-replicas.yaml` | Part 6, cell table | Composed | As the Part 5 baseline | Part 5 baseline with `replicas: 2` |
| `manifests/06-routing-cache/cells/cell-b-routing.yaml` | Part 6, cell table | Composed | KServe v0.21.0 `single-node-gpu/llm-inference-service-qwen2-7b-gpu.yaml` | Cell A plus the router block of the routed manifest |
| `manifests/06-routing-cache/cells/cell-c-cpu-tier.yaml` | Part 6, cell table | Composed | KServe v0.21.0 `kv-cache-offloading/llm-inference-service-kv-cache-offloading.yaml` | Cell A plus `kvCacheOffloading` and the memory sizes of the routed manifest |
| `manifests/06-routing-cache/cells/cell-d-routing-cpu-tier.yaml` | Part 6, Three changes to one resource | As published | The two samples above | None (the article's `support-assistant-routed.yaml`) |
| `manifests/06-routing-cache/variants/scheduler-weights-override.yaml` | Part 6, Changing the policy | Composed | KServe v0.21.0 `llm_inference_service_types.go`, `scheduler.go` | The article's excerpt, unchanged, placed into cell D |
| `manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml` | Part 7, Step 3 | As published | KServe v0.21.0 `single-node-gpu/llm-inference-service-pd-qwen2-7b-gpu.yaml`, `agentic-tool-calling/nemotron-3-ultra-pd.yaml` | None |
| `manifests/07-disaggregation-autoscaling/objectives.yaml` | Part 7, Step 5 | As published | llm-d-router v0.10.0 `manifests.yaml` (schema) | None |
| `manifests/07-disaggregation-autoscaling/experimental/selective-pd-epp-config.router-v1.0.0.yaml` | Part 7, Step 4 | Derived | llm-d-router v1.0.0 `deploy/config/pd-epp-config.yaml` | `nonCachedTokens` 16 to 2048, the article's example. Experimental. |
| `benchmarks/configs/chat-baseline.yml` | Part 5, Step 6 | As published | inference-perf v0.7.1 `docs/config.md`, `docs/loadgen.md`, `docs/cli_flags.md` | None |
| `benchmarks/configs/documents-baseline.yml` | Part 5, Step 6 | Composed | inference-perf v0.7.1 `docs/config.md` (random data type) | The article describes it in prose; load stages, counts, output length and goodput target are this repository's |
| `benchmarks/configs/chat-many-prefixes.yml` | Part 6, benchmark 2 | Composed | As `chat-baseline.yml` | `num_groups: 8` |
| `benchmarks/configs/chat-sessions.yml` | Part 6, benchmark 3 | As published | inference-perf v0.7.1 `docs/conversation_replay.md`, `inference_perf/config/common.py` | None |
| `benchmarks/queries/prefix-cache-hit-rate.promql` | Part 3 | As published | vLLM v0.34.0 metrics reference | None |
| `benchmarks/queries/prefill-decode-ratio.promql` | Part 7, Step 1 | As published | vLLM v0.34.0 `docs/design/metrics.md` | None |
| `benchmarks/results-template/*.csv` | Parts 5 to 8 tables | Composed | The articles' record tables | Empty columns for your values |
| `benchmarks/scripts/compute_effects.py` | Part 6 formulas | Composed | None | Arithmetic on your filled-in 2x2 table |
| `design/support-assistant.yaml` | Part 4, The complete design sheet | As published | None | None |
| `design/support-assistant.build-status.yaml` | Part 7, The design, built | As published | None | None |
| `design/design-sheet-template.yaml` | Parts 1 and 4 | Composed | None | The sheet's keys with empty values |
| `operations/runbook.md` | Part 8, Day 2 | Derived | Red Hat Developer (June 2026), vLLM, DCGM exporter, as cited | The article's tables, with links |
| `operations/failure-modes.md` | Part 8, Failure modes to test | Derived and composed | As cited in the table; GKE network policy documentation and vLLM `nixl/base_worker.py` for the NetworkPolicy exercise | The table is the article's; the exercise steps are composed and untested |
| `tests/kserve-v0.21.0/*_test.go` | Part 7, Step 3 | Composed | Written against KServe v0.21.0's test packages (Apache-2.0); no KServe code copied | Not in the article |
| `post-training/README.md` | Part 8, Run the quickstart | Derived | OpenRL v0.0.9 `docs/getting-started.md` | See command adaptations below |
| `post-training/adapter-handoff-design.md` | Part 8, Closing the loop | Derived | KServe v0.21.0 LoRA samples; OpenRL docs | The article's design, restated as a design. Experimental. |

### Command adaptations in the READMEs

The shell commands in the READMEs are the article's, with these changes. Each is noted where it appears.

- The one-shot KServe installer is downloaded, read and then run, instead of piped into `bash`.
- On the Helm path, `kubectl rollout status deployment/llmisvc-controller-manager -n kserve` runs before the presets, as the article's warning instructs.
- `"$POD"` is quoted in the log commands.
- The ServiceMonitor is applied with `-n monitoring`; the article does not name a namespace for it.
- The KServe port-forward line keeps its unquoted subshell, verbatim from KServe's guide, with a scoped `shellcheck disable=SC2046` comment that gives the reason.
- OpenRL: the `<gpu-node>` placeholder became a `GPU_NODE` variable; the bundle is downloaded and checked against the release checksum before `kubectl apply --server-side`; the port-forward runs in its own terminal; the clone is pinned to `v0.0.9`; `cd openrl` carries a scoped `shellcheck disable=SC2164` comment, because the usual `|| exit` would close an interactive shell.

### Linked upstream instead of copied

The article quotes excerpts of these upstream files. They are not adapted to the support assistant, so this repository links them at their tags: KServe v0.21.0's default `EndpointPickerConfig` text in `scheduler.go`, the KV cache offloading sample's secondary tiers, the precise prefix routing sample, the P/D sample's RDMA additions and the LoRA adapter samples; llm-d v1.0.0's precise routing excerpts and `inferenceobjective.md`; OpenRL's `tiny_rl.py`. [article-map.md](article-map.md) has the links.

## Operate artifacts (Parts 9 to 15)

Added for DI-OPERATE-01. Every file carries its provenance and validation status in a header comment or README. Hashes are the first 16 hex digits of the file's SHA-256 on 15 December 2026; recompute with `sha256sum` (or `shasum -a 256`) to compare. Apart from the one fixture marked as published, these files are new and are not in the articles verbatim, so `scripts/check_against_series.py` does not check them.

| File | Article section | Form | Sources | SHA-256 (prefix) |
| --- | --- | --- | --- | --- |
| `manifests/09-security/00-service-accounts.yaml` | Part 9, Steps 5 and 7 | Composed | KServe v0.21.0 workload_single_node.go (account choice, Role binding) | `c14c0811d296790b` |
| `manifests/09-security/10-gateway.yaml` | Part 9, Step 1 | Derived | The article's Gateway; Gateway API v1.5.1; Envoy Gateway v1.8.1 envoyproxy_types.go | `4a18976f0e63c0cd` |
| `manifests/09-security/20-client-traffic-policies.yaml` | Part 9, Step 3 | Derived | Envoy Gateway v1.8.1 clienttrafficpolicy_types.go; llm-d-router v0.10.0 and v1.0.0 header names | `cccdbf46d5c3adfe` |
| `manifests/09-security/30-security-policies.yaml` | Part 9, Steps 1 to 3 | Derived | Envoy Gateway v1.8.1 securitypolicy, jwt, api_key_auth and authorization types | `d2562e37b0a6dec5` |
| `manifests/09-security/40-inference-route.yaml` | Part 9, Step 2 | Derived | KServe v0.21.0 config-llm-router-route.yaml; Gateway API v1.5.1 | `09f19c58beb6d223` |
| `manifests/09-security/50-tenant-salt.yaml` | Part 9, Step 3 | Composed | Envoy Gateway v1.8.1 ext_proc types and extproc.go | `f73be3c624eaff99` |
| `manifests/09-security/60-rate-limits.yaml` | Part 9, Step 4 | Derived | Envoy Gateway v1.8.1 ratelimit_types.go | `2f9714389423ec9b` |
| `manifests/09-security/70-resource-quota.yaml` | Part 9, Step 4 | As published, reformatted | Kubernetes resource quota documentation | `6c7a324a6553c0f8` |
| `manifests/09-security/80-network-policies.yaml` | Part 9, Step 5 | Derived | KServe v0.21.0 pod labels; Envoy Gateway v1.8.1 proxy labels | `e1f5cf367851546a` |
| `manifests/09-security/90-support-assistant-hardened.yaml` | Part 9, Steps 7 and 8 | Derived | manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml; KServe v0.21.0 workload_storage.go | `9b1c687684a2554a` |
| `manifests/12-gitops/00-argocd-cm-health.yaml` | Part 12, Step 1 | Composed | Argo CD v3.6.6 docs/operator-manual/health.md (Application check verbatim) | `ae4e56e334b78c4a` |
| `manifests/12-gitops/01-appproject.yaml` | Part 12, Step 1 | Composed | Argo CD v3.6.6 AppProject CRD | `0da46282208426a3` |
| `manifests/12-gitops/02-root-application.yaml` | Part 12, Step 1 | Composed | Argo CD v3.6.6 Application CRD | `8d9bacb1c3d6219a` |
| `operations/change-classes.yaml` | Part 12, Change classes | Composed | The article's table; Part 10 generation rule | `632e16120182fea6` |
| `operations/release-policy.yaml` | Part 12, Steps 5 to 7 | Composed | Mission spec 9.4; failure-contract.yaml IDs | `d5f351df8f9249bc` |
| `operations/rollback-and-break-glass.md` | Part 12, Step 7 | Composed | Argo CD v3.6.6 sync docs; KServe v0.21.0 stop annotation | `c16ececc0931bf63` |
| `operations/incident-response.md` | Part 10, Part 12 | Composed | Part 10's KV integrity findings | `8445706a69f2d79a` |
| `schemas/change-classes.schema.json` | Part 12 | Composed | None | `ae960d02f85202ea` |
| `schemas/release-policy.schema.json` | Part 12 | Composed | None | `5817f8bcf301a9cb` |
| `schemas/release-decision.schema.json` | Part 12 | Composed | None | `0fbe1bfab1914b9b` |
| `security/tenant-salt/go.sum` | Part 9, Step 3 | Composed (module hashes) | go-control-plane envoy v1.38.0, grpc v1.84.0 | `53ef3e766ee0f5e4` |
| `security/artifact-verifier/uv.lock` | Part 9, Step 8 | Composed (lock) | model-signing 1.1.1 and its resolved dependencies | `1f1774e8dc6933e0` |
| `operations/release-gate/uv.lock` | Part 12 | Composed (lock) | PyYAML 6.0.4, jsonschema 4.26.0 | `c2fa4c32429666a8` |
| `tests/security/uv.lock` | Part 9 | Composed (lock) | PyYAML 6.0.4, jsonschema 4.26.0 | `48d0470a47c7219c` |
| `tests/security/connectivity-matrix.yaml` | Part 9, Step 5 | Composed | The article's port map | `9d45551691de40a5` |
| `tests/security/fixtures/part9-article-network-policies.yaml` | Part 9, Step 5 | As published | The article's policies, kept as a regression fixture | `91d5bc9c06fb89ea` |

Code, without per-file hashes because the unit tests pin its behavior: [security/tenant-salt](../security/tenant-salt/) (Go ext_proc service and the test-only fault processor), [security/request-recorder](../security/request-recorder/) (test-only backend), [security/artifact-verifier](../security/artifact-verifier/) (download-then-verify init container and the KServe v0.21.0 render test, written against KServe's test packages with no KServe code copied), [tests/security](../tests/security/) (offline policy checks and CPU-lab cases), [operations/release-gate](../operations/release-gate/), [security/kubeconform](../security/kubeconform/) and [security/gateway-config](../security/gateway-config/). All are composed for this repository.

The failure runner and exercises (`operations/failure-runner`, `operations/exercises`, `operations/failure-contract.yaml`, `operations/cpu-lab`, `operations/gpu-qualification`), the FinOps, governance and quality packages (`benchmarks/finops`, `benchmarks/queries/finops-rules.yaml`, `governance`, `quality`, `manifests/14-governance`, `manifests/15-quality`), the compositions and the evidence schema carry their own provenance headers and READMEs; their hashes are recorded by the evidence records that use them (`tool_versions` and `artifacts`), not here.

CPU-lab evidence: [docs/operate-closure/evidence](operate-closure/evidence/) holds per-run records, each with a `MANIFEST.sha256` listing the SHA-256 of every file in the run directory.


## Reconciliation findings

Checked against the upstream files at the pinned tags. None of these changes a file in this repository except where stated. The ones that changed an article are in [corrections.md](corrections.md). Where a finding says what an article says, or that something is not in it, it means the article as first published, at blog commit `6807b4c`, before the corrections of 2 December.

### Part 7: kv-transfer flags

The article's callout says KServe turns `kvCacheOffloading` into a `--kv-transfer-config`, that a P/D service also needs one for `NixlConnector`, and that "if you set both, the one passed last wins and the other is silently dropped".

KServe v0.21.0's `config-llm-decode-template.yaml` and `config-llm-prefill-template.yaml` never pass both. Their launch script says: "A user-supplied --kv-transfer-config always wins; KServe only fills the flag when it is unset." When you supply none, KServe adds the offloading connector built from `kvCacheOffloading` (vLLM 0.22.0 or later); if that is empty and NIXL is importable, it injects `NixlConnector` with the role's `kv_role`. So with `kvCacheOffloading` set and no flag of your own, the decode pod gets only the offloading connector and P/D KV transfer stays off.

The two roles are separate: decode reads `spec.kvCacheOffloading`, prefill reads `spec.prefill.kvCacheOffloading`. The presets pass exactly one flag to each role for `support-assistant-pd.yaml`. That was checked by rendering them with KServe's own `ReplaceVariables` and running the result with a stub `vllm`, a stand-in that only prints its arguments ([tests/kserve-v0.21.0](../tests/kserve-v0.21.0/README.md)).

The article's advice is unaffected: remove `kvCacheOffloading` and pass one `MultiConnector`, which is what `support-assistant-pd.yaml` does. In vLLM v0.26.0 and v0.34.0, `MultiConnector` loads from the first listed connector that has the tokens and saves to all, so NIXL comes first. Only the description of the mechanism differs. Whether a transfer succeeds is not established here.

### Part 7: the HPA behavior block

The article's manifest sets `keda.advanced.horizontalPodAutoscalerConfig.behavior` and says to leave `name` out because KServe's validation rejects it. KServe v0.21.0's rule (`llm_inference_service_types.go`, line 637, and the released CRD chart) is `!has(self.advanced) || !has(self.advanced.horizontalPodAutoscalerConfig) || size(self.advanced.horizontalPodAutoscalerConfig.name) == 0`. It reads `name` without `has()`, so a block without `name` fails with `no such key: name`. v0.22.0-rc0 has the same rule.

In envtest:

- The manifest published on 30 November, which has no `name`, is rejected.
- With a filled-in `name` it is rejected: `horizontalPodAutoscalerConfig.name must not be set`. This was a one-off run of the same suite on 2 December; it is not one of the committed specs.
- With `name: ""` it is admitted. The controller's typed update then drops the empty field and is rejected in turn, so nothing is ever created.
- Without the block it is admitted and reconciled.

This repository's manifest no longer sets the block. KEDA v2.20.2 (`controllers/keda/hpa.go`) then passes no `behavior`, and the Kubernetes default applies: 300 seconds of scale-down stabilization, none for scale-up. kubeconform cannot see this, because it does not evaluate CEL rules.

### Part 7: an in-place update, and the router profile

Not in the article. For routers older than 0.11.0, KServe v0.21.0 generates the Endpoint Picker configuration in `schedulerConfigText` and passes it as `--config-text`. `preserveSchedulerConfig` in `scheduler.go` gives an inline configuration first priority, then a config flag in the scheduler template, then the `--config-text` already on the existing scheduler Deployment, and only then a fresh default.

In envtest, applying the P/D manifest over the Part 6 service does not get that far. Adding `spec.prefill` changes the main Deployment's `llm-d.ai/role` label from `both` to `decode`. The label is in `spec.selector` (`workload_single_node.go`), and the API server refuses the change. `controller.go` reconciles the workloads before the router, so the prefill Deployment is not created and the router keeps its profile.

Deleting only the main Deployment lets the workloads through and leaves the stale single-profile router. That is the risk the code reading described. Two things give the P/D profiles: the stop annotation, then the new spec, then removing the annotation; or an inline configuration, once the workloads reconcile.

This is KServe's controller against an API server without nodes, not a cluster. [manifests/07-disaggregation-autoscaling/README.md](../manifests/07-disaggregation-autoscaling/README.md#stop-the-part-6-service-first) has the order and the checks.

### Part 5: the sweep's saturation burst

The article says the sweep "first sends 1,000 concurrent requests", as inference-perf v0.7.1's `docs/loadgen.md` does. The v0.7.1 code (`SweepConfig.num_requests` in `inference_perf/config/loadgen/config.py`) defaults to 2,000 requests for that burst. `preprocess` in `load_generator.py` schedules them over 5 seconds and uses `timeout` as a limit. The saturation point is the `saturation_percentile` of the rates at which the in-flight count falls. In-flight requests are capped at `num_workers * worker_max_concurrency`. `chat-baseline.yml` and `chat-many-prefixes.yml` now set `num_requests: 2000`, the value that applied before.

### Part 5: kube-prometheus-stack version

The series uses kube-prometheus-stack 94.2.2. KServe v0.21.0's own setup installs 83.4.0 (`PROMETHEUS_VERSION` in `kserve-deps.env`). The article presents 94.2.2 among "the tools around" the tested set rather than as part of it, so this is not an error, but the combination is untested by KServe.

### Part 5: the preset image's vLLM version

The article says the vLLM inside `llm-d-cuda:v0.9.0` is older than v0.34.0. The llm-d v0.9.0 release notes give the exact version: v0.26.0. That is recent enough for KServe's offloading flag (0.22.0 or later). Whether it supports Qwen3.6-27B is not established here.

### Part 5: the gateway creates a load balancer

Not in the article. Envoy Gateway v1.8.1 exposes each Gateway through a `LoadBalancer` Service by default, so the KServe install creates a Google Cloud load balancer even though the series reaches the gateway with `kubectl port-forward`. The default is the effective type: KServe v0.21.0's GatewayClass and Gateway name no `EnvoyProxy`, and the Envoy AI Gateway v1.1.0 values its script applies set none.

On GKE 1.37, Google documents an external passthrough Network Load Balancer whose firewall rule defaults to `0.0.0.0/0`. The Helm-only path creates no Gateway. Recorded in [cost-and-cleanup.md](cost-and-cleanup.md#exposure).

### Part 8: NetworkPolicy enforcement

The failure test for KV load failures blocks traffic with a NetworkPolicy. GKE enforces NetworkPolicy only with network policy enforcement or Dataplane V2 enabled, and the Part 5 cluster command sets neither flag.

A policy that blocks everything between the roles also blocks port 8000. The decode sidecar sends the prefill request there (llm-d-router v0.10.0 `connector_nixlv2.go`), so the request fails before `kv_load_failure_policy` applies. vLLM's NIXL handshake uses TCP 5600 by default and is made once per remote engine (`_ensure_handshake`, v0.26.0 and v0.34.0). Recorded in [operations/failure-modes.md](../operations/failure-modes.md#loading-kv-cache-fails).

### Part 8: OpenRL revision

The article cites OpenRL docs at `main` commit `eae6e40`, seven commits after the v0.0.9 tag, and installs the v0.0.9 bundle. Between the two, `docs/getting-started.md`, `examples/tiny/` and `examples/pyproject.toml` are unchanged; the differences are in the API server code, the legal-agent example and the blog. This repository pins the client clone to `v0.0.9` to match the bundle.

### Verified as stated

Checked and consistent with the pinned upstream files: the stock and P/D `EndpointPickerConfig` text in `scheduler.go`; the scheduler preset's `failureMode: FailOpen` and Endpoint Picker image `v0.10.0`; the preset launching `vllm serve /mnt/models` with two served model names and `VLLM_ADDITIONAL_ARGS`; `InferenceObjective` `v1alpha2` requiring `poolRef` in router v0.10.0's CRD; llm-d-router v1.0.0's `pd-epp-config.yaml`; the KServe and inference-perf versions and release dates; and every as-published manifest and configuration passing its schema or loader (see [validation-status.md](validation-status.md)).
