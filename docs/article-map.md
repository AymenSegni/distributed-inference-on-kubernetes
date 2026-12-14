# Article map

Every code block in the series, with the file that carries it in this repository or the reason it is not packaged. "Linked upstream" means the article quotes an excerpt of an upstream file and this repository points to that file at its release tag instead of copying it.

Series revision: blog commit `848834a5bf3a842c0bdafd1e832c8b617b780085` (2 December 2026), which includes the review corrections of 30 November and the corrections of 2 December; see [corrections.md](corrections.md).

Parts 3 to 8 were corrected again on 14 December 2026: the model URI in Parts 5 to 7 pins a revision, and Part 8's failure table and runbook changed. The as-published manifests follow that text. Parts 9 to 15 are mapped against their drafts of 14 and 15 December 2026, which are not yet published; their links name the article, not a section.

## Part 1: The Mental Model

| Section | Article block | In this repository |
| --- | --- | --- |
| [Start the design sheet](https://aymensegni.com/posts/distributed-inference-01-mental-model#start-the-design-sheet) | `design-sheet.yaml` | Keys reused in [design/design-sheet-template.yaml](../design/design-sheet-template.yaml) |

## Part 2: Fitting the Model to the Hardware

| Section | Article block | In this repository |
| --- | --- | --- |
| [KV cache bytes per token](https://aymensegni.com/posts/distributed-inference-02-scaling-dimensions#kv-cache-bytes-per-token) | `kv-bytes-per-token` (curl and jq) and its output | Not packaged: a one-off calculation, kept in the article |
| [The order to reach for them](https://aymensegni.com/posts/distributed-inference-02-scaling-dimensions#the-order-to-reach-for-them) | `moe-on-eight-gpus`, `dcp-removes-kv-duplication` | Not packaged: plain `vllm serve` examples for other models and layouts; the series deploys through KServe |
| [The support assistant's layout](https://aymensegni.com/posts/distributed-inference-02-scaling-dimensions#the-support-assistants-layout) | `support-assistant-replica` (`vllm serve` flags) | Not packaged: the same flags reach vLLM through the KServe preset and `VLLM_ADDITIONAL_ARGS` in the manifests |
| [The support assistant's layout](https://aymensegni.com/posts/distributed-inference-02-scaling-dimensions#the-support-assistants-layout) | `design-sheet.yaml` (Part 2 version) | Superseded by the complete sheet in [design/support-assistant.yaml](../design/support-assistant.yaml) |

## Part 3: KV Cache as a Cluster Resource

| Section | Article block | In this repository |
| --- | --- | --- |
| [Tiers below the GPU](https://aymensegni.com/posts/distributed-inference-03-kv-cache#tiers-below-the-gpu) | `cpu-offload-short-form`, `cpu-offload-explicit` (`vllm serve` flags) | Not packaged: the series configures the CPU tier through KServe's `kvCacheOffloading` (Part 6) and a `MultiConnector` (Part 7) |
| [Measure the cache before you design more of it](https://aymensegni.com/posts/distributed-inference-03-kv-cache#measure-the-cache-before-you-design-more-of-it) | `prefix-cache-hit-rate.promql` | [benchmarks/queries/prefix-cache-hit-rate.promql](../benchmarks/queries/prefix-cache-hit-rate.promql) |
| [The support assistant's cache design](https://aymensegni.com/posts/distributed-inference-03-kv-cache#the-support-assistants-cache-design) | `design-sheet.yaml` (Part 3 version) | Superseded by the complete sheet in [design/support-assistant.yaml](../design/support-assistant.yaml) |
| [Finding the cache across pods](https://aymensegni.com/posts/distributed-inference-03-kv-cache#finding-the-cache-across-pods) | llm-d v1.0.0 precise routing excerpts | Linked upstream: [patch-vllm.yaml](https://github.com/llm-d/llm-d/blob/v1.0.0/guides/precise-prefix-cache-routing/modelserver/gpu/vllm/base/patch-vllm.yaml), [precise-prefix-cache-routing.values.yaml](https://github.com/llm-d/llm-d/blob/v1.0.0/guides/precise-prefix-cache-routing/router/precise-prefix-cache-routing.values.yaml) |

## Part 4: Topology and Blueprints

| Section | Article block | In this repository |
| --- | --- | --- |
| [How llm-d disaggregates a request](https://aymensegni.com/posts/distributed-inference-04-topology-blueprints#how-llm-d-disaggregates-a-request) | `pd-epp-config.yaml` (llm-d-router v1.0.0, verbatim) | Base of [manifests/07-disaggregation-autoscaling/experimental/selective-pd-epp-config.router-v1.0.0.yaml](../manifests/07-disaggregation-autoscaling/experimental/selective-pd-epp-config.router-v1.0.0.yaml); upstream [pd-epp-config.yaml](https://github.com/llm-d/llm-d-router/blob/v1.0.0/deploy/config/pd-epp-config.yaml) |
| [A cheaper way to make each token](https://aymensegni.com/posts/distributed-inference-04-topology-blueprints#a-cheaper-way-to-make-each-token) | `mtp-speculative-decoding` (vLLM's MTP example for another model) | Not packaged: the design sheet lists MTP on decode as a step to take after measuring; no manifest enables it |
| [Who goes first when the fleet is full](https://aymensegni.com/posts/distributed-inference-04-topology-blueprints#who-goes-first-when-the-fleet-is-full) | `inferenceobjective.yaml` (llm-d v1.0.0 API reference) | Linked upstream: [inferenceobjective.md](https://github.com/llm-d/llm-d/blob/v1.0.0/docs/api-reference/inferenceobjective.md). The pinned set uses [objectives.yaml](../manifests/07-disaggregation-autoscaling/objectives.yaml) instead. |
| [The complete design sheet](https://aymensegni.com/posts/distributed-inference-04-topology-blueprints#the-complete-design-sheet) | `design-sheet.yaml` | [design/support-assistant.yaml](../design/support-assistant.yaml) |

## Part 5: Building the Platform and a Baseline

| Section | Article block | In this repository |
| --- | --- | --- |
| [Step 1: a cluster with a GPU](https://aymensegni.com/posts/distributed-inference-05-platform-baseline#step-1-a-cluster-with-a-gpu) | `create-cluster`, `create-gpu-pool`, `check-gpu-node` | Commands in [manifests/05-baseline/README.md](../manifests/05-baseline/README.md) |
| [Step 2: the gateway and KServe](https://aymensegni.com/posts/distributed-inference-05-platform-baseline#step-2-the-gateway-and-kserve) | `install-kserve-llm`, `install-kserve-llm-helm`, `check-install`; the load balancer callout | Commands and warning in [manifests/05-baseline/README.md](../manifests/05-baseline/README.md), [cost-and-cleanup.md](cost-and-cleanup.md#exposure) |
| [Step 2: the gateway and KServe](https://aymensegni.com/posts/distributed-inference-05-platform-baseline#step-2-the-gateway-and-kserve) | `kserve-ingress-gateway` | [manifests/05-baseline/gateway.yaml](../manifests/05-baseline/gateway.yaml) (variables substituted) |
| [Step 3: one model, one resource](https://aymensegni.com/posts/distributed-inference-05-platform-baseline#step-3-one-model-one-resource) | `support-assistant-baseline.yaml` | [manifests/05-baseline/support-assistant-baseline.yaml](../manifests/05-baseline/support-assistant-baseline.yaml) |
| [Step 4: the first request](https://aymensegni.com/posts/distributed-inference-05-platform-baseline#step-4-the-first-request) | `first-request` | Commands in [manifests/05-baseline/README.md](../manifests/05-baseline/README.md) |
| [Step 5: see what vLLM sees](https://aymensegni.com/posts/distributed-inference-05-platform-baseline#step-5-see-what-vllm-sees) | `install-prometheus`, `servicemonitor.yaml` | [manifests/05-baseline/servicemonitor.yaml](../manifests/05-baseline/servicemonitor.yaml), commands in the README |
| [Step 6: measure the baseline](https://aymensegni.com/posts/distributed-inference-05-platform-baseline#step-6-measure-the-baseline) | `chat-baseline.yml`, `run-baseline`, the documents profile (prose only), the record table | [benchmarks/configs/chat-baseline.yml](../benchmarks/configs/chat-baseline.yml), [benchmarks/configs/documents-baseline.yml](../benchmarks/configs/documents-baseline.yml) (composed), [benchmarks/results-template/baseline-record.csv](../benchmarks/results-template/baseline-record.csv) |
| [Step 7: the 1.8x test](https://aymensegni.com/posts/distributed-inference-05-platform-baseline#step-7-the-18x-test) | `scale-to-two` | [benchmarks/README.md](../benchmarks/README.md) |
| [When it does not come up](https://aymensegni.com/posts/distributed-inference-05-platform-baseline#when-it-does-not-come-up) | Troubleshooting table | [manifests/05-baseline/README.md](../manifests/05-baseline/README.md) |

## Part 6: Cache-Aware Routing and KV Cache Tiers

| Section | Article block | In this repository |
| --- | --- | --- |
| [Three changes to one resource](https://aymensegni.com/posts/distributed-inference-06-routing-kv-cache#three-changes-to-one-resource) | `support-assistant-routed.yaml` | [manifests/06-routing-cache/cells/cell-d-routing-cpu-tier.yaml](../manifests/06-routing-cache/cells/cell-d-routing-cpu-tier.yaml) |
| [What the router actually does](https://aymensegni.com/posts/distributed-inference-06-routing-kv-cache#what-the-router-actually-does) | default `EndpointPickerConfig` (KServe v0.21.0 Go source) | Linked upstream: [scheduler.go at v0.21.0](https://github.com/kserve/kserve/blob/v0.21.0/pkg/controller/v1alpha2/llmisvc/scheduler.go) |
| [Changing the policy](https://aymensegni.com/posts/distributed-inference-06-routing-kv-cache#changing-the-policy) | `scheduler-config-override (excerpt)` | [manifests/06-routing-cache/variants/scheduler-weights-override.yaml](../manifests/06-routing-cache/variants/scheduler-weights-override.yaml) (excerpt placed into a full resource) |
| [The CPU tier](https://aymensegni.com/posts/distributed-inference-06-routing-kv-cache#the-cpu-tier) | secondary tiers (KServe sample excerpt) | Linked upstream: [kv-cache-offloading sample](https://github.com/kserve/kserve/blob/v0.21.0/docs/samples/llmisvc/kv-cache-offloading/llm-inference-service-kv-cache-offloading.yaml) |
| [Measure what each change bought](https://aymensegni.com/posts/distributed-inference-06-routing-kv-cache#measure-what-each-change-bought) | Cell table A to D | [manifests/06-routing-cache/cells/](../manifests/06-routing-cache/cells/) (A to C composed), [benchmarks/results-template/routing-offload-2x2.csv](../benchmarks/results-template/routing-offload-2x2.csv), [benchmarks/scripts/compute_effects.py](../benchmarks/scripts/compute_effects.py) |
| [Measure what each change bought](https://aymensegni.com/posts/distributed-inference-06-routing-kv-cache#measure-what-each-change-bought) | Many prefixes (prose), `chat-sessions.yml`, `read-the-router` | [benchmarks/configs/chat-many-prefixes.yml](../benchmarks/configs/chat-many-prefixes.yml) (composed), [benchmarks/configs/chat-sessions.yml](../benchmarks/configs/chat-sessions.yml), commands in [benchmarks/README.md](../benchmarks/README.md) |
| [Precise prefix-cache routing](https://aymensegni.com/posts/distributed-inference-06-routing-kv-cache#precise-prefix-cache-routing) | Router and vLLM excerpts (KServe sample) | Linked upstream: [precise prefix routing sample](https://github.com/kserve/kserve/blob/v0.21.0/docs/samples/llmisvc/precise-prefix-kv-cache-routing/llm-inference-service-qwen2-7b-gpu-kv-cache-routing.yaml) |
| [The sheet, updated](https://aymensegni.com/posts/distributed-inference-06-routing-kv-cache#the-sheet-updated) | `design-sheet.yaml (build status)` | Superseded by [design/support-assistant.build-status.yaml](../design/support-assistant.build-status.yaml) |

## Part 7: Disaggregation and Autoscaling

| Section | Article block | In this repository |
| --- | --- | --- |
| [Step 1: measure the imbalance](https://aymensegni.com/posts/distributed-inference-07-disaggregation-autoscaling#step-1-measure-the-imbalance) | `prefill-decode-ratio.promql` | [benchmarks/queries/prefill-decode-ratio.promql](../benchmarks/queries/prefill-decode-ratio.promql) |
| [Step 2: check the network first](https://aymensegni.com/posts/distributed-inference-07-disaggregation-autoscaling#step-2-check-the-network-first) | RDMA additions (KServe P/D sample excerpt) | Linked upstream: [P/D sample](https://github.com/kserve/kserve/blob/v0.21.0/docs/samples/llmisvc/single-node-gpu/llm-inference-service-pd-qwen2-7b-gpu.yaml) |
| [Step 3: give prefill its own role](https://aymensegni.com/posts/distributed-inference-07-disaggregation-autoscaling#step-3-give-prefill-its-own-role) | `support-assistant-pd.yaml`, `install-keda`, `apply-pd`; `check-router-profile`, its expected output and `check-kv-connectors` | [manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml](../manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml), commands in its README, [tests/kserve-v0.21.0](../tests/kserve-v0.21.0/README.md) |
| [What changed in the cluster](https://aymensegni.com/posts/distributed-inference-07-disaggregation-autoscaling#what-changed-in-the-cluster) | default P/D `EndpointPickerConfig` (KServe v0.21.0 Go source) | Linked upstream: [scheduler.go at v0.21.0](https://github.com/kserve/kserve/blob/v0.21.0/pkg/controller/v1alpha2/llmisvc/scheduler.go) |
| [Step 4: let chat skip the prefill role](https://aymensegni.com/posts/distributed-inference-07-disaggregation-autoscaling#step-4-let-chat-skip-the-prefill-role) | `selective-disaggregation (excerpt, for router v1.0.0)` | [manifests/07-disaggregation-autoscaling/experimental/selective-pd-epp-config.router-v1.0.0.yaml](../manifests/07-disaggregation-autoscaling/experimental/selective-pd-epp-config.router-v1.0.0.yaml) (experimental) |
| [Step 5: priorities](https://aymensegni.com/posts/distributed-inference-07-disaggregation-autoscaling#step-5-priorities) | `objectives.yaml`, `batch-request` | [manifests/07-disaggregation-autoscaling/objectives.yaml](../manifests/07-disaggregation-autoscaling/objectives.yaml), commands in its README |
| [Step 6: measure again](https://aymensegni.com/posts/distributed-inference-07-disaggregation-autoscaling#step-6-measure-again) | Question table | [benchmarks/results-template/disaggregation-record.csv](../benchmarks/results-template/disaggregation-record.csv) |
| [The design, built](https://aymensegni.com/posts/distributed-inference-07-disaggregation-autoscaling#the-design-built) | `design-sheet.yaml (build status)` | [design/support-assistant.build-status.yaml](../design/support-assistant.build-status.yaml) |

## Part 8: Closing the Loop with OpenRL and Day 2

| Section | Article block | In this repository |
| --- | --- | --- |
| [One RL iteration](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2#one-rl-iteration) | `tiny_rl.py (excerpt)` | Linked upstream: [tiny_rl.py at v0.0.9](https://github.com/openrl-dev/openrl/blob/v0.0.9/examples/tiny/tiny_rl.py) |
| [Run the quickstart](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2#run-the-quickstart) | `install-openrl`, `run-tiny-rl`, expected output | Commands in [post-training/README.md](../post-training/README.md); the expected output is linked to OpenRL's [getting-started guide](https://github.com/openrl-dev/openrl/blob/v0.0.9/docs/getting-started.md), not copied |
| [What RL bought on a real benchmark](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2#what-rl-bought-on-a-real-benchmark) | Upstream-reported pass rates | [post-training/README.md](../post-training/README.md), attributed to the OpenRL project |
| [Closing the loop: from adapter to production](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2#closing-the-loop-from-adapter-to-production) | Closed-loop design, `lora adapters (excerpt)` | [post-training/adapter-handoff-design.md](../post-training/adapter-handoff-design.md) (design, not executable); linked upstream: [LoRA adapter samples](https://github.com/kserve/kserve/tree/v0.21.0/docs/samples/llmisvc/lora-adapters) |
| [Day 2: the runbook](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2#day-2-the-runbook) | Runbook table, upgrade table | [operations/runbook.md](../operations/runbook.md) |
| [Failure modes to test](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2#failure-modes-to-test) | Failure-mode table; `check-enforcement`, `block-nixl.yaml` and `probe-nixl` | [operations/failure-modes.md](../operations/failure-modes.md); the executable forms are the exercises in [operations/failure-contract.yaml](../operations/failure-contract.yaml), [benchmarks/results-template/failure-exercises.csv](../benchmarks/results-template/failure-exercises.csv) |

Part 8 has no Kubernetes manifests of its own, so there is no `manifests/08-*` directory.

## Part 9: Security and Multi-Tenancy

Article: [Part 9](https://aymensegni.com/posts/distributed-inference-09-security-multi-tenancy). Status of each artifact: [validation-status.md](validation-status.md).

| Section | In this repository |
| --- | --- |
| Step 1: authentication | [manifests/09-security/10-gateway.yaml](../manifests/09-security/10-gateway.yaml) |
| Step 2: authorization | [30-security-policies.yaml](../manifests/09-security/30-security-policies.yaml), [40-inference-route.yaml](../manifests/09-security/40-inference-route.yaml) |
| Remove first, then set from identity | [20-client-traffic-policies.yaml](../manifests/09-security/20-client-traffic-policies.yaml) |
| The salt and the KV fields travel in the body | [security/tenant-salt/](../security/tenant-salt/README.md), [50-tenant-salt.yaml](../manifests/09-security/50-tenant-salt.yaml) |
| Step 4: tenant-specific quotas | [60-rate-limits.yaml](../manifests/09-security/60-rate-limits.yaml), [security/gateway-config/](../security/gateway-config/README.md) |
| Step 5: network policies | [80-network-policies.yaml](../manifests/09-security/80-network-policies.yaml) |
| Step 7: secrets management | [00-service-accounts.yaml](../manifests/09-security/00-service-accounts.yaml) |
| Verifying before vLLM starts | [security/artifact-verifier/](../security/artifact-verifier/README.md), [90-support-assistant-hardened.yaml](../manifests/09-security/90-support-assistant-hardened.yaml) |
| Security tests | [tests/security/](../tests/security/README.md), [security/request-recorder/](../security/request-recorder/README.md) |

## Part 10: Failure-Mode Analysis

Article: [Part 10](https://aymensegni.com/posts/distributed-inference-10-failure-mode-analysis).

| Section | In this repository |
| --- | --- |
| The failure contract (the matrix as data, with Part 9's dependencies, streams, storage and draining) | [operations/failure-contract.yaml](../operations/failure-contract.yaml), schema [failure-contract.schema.json](../schemas/failure-contract.schema.json) |
| Two paths to wrong output | [operations/incident-response.md](../operations/incident-response.md) |
| The configuration that makes the contract true, the sheet | Not packaged as manifests: excerpts on Part 7's manifest; the hardened service is in [manifests/09-security/](../manifests/09-security/README.md) |

## Part 11: Failure Injection as Executable Tests

Article: [Part 11](https://aymensegni.com/posts/distributed-inference-11-failure-injection-tests).

| Section | In this repository |
| --- | --- |
| The anatomy of an executable test, the harness and the load it drives | [operations/failure-runner/](../operations/failure-runner/README.md), [scripts/test-failure-runner.sh](../scripts/test-failure-runner.sh) |
| One exercise per failure | [operations/exercises/](../operations/exercises/README.md), [operations/failure-contract.yaml](../operations/failure-contract.yaml) |
| CPU on kind with the simulator | [operations/cpu-lab/](../operations/cpu-lab/) and its [service manifest](../operations/cpu-lab/manifests/support-assistant-sim.yaml) |
| A GPU lab, and the GPU-only exercises | [operations/gpu-qualification/](../operations/gpu-qualification/README.md) |
| The CI workflow | [.github/workflows/failure-runner.yml](../.github/workflows/failure-runner.yml) |
| Recording results | [schemas/evidence-result.schema.json](../schemas/evidence-result.schema.json); the first recorded run is in [operate-closure/evidence/](operate-closure/evidence/) |

## Part 12: GitOps and Release Engineering

Article: [Part 12](https://aymensegni.com/posts/distributed-inference-12-gitops-release-engineering).

| Section | In this repository |
| --- | --- |
| One Application per layer | [manifests/12-gitops/](../manifests/12-gitops/README.md) |
| House rules as an admission policy | [security/artifact-verifier/kserve-render/](../security/artifact-verifier/kserve-render/README.md) |
| A release gate that reads evidence | [operations/release-gate/](../operations/release-gate/README.md), [release-policy.yaml](../operations/release-policy.yaml), [change-classes.yaml](../operations/change-classes.yaml) |
| Step 7: rollback | [operations/rollback-and-break-glass.md](../operations/rollback-and-break-glass.md) |
| Compositions | [compositions/registry.yaml](../compositions/registry.yaml) and the lock files |

## Part 13: FinOps and the Cost of a Successful Inference

Article: [Part 13](https://aymensegni.com/posts/distributed-inference-13-finops).

| Section | In this repository |
| --- | --- |
| What vLLM reports | [benchmarks/queries/](../benchmarks/queries/README.md) (corrected rules and their tests) |
| The worksheet and the ledger | [benchmarks/finops/](../benchmarks/finops/README.md), [cost-worksheet.v1.yaml](../benchmarks/finops/worksheet/cost-worksheet.v1.yaml) |

## Part 14: Inference Data Governance

Article: [Part 14](https://aymensegni.com/posts/distributed-inference-14-data-governance).

| Section | In this repository |
| --- | --- |
| Step 1: prompt retention | [manifests/14-governance/no-prompt-logging.yaml](../manifests/14-governance/no-prompt-logging.yaml), [governance/data-inventory.yaml](../governance/data-inventory.yaml) |
| Step 3: cache persistence | [contract-review-pool.yaml](../manifests/14-governance/contract-review-pool.yaml), [volatile-cache-pools.yaml](../manifests/14-governance/volatile-cache-pools.yaml), [governance/placement/](../governance/placement/README.md) |
| Test it with synthetic markers | [governance/telemetry-markers/](../governance/telemetry-markers/README.md) |

## Part 15: Model Quality and Behavioral Assurance

Article: [Part 15](https://aymensegni.com/posts/distributed-inference-15-model-quality).

| Section | In this repository |
| --- | --- |
| Two comparisons: quantization and serving path | [manifests/15-quality/](../manifests/15-quality/README.md) |
| Sample size and error bars | [quality/qgate/stats.py](../quality/qgate/stats.py) |
| Settings that change the answer, evaluation datasets, judge bias, adapter provenance | [quality/examples/](../quality/examples/README.md) |
| Quality-aware promotion criteria | [quality/](../quality/README.md) |
