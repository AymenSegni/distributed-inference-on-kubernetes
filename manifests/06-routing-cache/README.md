# Part 6: cache-aware routing and the CPU tier

Article: [Cache-Aware Routing and KV Cache Tiers](https://aymensegni.com/posts/distributed-inference-06-routing-kv-cache). Part 6 makes two changes to the same `LLMInferenceService`: the llm-d router in front of the replicas, and a 100 GiB CPU tier under each replica's KV cache. Both raise the hit rate, so the article measures them in four combinations instead of together.

## Files

| File | Cell | Routing | CPU tier | Form |
| --- | --- | --- | --- | --- |
| [cells/cell-a-baseline-two-replicas.yaml](cells/cell-a-baseline-two-replicas.yaml) | A | off | off | Composed: Part 5's baseline with `replicas: 2` |
| [cells/cell-b-routing.yaml](cells/cell-b-routing.yaml) | B | on | off | Composed: A plus `router.scheduler` and `router.gateway` |
| [cells/cell-c-cpu-tier.yaml](cells/cell-c-cpu-tier.yaml) | C | off | on | Composed: A plus `kvCacheOffloading` and the larger memory request |
| [cells/cell-d-routing-cpu-tier.yaml](cells/cell-d-routing-cpu-tier.yaml) | D | on | on | As published: the article's `support-assistant-routed.yaml` |
| [variants/scheduler-weights-override.yaml](variants/scheduler-weights-override.yaml) | D with a custom policy | on | on | Composed: the article's inline policy excerpt placed into cell D |

The article defines cells A to C in a table rather than as files. They are composed here so that each cell is one file you can apply and diff against the others. All five files define the same resource; apply one at a time.

## GPU nodes for this step

Every cell runs two replicas, one GPU each. The Part 5 node pool has one node, so resize it to two first. This command is not in the article; the second node bills until you resize the pool down or delete it, and `gcloud` asks for confirmation:

```bash
gcloud container clusters resize CLUSTER_NAME \
  --location CONTROL_PLANE_LOCATION \
  --node-pool h100-pool \
  --num-nodes 2
```

## Apply a cell

Replaces the running `support-assistant` with the chosen cell. KServe keeps the vLLM pods where it can and restarts them when their configuration changes. Cells B and D also create the router objects: an `InferencePool`, the Endpoint Picker Deployment and its Service:

```bash
kubectl apply -f manifests/06-routing-cache/cells/cell-b-routing.yaml

kubectl get inferencepool -n support
kubectl get pods -n support -l app.kubernetes.io/component=llminferenceservice-router-scheduler
kubectl get llmisvc support-assistant -n support \
  -o jsonpath='{range .status.conditions[*]}{.type}{"\t"}{.status}{"\n"}{end}'
```

With routing on, the conditions include `InferencePoolReady` and `SchedulerWorkloadReady` under `RouterReady`.

Cells C and D request 160Gi of memory per pod and limit it to 180Gi, because the pinned host memory of the CPU tier counts against the container. `a3-highgpu-1g` has 234 GB; a machine type with less memory needs a smaller tier.

## The router's default policy

`scheduler: {}` does not mean "no configuration". On a stock KServe v0.21.0 install, the Endpoint Picker runs router v0.10.0 with a profile generated in KServe's Go code: `prefix-cache-scorer` (weight 3), `queue-scorer` (2), `kv-cache-utilization-scorer` (2) and `no-hit-lru-scorer` (2), then `max-score-picker`. The text is in [scheduler.go at v0.21.0](https://github.com/kserve/kserve/blob/v0.21.0/pkg/controller/v1alpha2/llmisvc/scheduler.go), function `schedulerConfigText`.

To change it, apply [variants/scheduler-weights-override.yaml](variants/scheduler-weights-override.yaml) instead of cell D. An inline `router.scheduler.config` always wins over the generated default. Change one weight at a time and re-run the benchmark after each change.

Going back is not symmetric. This comes from reading KServe v0.21.0's `preserveSchedulerConfig` in `scheduler.go`, not from a test: when a service has no inline configuration, the controller keeps the `--config-text` already on the existing scheduler Deployment. Applying cell B or D after the variant may therefore keep the custom weights and skew the 2x2. Check which weights the picker runs (read-only):

```bash
kubectl get deployment support-assistant-kserve-router-scheduler -n support \
  -o jsonpath='{.spec.template.spec.containers[?(@.name=="main")].args}' \
  | tr ',' '\n' | grep -o 'weight: [0-9]*'
```

The stock profile shows weights 2, 2, 3 and 2. If you see the variant's 5, delete the scheduler Deployment so the controller recreates it with the stock default; the InferencePool's `failureMode: FailOpen` keeps requests flowing meanwhile, without cache-aware placement:

```bash
kubectl delete deployment support-assistant-kserve-router-scheduler -n support
```

Use the plugin names above with router v0.10.0. llm-d 1.0's guides use a different vocabulary (`approx-prefix-cache-producer`, `prefix-cache-affinity-filter`, `token-load-scorer`, `apiVersion: llm-d.ai/v1`) that applies only to routers from 0.11.0 on.

## Read the router's metrics

Starts a background port-forward to the Endpoint Picker's metrics port and lists the metric families this router version exposes:

```bash
kubectl port-forward -n support svc/support-assistant-epp-service 9090:9090 &

# List the metric families this router version exposes
curl -s localhost:9090/metrics | grep -v '^#' | cut -d'{' -f1 | cut -d' ' -f1 | sort -u
```

## Linked upstream, not copied

The article quotes these KServe v0.21.0 samples as excerpts. They are not adapted to the support assistant, so this repository links them instead of packaging untested variants:

- Disk tiers below the CPU (`kvCacheOffloading.secondary`): [kv-cache-offloading sample](https://github.com/kserve/kserve/blob/v0.21.0/docs/samples/llmisvc/kv-cache-offloading/llm-inference-service-kv-cache-offloading.yaml).
- Precise prefix-cache routing on router v0.10.0: [precise prefix routing sample](https://github.com/kserve/kserve/blob/v0.21.0/docs/samples/llmisvc/precise-prefix-kv-cache-routing/llm-inference-service-qwen2-7b-gpu-kv-cache-routing.yaml). To adapt it, change the model name in the KV events topic and keep the block size identical on the router and vLLM sides. llm-d 1.0 reverses the direction of the KV event connections; take the vLLM flags and the router configuration from the same release.

## Measure

The four cells, three benchmarks and the formulas for each effect are in [benchmarks/README.md](../../benchmarks/README.md).
