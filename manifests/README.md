# Manifests

The Kubernetes manifests from Parts 5 to 7, in the order the series applies them. Every file starts with a header that names the article section it comes from, its upstream sources, and whether it is unchanged from the article or composed for this repository. [docs/validation-status.md](../docs/validation-status.md) gives each file's validation status.

## Install order

KServe v0.21.0's dependency definition installs its stack in this order, and the order matters. The Inference Extension CRDs must exist before the gateway starts, or the gateway never learns about `InferencePool` and has to be restarted.

| Order | Component | Version | Installed by |
| --- | --- | --- | --- |
| 1 | cert-manager | v1.17.0 | KServe's installer |
| 2 | Gateway API CRDs, then Inference Extension CRDs | v1.5.1, v1.5.0 | KServe's installer |
| 3 | Envoy Gateway and Envoy AI Gateway, the `envoy` GatewayClass, the `kserve-ingress-gateway` Gateway | v1.8.1, v1.1.0 | KServe's installer, or [05-baseline/gateway.yaml](05-baseline/gateway.yaml) on the Helm-only path |
| 4 | LeaderWorkerSet | v0.8.0 | KServe's installer |
| 5 | KServe: LLMInferenceService CRDs, the controller, the presets | v0.21.0 | KServe's installer or its three Helm charts |
| 6 | kube-prometheus-stack | 94.2.2 | You, in Part 5 |
| 7 | KEDA | 2.20.2 | You, in Part 7 |

Source: [kserve-deps.env](https://github.com/kserve/kserve/blob/v0.21.0/kserve-deps.env) and the [setup scripts](https://github.com/kserve/kserve/tree/v0.21.0/hack/setup) at v0.21.0.

## Rules for applying these files

- **One `support-assistant` at a time.** Every `LLMInferenceService` in this directory is named `support-assistant` in the `support` namespace. The Part 6 cells, the Part 6 variant and the Part 7 manifest are alternatives: applying one replaces the previous one. Never apply a whole directory with `kubectl apply -f manifests/...`.
- **Experimental files never go into the pinned set.** Files under `experimental/` target a different router version. They are not Kubernetes resources and are not meant for `kubectl apply`.
- **The `support` namespace comes first.** `kubectl create namespace support` before the first service.
- **No file here creates cloud resources by itself**, but every `LLMInferenceService` requests GPUs, and GKE's autoscaler, if you enable it, adds GPU nodes to satisfy them. [docs/cost-and-cleanup.md](../docs/cost-and-cleanup.md) lists what each step holds.

## Directories

| Directory | Article | What it holds |
| --- | --- | --- |
| [05-baseline/](05-baseline/) | Part 5 | The gateway, the baseline service, the ServiceMonitor, and the install commands |
| [06-routing-cache/](06-routing-cache/) | Part 6 | The four cells of the routing and CPU-tier measurement, and the scheduler weights variant |
| [07-disaggregation-autoscaling/](07-disaggregation-autoscaling/) | Part 7 | The prefill and decode service with KEDA scaling, the InferenceObjectives, and an experimental router v1.0.0 configuration |
