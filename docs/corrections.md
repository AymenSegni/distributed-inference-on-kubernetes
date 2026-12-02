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

## Accepted, not yet published

**The published articles do not carry these changes yet.** They are written in blog PR 16 (private repository) and were verified against the pinned release tags on 2 December 2026. Each entry moves to "Applied to the articles", with the blog commit and the publication date, once the change is live.

The first five entries answer the [proposals of 1 December](#proposals-of-1-december-2026), which are kept below as first recorded. The last entry is not one of them. [provenance.md](provenance.md#reconciliation-findings) and [tests/kserve-v0.21.0](../tests/kserve-v0.21.0/README.md) say what was checked, and how.

| Status | Article and section | Correction | Verified against |
| --- | --- | --- | --- |
| Accepted; blog PR open; not yet published | Part 7, Step 3, connector callout | KServe passes at most one `--kv-transfer-config` per role. If you supply the flag, KServe adds none. If you do not, `kvCacheOffloading` takes the place of the `NixlConnector` KServe would inject, separately for decode and prefill. The advice to use a `MultiConnector` stands. The article now has read-only checks of the flag and of the connector vLLM builds, and says that neither shows a transfer. | KServe v0.21.0 `config/llmisvcconfig/config-llm-decode-template.yaml` and `config-llm-prefill-template.yaml`, rendered with the Part 7 manifest; vLLM v0.26.0 and v0.34.0 `multi_connector.py`, `factory.py` |
| Accepted, with a stronger conclusion; blog PR open; not yet published | Part 7, Step 3, apply-pd | Applying the P/D manifest over the running Part 6 service fails on the main Deployment's immutable selector, before the router is reconciled. Recreating only the workload leaves the single-profile router, because `preserveSchedulerConfig` keeps it. The article now gives an order (server-side dry run, stop, apply, start) and a read-only check of the router's profiles. | KServe v0.21.0 `workload_single_node.go`, `controller.go`, `scheduler.go`; reproduced in KServe's envtest suite (API server, no nodes). Not run on a cluster. |
| Accepted; blog PR open; not yet published | Part 5, Step 6 | The docs say 1,000 concurrent requests. The v0.7.1 code defaults to 2,000, schedules them over 5 seconds, and treats `timeout` as a limit. `chat-baseline.yml` now states `num_requests: 2000`, the value that was already in effect. | inference-perf v0.7.1 `inference_perf/config/loadgen/config.py`, `inference_perf/loadgen/load_generator.py`, `docs/loadgen.md`, `docs/cli_flags.md` |
| Accepted, extended; blog PR open; not yet published | Part 8, Failure modes to test | The NetworkPolicy test needs Dataplane V2 or Calico enforcement, which the Part 5 cluster command does not enable. The article now has a read-only check, a probe before, during and after the test, and cleanup. Its policy closes only the NIXL ports, because one that also closes port 8000 fails the prefill request and tests something else. | GKE network policy and Dataplane V2 documentation; GKE API v1 `Cluster`; KServe v0.21.0 `workload_single_node.go`; vLLM v0.26.0 and v0.34.0 `nixl/base_worker.py`, `envs.py`; llm-d-router v0.10.0 `connector_nixlv2.go` |
| Accepted; blog PR open; not yet published | Part 5, Step 2 | Envoy Gateway's default `LoadBalancer` Service gives the gateway a billed load balancer with a public address, plain HTTP and no authentication. Cost, exposure, cleanup and a read-only check now come before the install command. | Envoy Gateway v1.8.1 `api/v1alpha1/shared_types.go`, `envoyproxy_helpers.go`; KServe v0.21.0 `hack/setup/infra`; Envoy AI Gateway v1.1.0 values; GKE LoadBalancer Service documentation |
| Accepted; found on 2 December while verifying the apply step; blog PR open; not yet published | Part 7, Step 3 (scaling) and the manifest; Part 8 summary row | The published `support-assistant-pd.yaml` is rejected by KServe v0.21.0's API server. The CRD rule on `horizontalPodAutoscalerConfig.name` fails with `no such key: name` when the block omits `name`. An empty `name` breaks the controller's own update. The block is removed. The HPA's default 300-second scale-down window remains. llm-d's 300-second scale-up window cannot be set on v0.21.0. This replaces part of the 30 November entry above. | KServe v0.21.0 `llm_inference_service_types.go` line 637 and the v0.21.0 CRD chart; reproduced in envtest; the same rule is in v0.22.0-rc0. Kubernetes HPA documentation |

None of these entries says whether NIXL transfers work, whether the router honours the profiles, or whether a policy is enforced on a given cluster. Those need a cluster and are not claimed.

### Proposals of 1 December 2026

Found while reconciling this repository against the upstream release tags on 1 December 2026, and kept as they were recorded. The table above says what became of each one.

| Article and section | Proposed correction | Evidence |
| --- | --- | --- |
| Part 7, Step 3, callout "kvCacheOffloading and NIXL claim the same vLLM flag" | KServe does not pass both flags. A `--kv-transfer-config` you supply suppresses KServe's own; without one, `kvCacheOffloading` replaces the NIXL connector KServe would otherwise inject, so P/D transfer stays off. The advice to use a `MultiConnector` stands. | KServe v0.21.0 `config/llmisvcconfig/config-llm-decode-template.yaml` and `config-llm-prefill-template.yaml` |
| Part 7, Step 3 (apply-pd) | Add a check that the Endpoint Picker received the P/D profiles when the manifest is applied over the running Part 6 service. Untested; from code reading. | KServe v0.21.0 `pkg/controller/v1alpha2/llmisvc/scheduler.go`, `preserveSchedulerConfig` |
| Part 5, Step 6 | The sweep's saturation burst is 1,000 requests in the docs and 2,000 in the v0.7.1 code default. | inference-perf v0.7.1 `docs/loadgen.md`; `inference_perf/config/loadgen/config.py` |
| Part 8, Failure modes to test | The NetworkPolicy test needs network policy enforcement or Dataplane V2 on GKE. | GKE network policy documentation |
| Part 5, Step 2 | Mention that Envoy Gateway's default `LoadBalancer` Service creates a cloud load balancer. | Envoy Gateway v1.8.1 `api/v1alpha1/shared_types.go` |

## Applied to this repository

The initial release is `v0.1.0`. The files changed for the corrections above are listed under "Unreleased" in [CHANGELOG.md](../CHANGELOG.md). Until the blog change is live, two files here are ahead of the published articles: `benchmarks/configs/chat-baseline.yml` and `manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml`.
