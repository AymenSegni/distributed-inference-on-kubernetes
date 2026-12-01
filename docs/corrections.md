# Corrections

Substantive changes to the articles and to this repository, with the date, the article and section, the correction and its evidence. Typo fixes and wording changes that do not change a technical claim are not listed. Contributors are credited only with their permission or when their public attribution is already agreed.

The process that produces these entries is in [CONTRIBUTING.md](../CONTRIBUTING.md#how-reports-are-handled).

## Applied to the articles

### 30 November 2026: review corrections across the series

Published in blog commit `6807b4c`, the same day as the series. An external technical review was checked item by item against the pinned upstream sources before anything changed. The technical errors corrected:

| Article and section | Correction | Evidence |
| --- | --- | --- |
| Part 7, Step 3 (scaling) | `cooldownPeriod` removed from both roles: KEDA applies it only when scaling to zero. Scale-down damping moved to 300-second HPA stabilization windows in `keda.advanced.horizontalPodAutoscalerConfig.behavior`. | KEDA 2.20 ScaledObject specification; KServe v0.21.0 v1alpha2 API types; llm-d v1.0.0 KEDA queue recipe |
| Part 2 (context parallelism) | Decode context parallelism is no longer described as free; it adds communication. | vLLM v0.34.0 `vllm/config/parallel.py`, `docs/serving/context_parallel_deployment.md` |
| Part 1 (the five numbers) | TPOT no longer described as inter-token latency; aligned with Part 5. | vLLM v0.34.0 `docs/design/metrics.md` |
| Part 1 (why the second replica disappoints) | A Kubernetes Service does not spread requests evenly: kube-proxy picks a backend per connection, at random by default. | Kubernetes "Virtual IPs and Service Proxies"; Envoy Gateway v1.8.1 load-balancing task |
| Part 4 (how llm-d disaggregates a request), Part 8 (failure modes) | The claim that the P/D sidecar falls back to decode-only when prefill fails is no longer stated as fact. llm-d's architecture doc says it does; the sidecar code at router v0.10.0 and v1.0.0 returns the error, retrying 502, 503 and 504 only when `--prefill-max-retries` is above 0. | llm-d v1.0.0 `docs/architecture/disaggregation/pd-disaggregation.md`; llm-d-router `pkg/sidecar/proxy/connector_nixlv2.go` at v0.10.0 and v1.0.0 |

The same change qualified several claims (the 1.8x heuristic, the ~730k-token KV budget as an upper bound, quantization prerequisites, the restore-versus-recompute break-even, `cache_salt` security, speculative decoding for batch traffic), replaced fixed benchmark rates with `load.sweep`, split the Part 6 measurement into four cells, and added the Part 8 failure-mode table.

## Proposed, pending the author's review

Found while reconciling this repository against the upstream release tags on 1 December 2026. None has been applied to the articles. Details and sources are in [provenance.md](provenance.md#reconciliation-findings).

| Article and section | Proposed correction | Evidence |
| --- | --- | --- |
| Part 7, Step 3, callout "kvCacheOffloading and NIXL claim the same vLLM flag" | KServe does not pass both flags. A `--kv-transfer-config` you supply suppresses KServe's own; without one, `kvCacheOffloading` replaces the NIXL connector KServe would otherwise inject, so P/D transfer stays off. The advice to use a `MultiConnector` stands. | KServe v0.21.0 `config/llmisvcconfig/config-llm-decode-template.yaml` and `config-llm-prefill-template.yaml` |
| Part 7, Step 3 (apply-pd) | Add a check that the Endpoint Picker received the P/D profiles when the manifest is applied over the running Part 6 service. Untested; from code reading. | KServe v0.21.0 `pkg/controller/v1alpha2/llmisvc/scheduler.go`, `preserveSchedulerConfig` |
| Part 5, Step 6 | The sweep's saturation burst is 1,000 requests in the docs and 2,000 in the v0.7.1 code default. | inference-perf v0.7.1 `docs/loadgen.md`; `inference_perf/config/loadgen/config.py` |
| Part 8, Failure modes to test | The NetworkPolicy test needs network policy enforcement or Dataplane V2 on GKE. | GKE network policy documentation |
| Part 5, Step 2 | Mention that Envoy Gateway's default `LoadBalancer` Service creates a cloud load balancer. | Envoy Gateway v1.8.1 `api/v1alpha1/shared_types.go` |

## Applied to this repository

No corrections yet. The initial release is `v0.1.0`; see [CHANGELOG.md](../CHANGELOG.md).
