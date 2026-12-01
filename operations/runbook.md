# Runbook

From Part 8, [Day 2: the runbook](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2#day-2-the-runbook). When time to first token (TTFT) or time per output token (TPOT) gets worse, do not change configuration first. Read the metrics the cluster already produces: most regressions explain themselves once you know which layer they come from. Read across a row before you change anything, and change one parameter at a time.

## Symptoms, signals and actions

| Symptom | Signal to read | Likely cause | What to do |
| --- | --- | --- | --- |
| TPOT rises while the cache fills | `vllm:kv_cache_usage_perc`, `vllm:num_preemptions` | KV cache pressure and preemption | Verify chunked prefill, add capacity or a CPU tier, lower `--max-model-len` |
| TTFT rises for repeat prompts | `vllm:prefix_cache_hits` / `vllm:prefix_cache_queries`, the router's predicted hits | Lost cache locality, or the router routes to evicted cache | Check routing weights; move to precise routing if predicted hits outrun real ones |
| Decode stutters as prompts arrive (P/D) | `vllm:nixl_xfer_time_seconds`, `vllm:nixl_num_failed_transfers` | KV transfer is slow or failing | Check the RDMA fabric and drivers; TCP is for labs only |
| One GPU queues while others idle (MoE) | `vllm:num_requests_waiting` per rank | A hot expert | Enable `--enable-eplb` if the imbalance persists |
| Speculative decoding stops helping | Per-request acceptance metrics | Acceptance rate decayed, or constrained decoding | Re-test the draft; disable it for tool-calling traffic |
| The fleet does not scale | `kubectl get scaledobjects,hpa`; KEDA operator logs | The query returns nothing, or the Prometheus address is wrong | Run the trigger query in Prometheus; check `ScalingReady` |
| GPU dashboards go blank | DCGM exporter version | DCGM exporter 4.9.0 renamed its default metrics | Use `DCGM_FI_DEV_GPU_UTIL_RATIO` and the new names, or re-enable the old ones |

Sources, as cited in the article: Red Hat Developer, [Deploying distributed AI inference: Blueprints and troubleshooting](https://developers.redhat.com/articles/2026/06/26/deploying-distributed-ai-inference-blueprints-troubleshooting) (June 2026); vLLM v0.34.0 [metrics design](https://github.com/vllm-project/vllm/blob/v0.34.0/docs/design/metrics.md); [DCGM exporter 4.9.0](https://github.com/NVIDIA/dcgm-exporter/releases/tag/4.9.0) release notes.

## Three habits

**Read the metrics of every layer.** vLLM reports what each replica does. The router reports what it decided, on its own metrics port. KEDA reports what it scaled. DCGM reports what the hardware did. llm-d v1.0.0 ships Grafana dashboards for the model servers, the router and KV cache performance, plus alerting rules for the Endpoint Picker, in [guides/recipes/observability/](https://github.com/llm-d/llm-d/tree/v1.0.0/guides/recipes/observability). Those target router v1.0 metric names; check them against what your router version exposes.

**Make one change at a time, behind a canary.** Follow every change with the same benchmark you ran before it. Roll out one role at a time, gate on both TTFT and TPOT, and never change two scheduler parameters together. KServe's `LLMInferenceService` declares weighted canaries in the API with `router.route.group` and `weight`.

**Upgrade the pinned versions together.** The serving rows of [docs/compatibility-matrix.md](../docs/compatibility-matrix.md) that come from KServe v0.21.0's `kserve-deps.env` are the set KServe tested together. The other rows (kube-prometheus-stack, the upstream vLLM image, inference-perf, OpenRL, the GKE version) were chosen by the series and are outside KServe's tested set. Move all of them as one change, and re-run the Part 5 baseline afterwards.

## What changes when the set moves to router v1.0.0

KServe v0.22.0-rc0 (28 November 2026) moves to llm-d router v1.0.0, Inference Extension v1.6.2 and LeaderWorkerSet v1.0.0. Plan for each of these rows:

| Area | KServe v0.21.0 (router v0.10.0) | With router v1.0.0 |
| --- | --- | --- |
| `EndpointPickerConfig` | `apiVersion: llm-d.ai/v1alpha1` | `apiVersion: llm-d.ai/v1` (v1alpha1 accepted with a warning) |
| Default scorers | `prefix-cache-scorer`, `queue-scorer`, `kv-cache-utilization-scorer`, `no-hit-lru-scorer` | `approx-prefix-cache-producer`, `prefix-cache-affinity-filter`, `token-load-scorer` |
| `InferenceObjective` | `llm-d.ai/v1alpha2`, single `poolRef` | `llm-d.ai/v1`, `poolRefs` list |
| Router metrics | Older prefixes, such as `inference_objective_*` | One prefix, `llm_d_epp_*` |
| P/D | `always-disagg-pd-decider` by default | Tested configuration for `prefix-based-pd-decider` |
| Autoscaling | Direct KEDA in `spec.scaling.keda`; WVA available | WVA deprecated in KServe v0.22.0-rc0 and llm-d; KEDA remains |

In this repository, [objectives.yaml](../manifests/07-disaggregation-autoscaling/objectives.yaml) and the inline policy in [scheduler-weights-override.yaml](../manifests/06-routing-cache/variants/scheduler-weights-override.yaml) use the v0.10.0 forms and must change with the upgrade. [selective-pd-epp-config.router-v1.0.0.yaml](../manifests/07-disaggregation-autoscaling/experimental/selective-pd-epp-config.router-v1.0.0.yaml) is written for the v1.0.0 side.
