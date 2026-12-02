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

### Stop the Part 6 service first

Applying this manifest over the running Part 6 service does not work on KServe v0.21.0. Stop the service, apply the manifest, then start it again. **The service is offline from the stop until the new pods have loaded the model.** Outside a lab, treat it as an outage and get it approved.

The update in place fails because of one label. `spec.prefill` changes the main Deployment's `llm-d.ai/role` label from `both` to `decode`. KServe puts that label in `spec.selector`, and a Deployment's selector cannot change after it is created. The controller reconciles workloads before the router, so nothing after the main Deployment changes.

This was reproduced in KServe's envtest suite (a kube-apiserver and etcd, no nodes) with the Part 6 and Part 7 manifests from this repository. [tests/kserve-v0.21.0](../../tests/kserve-v0.21.0/README.md) has the test and its output. It has not been run on a cluster.

| Step in envtest | Main Deployment | Prefill Deployment | Router profile |
| --- | --- | --- | --- |
| Part 6 (cell D) created | role `both` | None | `default`, `single-profile-handler` |
| Part 7 spec applied in place | Unchanged; `MainWorkloadReady=False`, `ReconcileSingleNodeWorkloadError` | None | Unchanged |
| Then an inline P/D router configuration | Unchanged | None | Unchanged |
| Instead: only the main Deployment deleted | role `decode` | Created | **Still** `default`, `single-profile-handler` |
| That, then an inline P/D router configuration | role `decode` | Created | `prefill` and `decode`, `disagg-profile-handler` |
| Instead: stop, apply, start | role `decode` | Created | `prefill` and `decode`, `disagg-profile-handler` |

The row with **Still** comes from `preserveSchedulerConfig` in [scheduler.go](https://github.com/kserve/kserve/blob/v0.21.0/pkg/controller/v1alpha2/llmisvc/scheduler.go). For routers older than 0.11.0 and without an inline configuration, the controller keeps the `--config-text` already on the scheduler Deployment. It generates the P/D one only when there is none.

Run the server-side dry run first, so that a rejected manifest does not become an outage. It validates against the CRD and the webhooks and stores nothing. The stop annotation then makes KServe delete the Deployments, the InferencePool, the Services and the HTTPRoute:

```bash
kubectl apply --dry-run=server -f manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml

kubectl annotate llmisvc support-assistant -n support serving.kserve.io/stop=true
kubectl wait --for=delete -n support --timeout=5m \
  deployment/support-assistant-kserve deployment/support-assistant-kserve-router-scheduler

kubectl apply -f manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml
kubectl annotate llmisvc support-assistant -n support serving.kserve.io/stop-

kubectl get deploy -n support
kubectl get scaledobjects -n support
kubectl get llmisvc support-assistant -n support \
  -o jsonpath='{range .status.conditions[*]}{.type}{"\t"}{.status}{"\t"}{.reason}{"\n"}{end}'
```

KServe creates a KEDA `ScaledObject` per role. The conditions now include `PrefillWorkloadReady`, `ScalingReady` and `PrefillScalingReady`, all rolled into `WorkloadsReady`.

Going back to Part 6 changes the selector again, so use the same order.

### Check the router profile

Read-only:

```bash
kubectl get deployment support-assistant-kserve-router-scheduler -n support \
  -o jsonpath='{range .spec.template.spec.containers[?(@.name=="main")].args[*]}{@}{"\n"}{end}' \
  | grep -E 'type: .*(profile-handler|decider)|^- name:'
```

Expected, from the Deployment the controller generated in envtest:

```text
- type: always-disagg-pd-decider
  type: disagg-profile-handler
- name: prefill
- name: decode
```

Compare plugins and profile names rather than the whole text. KServe rewrites the configuration text and adds a `metrics-data-source` plugin.

If you see `single-profile-handler`, the pool still selects both roles, so a request can go to a prefill pod and nothing is disaggregated. Do not edit the Deployment; the controller owns it. Use one of these instead:

- Stop and start the service.
- Set the P/D configuration in `spec.router.scheduler.config.inline`, which has priority over the preserved one. Its text is in [scheduler.go](https://github.com/kserve/kserve/blob/v0.21.0/pkg/controller/v1alpha2/llmisvc/scheduler.go), `schedulerConfigText`, P/D branch.

The Deployment's strategy is `Recreate`, so the picker is away during the rollout. `failureMode: FailOpen` keeps requests flowing to the pool, without cache-aware placement.

### Check which connector each role got

Read-only. Read your flag from the environment and the result from the logs. The pod's command cannot tell you, because it holds KServe's whole launch script:

```bash
kubectl get deployment support-assistant-kserve support-assistant-kserve-prefill -n support \
  -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.spec.template.spec.containers[?(@.name=="main")].env[?(@.name=="VLLM_ADDITIONAL_ARGS")].value}{"\n"}{end}'

kubectl logs -n support deployment/support-assistant-kserve -c main | grep -E '\[kv-transfer\]|Creating v1 connector'
kubectl logs -n support deployment/support-assistant-kserve-prefill -c main | grep -E '\[kv-transfer\]|Creating v1 connector'
```

Decode should log `Creating v1 connector with name: MultiConnector`, and prefill the same line with `NixlConnector` (vLLM `kv_connector/factory.py`, the same at v0.26.0 and v0.34.0). A `[kv-transfer]` line means the preset's script did not find your flag.

This shows which connector vLLM built. It does not show that a transfer works. For that, watch `vllm:nixl_bytes_transferred` and `vllm:nixl_num_failed_transfers` while a document is served. Nobody has run that with these manifests.

## kvCacheOffloading with NIXL, and the scale-down damping

**`kvCacheOffloading` and NIXL.** The manifest does not set `kvCacheOffloading`. It passes one `--kv-transfer-config` per role. Decode gets a `MultiConnector` that lists `NixlConnector` and `OffloadingConnector`, as KServe's [large P/D sample](https://github.com/kserve/kserve/blob/v0.21.0/docs/samples/llmisvc/agentic-tool-calling/nemotron-3-ultra-pd.yaml) does. Prefill gets `NixlConnector`.

KServe v0.21.0's presets choose per role, in this order:

1. A flag in `VLLM_ADDITIONAL_ARGS` or the container's args.
2. The `OffloadingConnector` built from that role's `kvCacheOffloading`, on vLLM 0.22.0 or later. Decode reads `spec.kvCacheOffloading`, prefill reads `spec.prefill.kvCacheOffloading`.
3. `NixlConnector`, if Python can import `nixl`.
4. Nothing.

[tests/kserve-v0.21.0](../../tests/kserve-v0.21.0/README.md) renders the presets with this manifest and seven variations and prints the flags vLLM would receive: exactly one per role as published. See [docs/provenance.md](../../docs/provenance.md#part-7-kv-transfer-flags).

**Scale-down damping.** The HPA's default scale-down stabilization window, 300 seconds, does the damping. The manifest keeps it by setting no `behavior`. KEDA's `cooldownPeriod` does not help, because it applies only when scaling to zero, and neither role scales to zero.

llm-d's recipe also sets a 300-second scale-up window. KServe v0.21.0 cannot take it. Its CRD rule for `keda.advanced.horizontalPodAutoscalerConfig` evaluates `size(...name) == 0` without `has(...)`, so a block without `name` is rejected. An empty `name` is dropped by the controller's own update, which is then rejected. See [docs/provenance.md](../../docs/provenance.md#part-7-the-hpa-behavior-block).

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
