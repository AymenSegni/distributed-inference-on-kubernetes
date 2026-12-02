# Failure modes to test

From Part 8, [Failure modes to test](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2#failure-modes-to-test). The runbook starts from a symptom you noticed. These are failures to cause on purpose, on a lab cluster, before production causes them for you. Each layer has a documented behaviour when its neighbour fails, and in one case the documentation and the code disagree.

## Run these only in a sandbox

Every exercise below breaks something on purpose. Run them only on an isolated, disposable cluster that serves no real users, with your `kubectl` context pointing at it. Nothing in this repository runs them for you. Confirm the context before each one:

```bash
kubectl config current-context
```

The exercise steps are this repository's reading of the article's "How to test it" column. Nobody has run them with these manifests. Record what you observe in a copy of [benchmarks/results-template/failure-exercises.csv](../benchmarks/results-template/failure-exercises.csv), next to your Part 5 record.

## The documented behaviour

From the article:

| Failure | What the stack does | How to test it | Source |
| --- | --- | --- | --- |
| The Endpoint Picker is unreachable | KServe's scheduler preset sets the InferencePool's `failureMode: FailOpen`, so the gateway forwards each request to a pod of its own choosing. The API's default, `FailClose`, drops the requests instead. | Scale the picker's Deployment to 0 under load. Requests should keep succeeding while the hit rate falls. | Inference Extension v1.5.0 `api/v1/inferencepool_types.go`; KServe v0.21.0 `config-llm-scheduler.yaml` |
| A prefill pod fails during a P/D request | llm-d's P/D architecture doc says the sidecar falls back to decode-only on a prefill server error. The sidecar code at router v0.10.0 and v1.0.0 returns the prefill error to the client instead. It retries 502, 503 and 504 only when `--prefill-max-retries` is above its default of 0. | Kill a prefill pod while documents are in flight, and count client errors. If they appear, decide whether to set the retry flag. | llm-d v1.0.0 `docs/architecture/disaggregation/pd-disaggregation.md`; llm-d-router `pkg/sidecar/proxy/connector_nixlv2.go` and `options.go` |
| Loading KV cache fails | vLLM's `kv_load_failure_policy` decides. `fail`, the default and the value Part 7 sets, ends the request with an error. `recompute` reschedules it to recompute the blocks that failed to load. | Block the NIXL ports of the prefill pods with a NetworkPolicy, after checking that your cluster enforces one (below). Then compare the two policies on error rate and TTFT. | vLLM v0.34.0 `vllm/config/kv_transfer.py` |
| Prometheus is unavailable | Without a `fallback` block, KEDA stops passing the failing metric to the HPA, which then has nothing to act on. With one, after `failureThreshold` consecutive failures KEDA drives the HPA to `fallback.replicas`, or keeps the current count with `behavior: currentReplicas`. KServe v0.21 passes `fallback` through `spec.scaling.keda`. | Scale Prometheus to 0 during a ramp. Check which of the two behaviours you configured actually happens. | KEDA 2.20 ScaledObject spec; KServe v0.21.0 v1alpha2 API types |
| A Spot GPU node is reclaimed | GKE shuts the node down gracefully over 30 seconds by default, and regular Pods get 15 of them. Answers still streaming from that pod are cut off. The Deployment recreates the pod wherever a GPU is free, and the new pod needs minutes to load the model. | Delete a GPU node under load. Measure the error burst and the time until goodput recovers, and keep `minReplicas` high enough that one loss does not empty a role. | GKE documentation, Spot VMs |
| A new adapter underperforms | Two `LLMInferenceService` objects that set the same `router.route.group` share one route, split by `weight`. They only share traffic when they serve the same model names, so give the new adapter the same name in both. Setting the new member's `weight` to 0, or annotating it with `serving.kserve.io/stop`, sends all traffic back to the old one. | Serve the new adapter as a second member at a small weight, then roll it back under load and check whether any request fails during the switch. | KServe v0.21.0 v1alpha2 API types and `router_group.go` |

## Exercise steps

Generate load first with one of the [benchmark configurations](../benchmarks/README.md), so that each failure happens under traffic.

### The Endpoint Picker is unreachable

Prerequisite: routing on (Part 6 cell B or D, or Part 7). Stops the picker's pods:

```bash
kubectl scale deployment support-assistant-kserve-router-scheduler -n support --replicas=0
```

Watch client errors and the prefix cache hit rate. KServe's controller owns this Deployment and may restore its replica count on its next reconcile, which would shorten the test; note whether it does. Restore:

```bash
kubectl scale deployment support-assistant-kserve-router-scheduler -n support --replicas=1
```

### A prefill pod fails during a P/D request

Prerequisite: the Part 7 service, with the documents benchmark running. Deletes one prefill pod; its Deployment creates a replacement, which takes minutes to load the model:

```bash
PREFILL_POD=$(kubectl get pods -n support -o name | grep -- '-prefill-' | head -1)
kubectl delete -n support "$PREFILL_POD"
```

Count client errors during the gap. The article reports that the sidecar code returns the prefill error rather than falling back.

### Loading KV cache fails

Prerequisite: the Part 7 service, on an isolated lab cluster, with NIXL over TCP on the pod network. The exercise blocks the NIXL ports of the prefill pods with a NetworkPolicy. A NetworkPolicy filters TCP, UDP and SCTP on the pod network. Do not expect it to stop a transfer over a separate RDMA fabric.

**Check enforcement first.** The API server accepts a NetworkPolicy whether or not anything enforces it, so an accepted object proves nothing. On GKE, [enforcement](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/network-policy) comes from Dataplane V2, or from the Calico add-on enabled for both the control plane and the nodes. The Part 5 cluster command asks for neither. Read-only:

```bash
kubectl config current-context

gcloud container clusters describe CLUSTER_NAME --location CONTROL_PLANE_LOCATION \
  --format="yaml(networkConfig.datapathProvider,networkPolicy,addonsConfig.networkPolicyConfig)"
```

Read the result like this:

- `datapathProvider: ADVANCED_DATAPATH` is Dataplane V2.
- Otherwise, look for `networkPolicy.enabled: true`. The add-on setting alone does not cover the nodes.
- With neither, do not run this exercise. The policy would do nothing, and the result would look like resilience. Create a separate lab cluster with `--enable-dataplane-v2` (it cannot be added later), or accept that enabling Calico recreates the nodes.

**The policy.** It blocks NIXL and leaves port 8000 open, because the decode pod's sidecar sends the prefill request there. A policy that blocks everything fails that request first. That is the previous exercise, and it never reaches `kv_load_failure_policy`.

Save this as `block-nixl.yaml`. It has not been applied to a cluster. The labels are the ones KServe v0.21.0's controller generates (checked in envtest). Port 8000 is the prefill preset's, and NIXL's handshake port is vLLM's default 5600:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: block-nixl
  namespace: support
spec:
  podSelector:
    matchLabels:
      app.kubernetes.io/name: support-assistant
      llm-d.ai/role: prefill
  policyTypes: [Ingress]
  ingress:
    - ports:
        - protocol: TCP
          port: 8000            # prefill requests and metrics still get in
```

**The probe.** It opens and closes one TCP connection per port, from a decode pod to a prefill pod. Run it before the policy, while it is applied, and after you delete it:

```bash
PREFILL_IP=$(kubectl get pods -n support -l app.kubernetes.io/name=support-assistant,llm-d.ai/role=prefill \
  -o jsonpath='{.items[0].status.podIP}')

for PORT in 8000 5600; do
  kubectl exec -n support deployment/support-assistant-kserve -c main -- python3 -c '
import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), 5).close()
    print(sys.argv[2], "open")
