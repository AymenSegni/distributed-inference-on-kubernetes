# Part 7: disaggregation and autoscaling

Article: [Disaggregation and Autoscaling](https://aymensegni.com/posts/distributed-inference-07-disaggregation-autoscaling). Part 7 gives prefill its own role, keeps the CPU tier on decode through a `MultiConnector`, scales each role with KEDA on a vLLM metric, and sets priorities for chat, documents and the nightly batch.

Measure before you apply anything here. [benchmarks/queries/prefill-decode-ratio.promql](../../benchmarks/queries/prefill-decode-ratio.promql) gives the prefill-to-decode time ratio. If it is close to the hardware cost ratio and chat TPOT stays within target in the mixed run, the aggregated fleet from Part 6 is the right design.

## Files

| File | What it is | Form |
| --- | --- | --- |
| [support-assistant-pd.yaml](support-assistant-pd.yaml) | Decode (top level) and prefill roles, NIXL KV transfer, the CPU tier on decode through a `MultiConnector`, KEDA scaling per role | As published |
| [objectives.yaml](objectives.yaml) | Three `InferenceObjective` resources, `llm-d.ai/v1alpha2`: chat 100, documents 50, batch -10 | As published |
| [experimental/selective-pd-epp-config.router-v1.0.0.yaml](experimental/selective-pd-epp-config.router-v1.0.0.yaml) | Selective disaggregation with `prefix-based-pd-decider`, for router v1.0.0 only | Derived from llm-d-router v1.0.0; status Experimental / untested |

## The network

`a3-highgpu-1g` has a single physical NIC and no GPU data network, so the manifest runs with NIXL over TCP. llm-d's architecture docs say a TCP fallback "should only be used for testing and development". Treat this step as a lab. For production, KServe's [P/D sample](https://github.com/kserve/kserve/blob/v0.21.0/docs/samples/llmisvc/single-node-gpu/llm-inference-service-pd-qwen2-7b-gpu.yaml) shows the RoCE additions (a network annotation, `KSERVE_INFER_ROCE`, UCX settings and an `rdma/roce_gdr` resource) that the article quotes.

## Install KEDA

Installs the KEDA operator, its metrics API server and admission webhooks in the `keda` namespace. KServe v0.21.0 is tested with KEDA 2.20.2:

```bash
helm repo add kedacore https://kedacore.github.io/charts
helm repo update
helm install keda kedacore/keda --namespace keda --create-namespace --version 2.20.2
```

## GPU nodes for this step

The service holds at least three GPUs (two decode, one prefill) and up to nine at the configured maximums. A fixed-size node pool leaves the extra pods Pending, so let GKE's cluster autoscaler add and remove GPU nodes within limits you set. This command is not in the article. It changes the `h100-pool` node pool: every node the autoscaler adds bills until it removes it, so keep `--max-nodes` at what you are willing to pay for:

```bash
gcloud container clusters update CLUSTER_NAME \
  --location CONTROL_PLANE_LOCATION \
  --node-pool h100-pool \
  --enable-autoscaling --min-nodes 3 --max-nodes 9
```

`--min-nodes` and `--max-nodes` count nodes per zone; the pool from Part 5 uses one zone.

## Apply the disaggregated service

KServe creates a KEDA `ScaledObject` per role:

```bash
kubectl apply -f manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml

kubectl get deploy -n support
kubectl get scaledobjects -n support
kubectl get llmisvc support-assistant -n support \
  -o jsonpath='{range .status.conditions[*]}{.type}{"\t"}{.status}{"\t"}{.reason}{"\n"}{end}'
```

The conditions now include `PrefillWorkloadReady`, `ScalingReady` and `PrefillScalingReady`, all rolled into `WorkloadsReady`.

### Check the router profile after an in-place change

This check is not in the article. It comes from reading KServe v0.21.0's controller code and has not been tested on a cluster.

For routers older than 0.11.0, KServe generates the Endpoint Picker configuration in code, and `preserveSchedulerConfig` in [scheduler.go](https://github.com/kserve/kserve/blob/v0.21.0/pkg/controller/v1alpha2/llmisvc/scheduler.go) keeps the `--config-text` already present on an existing scheduler Deployment. If you apply this manifest over the running Part 6 service, the picker may keep the single-profile configuration and never receive the prefill and decode profiles. Check which configuration it runs (read-only):

```bash
kubectl get deployment support-assistant-kserve-router-scheduler -n support \
  -o jsonpath='{.spec.template.spec.containers[?(@.name=="main")].args}' \
  | tr ',' '\n' | grep -E 'single-profile-handler|disagg-profile-handler'
```

If the output shows `single-profile-handler`, two ways out, both untested here:

- Delete the scheduler Deployment so the controller recreates it with a fresh default. The InferencePool's `failureMode: FailOpen` keeps requests flowing to the pool while the picker is gone, without cache-aware placement:

  ```bash
  kubectl delete deployment support-assistant-kserve-router-scheduler -n support
  ```

- Or start from a clean service: delete the `LLMInferenceService` before applying this manifest. That restarts every pod, which the switch to P/D does anyway.

## kvCacheOffloading with NIXL, and where the scale-down damping goes

**`kvCacheOffloading` and NIXL.** The manifest does not set `kvCacheOffloading`. It passes one `--kv-transfer-config` with a `MultiConnector` that lists `NixlConnector` and `OffloadingConnector`, as KServe's [large P/D sample](https://github.com/kserve/kserve/blob/v0.21.0/docs/samples/llmisvc/agentic-tool-calling/nemotron-3-ultra-pd.yaml) does. In KServe v0.21.0's decode and prefill presets, a `--kv-transfer-config` you supply in `VLLM_ADDITIONAL_ARGS` always wins: KServe then adds neither the offloading flag it would build from `kvCacheOffloading` nor the NIXL flag it injects when NIXL is importable. If you set `kvCacheOffloading` without your own flag, KServe passes only the offloading connector and P/D KV transfer stays off. See [docs/provenance.md](../../docs/provenance.md#part-7-kv-transfer-flags).

**Damping goes in the HPA, not in `cooldownPeriod`.** KEDA's `cooldownPeriod` applies only when scaling to zero. With `minReplicas` at 2 and 1, neither role scales to zero, so the 300-second stabilization windows go in `keda.advanced.horizontalPodAutoscalerConfig.behavior`. Leave `horizontalPodAutoscalerConfig.name` unset; KServe names the HPA.

## Priorities

Applies three `InferenceObjective` resources that point at the pool KServe created:

```bash
kubectl apply -f manifests/07-disaggregation-autoscaling/objectives.yaml
```

The application names the class of each request in a header. A batch request, from the article:

```bash
curl -sS http://localhost:8001/support/support-assistant/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -H 'x-llm-d-inference-objective: support-batch' \
  -d '{"model": "support-assistant", "messages": [{"role": "user", "content": "Summarize ticket 4812."}]}'
```

With flow control off, the default, the router rejects requests with a negative priority with HTTP 429 once the pool is saturated. The batch client should treat 429 as "retry later". On router v1.0 the resource moves to `llm-d.ai/v1` with a `poolRefs` list; this file does not apply there.

## The experimental router v1.0.0 configuration

[experimental/selective-pd-epp-config.router-v1.0.0.yaml](experimental/selective-pd-epp-config.router-v1.0.0.yaml) is llm-d-router v1.0.0's `pd-epp-config.yaml` with `nonCachedTokens` set to 2048, the article's example threshold. It lets chat turns skip the prefill role. It needs a KServe release that embeds router v1.0.0 (the v0.22 line); with the pinned KServe v0.21.0 it does not apply. Place it under `spec.router.scheduler.config.inline` when you upgrade the set, and choose the threshold from your own traffic.

## Measure again

[benchmarks/results-template/disaggregation-record.csv](../../benchmarks/results-template/disaggregation-record.csv) holds the article's Step 6 questions with empty columns for your values.
