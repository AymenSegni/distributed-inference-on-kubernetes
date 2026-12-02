# Part 5: the platform and a baseline

Article: [Building the Platform and a Baseline](https://aymensegni.com/posts/distributed-inference-05-platform-baseline). This directory holds the files and commands to build the simplest version of the design: one `LLMInferenceService`, no router, no cache tier, and Prometheus watching it. The benchmark that follows is in [benchmarks/](../../benchmarks/).

Every command below is from the article. Each one says what it creates, because several of them cost money from the moment they run.

## Files

| File | What it is |
| --- | --- |
| [support-assistant-baseline.yaml](support-assistant-baseline.yaml) | The support assistant: Qwen3.6-27B-FP8 on one H100, routed through a plain Service |
| [servicemonitor.yaml](servicemonitor.yaml) | KServe's ServiceMonitor for `LLMInferenceService` pods, scoped to the `support` namespace |
| [gateway.yaml](gateway.yaml) | The `kserve-ingress-gateway` Gateway, for the Helm-only install path |

## Step 1: a cluster with a GPU

Creates a GKE Standard cluster on the rapid channel with a default node pool of one node per zone: one node if `CONTROL_PLANE_LOCATION` is a zone, usually three if it is a region. Replace the uppercase placeholders. From Google's tutorial [Serve Gemma using GPUs with vLLM](https://docs.cloud.google.com/kubernetes-engine/docs/tutorials/serve-gemma-gpu-vllm):

```bash
gcloud container clusters create CLUSTER_NAME \
    --project=PROJECT_ID \
    --location=CONTROL_PLANE_LOCATION \
    --workload-pool=PROJECT_ID.svc.id.goog \
    --release-channel=rapid \
    --num-nodes=1
```

Adds a Spot node pool with one `a3-highgpu-1g` node (one H100 80 GB). GKE installs the NVIDIA driver. The article assembled this line from the GKE GPU node pool template and the A3 High machine table; no GKE page has this exact command, so test it in your project:

```bash
gcloud container node-pools create h100-pool \
  --accelerator type=nvidia-h100-80gb,count=1,gpu-driver-version=default \
  --machine-type a3-highgpu-1g \
  --spot \
  --cluster CLUSTER_NAME \
  --location CONTROL_PLANE_LOCATION \
  --node-locations ZONE \
  --num-nodes 1
```

Read-only check. The node should report `nvidia.com/gpu: 1` under both capacity and allocatable:

```bash
kubectl get nodes -L cloud.google.com/gke-accelerator
kubectl describe nodes -l cloud.google.com/gke-accelerator=nvidia-h100-80gb | grep -A2 "nvidia.com/gpu"
```

## Step 2: the gateway and KServe

Choose one of the two paths.

> [!WARNING]
> **The one-shot path creates a billed load balancer with a public address.** Use a lab project without real prompts or private data. The listener is plain HTTP on port 80, and nothing in this repository adds authentication. After Step 3, anyone who finds the address can send prompts to your model.
>
> The address comes from Envoy Gateway. Version 1.8.1 exposes each Gateway through a Service of type `LoadBalancer` unless an `EnvoyProxy` sets another type. Neither KServe v0.21.0's setup scripts nor the Envoy AI Gateway v1.1.0 values they apply set one. On GKE 1.37, [Google documents](https://docs.cloud.google.com/kubernetes-engine/docs/concepts/service-load-balancer) that such a Service gets a regional external passthrough Network Load Balancer. Its [firewall rule](https://docs.cloud.google.com/kubernetes-engine/docs/concepts/firewall-rules) accepts any source unless `loadBalancerSourceRanges` is set.
>
> The exercises reach the gateway with `kubectl port-forward` and do not need the address. Envoy Gateway can use a `ClusterIP` Service instead, which has no address outside the cluster: set `spec.provider.kubernetes.envoyService.type` in an `EnvoyProxy` named by the Gateway's `spec.infrastructure.parametersRef`. That is not part of KServe's install and has not been run here.
>
> [docs/cost-and-cleanup.md](../../docs/cost-and-cleanup.md#remove-the-gateways-load-balancer-without-deleting-the-cluster) has the removal command.

**One-shot script.** Installs cert-manager, the Gateway API and Inference Extension CRDs, Envoy Gateway, the `envoy` GatewayClass and `kserve-ingress-gateway` Gateway, LeaderWorkerSet and KServe, cluster-wide. Download the script and read it before you run it:

```bash
curl -sL -o llmisvc-full-install-with-manifests.sh \
  "https://github.com/kserve/kserve/releases/download/v0.21.0/llmisvc-full-install-with-manifests.sh"
less llmisvc-full-install-with-manifests.sh
bash llmisvc-full-install-with-manifests.sh
```

The article pipes the same URL straight into `bash`, which is the form in KServe's quickstart. The commands above split it so you read the script first.

**Helm charts only**, if you already manage cert-manager, the Gateway API CRDs, the Inference Extension CRDs and a gateway yourself. Installs the KServe LLM CRDs, the controller, and then the presets. It creates no Gateway and no load balancer. From the KServe 0.21 install page:

```bash
helm install kserve-llmisvc-crd oci://ghcr.io/kserve/charts/kserve-llmisvc-crd \
  --version v0.21.0 \
  --namespace kserve \
  --create-namespace

helm install kserve-llmisvc-resources oci://ghcr.io/kserve/charts/kserve-llmisvc-resources \
  --version v0.21.0 \
  --create-namespace \
  --namespace kserve \
  --wait

kubectl rollout status deployment/llmisvc-controller-manager -n kserve

helm upgrade --install kserve-runtime-configs oci://ghcr.io/kserve/charts/kserve-runtime-configs \
  --version v0.21.0 \
  --namespace kserve \
  --reuse-values \
  --set kserve.llmisvcConfigs.enabled=true
```

The `rollout status` line comes from the article's warning: the presets fail with "connection refused" if the controller's webhook is not serving yet. On this path, apply [gateway.yaml](gateway.yaml) once Envoy Gateway and the `envoy` GatewayClass exist.

Read-only checks. The `kubectl get svc` line shows what the gateway exposes: expect `LoadBalancer` under `TYPE` and, once assigned, a public address under `EXTERNAL-IP`. The last command should list presets such as `kserve-config-llm-template` and `kserve-config-llm-scheduler`:

```bash
kubectl rollout status deployment/llmisvc-controller-manager -n kserve
kubectl get gatewayclass envoy
kubectl get gateway kserve-ingress-gateway -n kserve
kubectl get svc -n envoy-gateway-system -l serving.kserve.io/gateway=kserve-ingress-gateway
kubectl get llminferenceserviceconfigs.serving.kserve.io -A
```

## Step 3: one model, one resource

Creates the namespace and the service. KServe creates a Deployment, a Service, an HTTPRoute, a ServiceAccount with a Role, and a TLS secret from it. The pod requests one GPU and downloads about 28 GB of weights on first start:

```bash
kubectl create namespace support
kubectl apply -f manifests/05-baseline/support-assistant-baseline.yaml

kubectl get llmisvc -n support -w
```

Follow the weights download and the vLLM startup. Watch the vLLM log for the KV cache size in tokens; Part 2 estimates about 730,000 for FP8 weights and a BF16 cache on an 80 GB GPU:

```bash
POD=$(kubectl get pods -n support -l app.kubernetes.io/name=support-assistant -o name | head -1)

kubectl logs -n support "$POD" -c storage-initializer -f   # the weights download
kubectl logs -n support "$POD" -c main -f                  # vLLM startup
```

Read the conditions when something is wrong. `Ready` combines `PresetsCombined`, `WorkloadsReady` and `RouterReady`:

```bash
kubectl get llmisvc support-assistant -n support \
  -o jsonpath='{range .status.conditions[*]}{.type}{"\t"}{.status}{"\t"}{.reason}{"\n"}{end}'
```

KServe v0.21's preset runs `ghcr.io/llm-d/llm-d-cuda:v0.9.0`, which contains vLLM v0.26.0 according to the llm-d v0.9.0 release notes. If the `main` container logs that the model architecture is not supported, set `image` on the `main` container to an upstream vLLM release and `securityContext.runAsUser: 2000`, as the article's callout describes. [docs/compatibility-matrix.md](../../docs/compatibility-matrix.md) has the image digests.

## Step 4: the first request

Starts a local port-forward to the Envoy Service in the background, then sends one chat request. The port-forward line is verbatim from KServe's getting-started guide:

```bash
# shellcheck disable=SC2046 # verbatim from KServe's guide; the subshell returns exactly one service name
kubectl port-forward $(kubectl get svc -n envoy-gateway-system -l serving.kserve.io/gateway=kserve-ingress-gateway --no-headers -o name)  -n envoy-gateway-system 8001:80 &

curl -sS http://localhost:8001/support/support-assistant/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "support-assistant",
    "messages": [
      {"role": "system", "content": "You are the internal support assistant."},
      {"role": "user", "content": "How do I reset my VPN token?"}
    ],
    "max_tokens": 200
  }'
```

## Step 5: see what vLLM sees

Installs Prometheus, the Prometheus Operator, Grafana and their exporters in the `monitoring` namespace. The two selector settings let Prometheus pick up monitors that do not carry the chart's release label:

```bash
helm install prometheus-stack oci://ghcr.io/prometheus-community/charts/kube-prometheus-stack \
  --version 94.2.2 \
  --namespace monitoring --create-namespace \
  --set prometheus.prometheusSpec.podMonitorSelectorNilUsesHelmValues=false \
  --set prometheus.prometheusSpec.serviceMonitorSelectorNilUsesHelmValues=false

kubectl apply -n monitoring -f manifests/05-baseline/servicemonitor.yaml
```

The ServiceMonitor has no namespace in its metadata, as in KServe's sample, so the command above places it in `monitoring`; its `namespaceSelector` still points at `support`. Check in the Prometheus UI that `vllm:num_requests_running` and `vllm:kv_cache_usage_perc` have data before you benchmark. KServe v0.21.0's own test setup installs kube-prometheus-stack 83.4.0, not 94.2.2; see [docs/compatibility-matrix.md](../../docs/compatibility-matrix.md).

## When it does not come up

From the article:

| Symptom | Likely cause | What to do |
| --- | --- | --- |
| `PresetsCombined` is False, reason `ConfigNotFound` | The preset configs are not installed | Install `kserve-runtime-configs` with `kserve.llmisvcConfigs.enabled=true`, after the controller is ready |
| Pod stays Pending | No GPU node, or no quota | Check the node pool, the H100 quota in your zone, and that the `nodeSelector` matches the node label |
| `storage-initializer` fails or is evicted | Not enough ephemeral storage for 28 GB of weights | Give the node a larger boot disk, or cache the model on a volume (KServe's `LocalModelCache`) |
| `main` exits with an unsupported architecture | The preset image's vLLM is too old for the model | Override the image with an upstream vLLM release |
| `main` runs out of memory at startup | `--max-model-len` larger than the cache can hold | Lower it, or check that the FP8 checkpoint is the one being loaded |
| The gateway returns 404 | Wrong path or wrong model name | Use `/<namespace>/<name>/v1/...` and the `spec.model.name` value as `"model"` |
| No vLLM metrics in Prometheus | The ServiceMonitor is not selected, or the namespace is wrong | Check the `release` label, the selector settings and `namespaceSelector` |

## Tear down this part

Deletes the service and its pods, which releases the GPU. The node pool keeps billing for its node until you delete it:

```bash
kubectl delete -f manifests/05-baseline/support-assistant-baseline.yaml
gcloud container node-pools delete h100-pool --cluster CLUSTER_NAME --location CONTROL_PLANE_LOCATION
```

To remove everything, delete the cluster as described in [docs/cost-and-cleanup.md](../../docs/cost-and-cleanup.md).