except OSError as error:
    print(sys.argv[2], "blocked:", error)' "$PREFILL_IP" "$PORT"
done
```

| When | 8000 | 5600 | If not |
| --- | --- | --- | --- |
| Before the policy | open | open | There is nothing to block; fix the service first |
| Policy applied (allow a minute) | open | blocked | Not enforced: stop, the result would mean nothing |
| Policy deleted | open | open | Not recovered: do not start another exercise |

**The test.** Apply the policy, probe, then delete one decode pod. vLLM keeps the NIXL handshakes a pod has already completed (`_ensure_handshake` in `nixl/base_worker.py`), so only a new pod has to make one through the block. The replacement takes minutes to load the model:

```bash
kubectl apply -f block-nixl.yaml

DECODE_POD=$(kubectl get pods -n support -l app.kubernetes.io/name=support-assistant,llm-d.ai/role=decode -o name | head -1)
kubectl delete -n support "$DECODE_POD"
```

Send documents and read `vllm:nixl_num_failed_transfers` on the new decode pod. In vLLM v0.26.0 and v0.34.0 a failed handshake counts there. If it does not move, no KV load failed, whatever the error rate says.

To compare the two policies, change `"kv_load_failure_policy":"fail"` to `"recompute"` in the decode role's `--kv-transfer-config` in [support-assistant-pd.yaml](../manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml), apply it, and repeat.

**Clean up and confirm recovery.** Delete the policy, probe until both ports are open, and wait for a document to complete:

```bash
kubectl delete networkpolicy block-nixl -n support
```

### Prometheus is unavailable

Prerequisite: the Part 7 service with KEDA scaling. kube-prometheus-stack runs Prometheus from a `Prometheus` custom resource; setting its replicas to 0 stops it. Find its name first:

```bash
kubectl get prometheus -n monitoring
```

```bash
PROMETHEUS_NAME=REPLACE_WITH_NAME_FROM_ABOVE
kubectl patch prometheus "$PROMETHEUS_NAME" -n monitoring --type merge -p '{"spec":{"replicas":0}}'
kubectl get scaledobjects,hpa -n support -w
```

The Part 7 manifest sets no `fallback`, so the documented behaviour is that the HPA stops acting. Restore:

```bash
kubectl patch prometheus "$PROMETHEUS_NAME" -n monitoring --type merge -p '{"spec":{"replicas":1}}'
```

### A Spot GPU node is reclaimed

Prerequisite: at least two GPU nodes, so the service keeps a replica. This deletes a GPU VM. The node pool's managed instance group creates a replacement VM, which bills from the moment it starts. It approximates a Spot reclaim; it is not the same event, and GKE's graceful shutdown timing may differ:

```bash
kubectl get nodes -l cloud.google.com/gke-accelerator=nvidia-h100-80gb -o wide
gcloud compute instances delete NODE_NAME --zone ZONE
```

Measure the error burst and the time until goodput returns to its level before the deletion.

### A new adapter underperforms

Prerequisite: a LoRA adapter served through KServe, which this repository does not package; see [post-training/adapter-handoff-design.md](../post-training/adapter-handoff-design.md). The procedure is the article's: serve the new adapter as a second `LLMInferenceService` in the same `router.route.group` at a small `weight`, then set its `weight` to 0 under load and count failed requests during the switch.
