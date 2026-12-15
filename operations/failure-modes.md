# Failure modes to test

From Part 8, [Failure modes to test](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2#failure-modes-to-test). The runbook starts from a symptom you noticed. These are failures to cause on purpose, on a lab cluster, before production causes them for you. Each layer has a documented behaviour when its neighbour fails, and in several cases the documentation, the API and the code disagree. The table and the notes below follow the article's corrected text of 14 December 2026 ([corrections.md](../docs/corrections.md)).

The exercises are executable now: [failure-contract.yaml](failure-contract.yaml) holds each one as data, and [failure-runner](failure-runner/README.md) runs the CPU-tier adapters in [exercises/](exercises/README.md) on the disposable [CPU lab](cpu-lab/). The manual steps below remain as a reading aid.

## Run these only in a sandbox

Every exercise below breaks something on purpose. Run them only on an isolated, disposable cluster that serves no real users. A context name alone does not identify a cluster; `failure-runner` checks the cluster's own identity markers against an allowlist before every mutation. If you run a step by hand, confirm at least the context before each one:

```bash
kubectl config current-context
```

The exercise steps are this repository's reading of the article's "How to test it" column. Nobody has run them with these manifests. Record what you observe in a copy of [benchmarks/results-template/failure-exercises.csv](../benchmarks/results-template/failure-exercises.csv), next to your Part 5 record.

## The documented behaviour

From the article:

| Failure | What the stack does | How to test it | Source |
| --- | --- | --- | --- |
| The Endpoint Picker is unreachable | KServe's scheduler preset sets the InferencePool's `failureMode: FailOpen`. In the API, that means the gateway forwards each request to a pod of its own choosing, while the default, `FailClose`, drops it. On this stack the field has no effect: Envoy AI Gateway v1.1.0 builds the picker's filter fail-closed and never reads `failureMode`, so requests on the inference route fail while the picker is down. That conclusion comes from the code and has not been observed on a cluster. | Scale the picker's Deployment to 0 under load. Expect prompt rejections, record their status code, and check that no request succeeds without the picker. | Inference Extension v1.5.0 `api/v1/inferencepool_types.go`; KServe v0.21.0 `config-llm-scheduler.yaml`; Envoy AI Gateway v1.1.0 `internal/extensionserver/inferencepool.go` |
| A prefill pod fails during a P/D request | llm-d's P/D architecture doc says the sidecar falls back to decode-only on a prefill server error. The sidecar code at router v0.10.0 and v1.0.0 returns the prefill error to the client instead. It retries 502, 503 and 504 only when `--prefill-max-retries` is above its default of 0, and each retry goes to the same prefill host. On the preset image (vLLM v0.26.0), a decode pod can also fail every request, or crash, for up to an hour after a prefill pod restarts, because it caches the dead peer's NIXL agent. | Kill a prefill pod while documents are in flight, and count client errors. If they appear, decide whether to set the retry flag. After the replacement is Ready, send documents again and check the decode pods for errors and restarts. | llm-d v1.0.0 `docs/architecture/disaggregation/pd-disaggregation.md` and `docs/operations/disaggregation/vllm.md`; llm-d-router `pkg/sidecar/proxy/connector_nixlv2.go` and `options.go` |
| Loading KV cache fails | vLLM's `kv_load_failure_policy` decides. `fail`, the default and the value Part 7 sets, ends the request with an error. `recompute` reschedules it to recompute the blocks that failed to load. | Block the NIXL ports of the prefill pods with a NetworkPolicy, after checking that your cluster enforces one (below) and that no broader policy allows the same traffic: policies add up, so a blocking policy cannot revoke another policy's allow. Then compare the two policies on error rate and TTFT. | vLLM v0.34.0 `vllm/config/kv_transfer.py` |
| Prometheus is unavailable | Without a `fallback` block, KEDA stops passing the failing metric to the HPA, which then has nothing to act on. With one, after `failureThreshold` consecutive failures KEDA drives the HPA to `fallback.replicas`, or keeps the current count with `behavior: currentReplicas`. KServe v0.21 passes `fallback` through `spec.scaling.keda`. Both behaviors assume Prometheus returns an error. KEDA's Prometheus scaler defaults to `ignoreNullValues: true`, so a query that matches no series reads as 0: if Prometheus is up but has lost the vLLM targets, no fallback triggers, and the HPA scales toward `minReplicas`. Set `ignoreNullValues: "false"` on every trigger. | Scale Prometheus to 0 during a ramp, and separately remove the vLLM series while Prometheus stays up. Check which behavior you configured actually happens in each case. | KEDA 2.20 ScaledObject spec and Prometheus scaler; KServe v0.21.0 v1alpha2 API types |
| A Spot GPU node is reclaimed | GKE shuts the node down gracefully over 30 seconds by default, and regular Pods get 15 of them. KServe's preset needs 60: a 15 s `preStop` sleep, then up to 40 s of vLLM draining, inside a 60 s grace period. So vLLM is killed before it drains, and answers still streaming from that pod are cut off. GKE 1.35.0-gke.1171000 or later can raise a node's shutdown to 120 s. PodDisruptionBudgets do not apply to Spot reclaims. The Deployment recreates the pod wherever a GPU is free, and the new pod needs minutes to load the model. | Delete a GPU node under load. Measure the error burst and the time until goodput recovers, and keep `minReplicas` high enough that one loss does not empty a role. | GKE documentation, Spot VMs; KServe v0.21.0 `config-llm-template.yaml` |
| A new adapter underperforms | Two `LLMInferenceService` objects that set the same `router.route.group` share one route, split by `weight`, when they serve the same model names. On this stack the members are InferencePools, and Envoy AI Gateway v1.1.0 does not split weighted InferencePool backends, so the split does not happen. A `weight` of 0 is not a rollback either: KServe's code notes that Envoy Gateway can still send traffic to a weight-0 backend, so KServe leaves stopped members out of the route instead. Annotating the new member with `serving.kserve.io/stop` is the rollback. | Stop the second member under load and check whether any request fails during the switch. Test a weighted split only on a gateway that supports InferencePool weights. | KServe v0.21.0 v1alpha2 API types, `router_group_routing.go` and `test/e2e/llmisvc/test_llm_canary_lifecycle.py`; Agent Router v1.3.0 release notes |

## Exercise steps

Generate load first with one of the [benchmark configurations](../benchmarks/README.md), so that each failure happens under traffic.

### The Endpoint Picker is unreachable

Prerequisite: routing on (Part 6 cell B or D, or Part 7). Stops the picker's pods:

```bash
kubectl scale deployment support-assistant-kserve-router-scheduler -n support --replicas=0
```

Watch client errors and their status codes. While `spec.router.scheduler.replicas` is unset, KServe keeps the replica count it finds, so the scale to 0 persists; with the field set, the controller restores it. The picker filter on this gateway is fail-closed: the `picker-unavailable` exercise, run once on the CPU tier on 14 December 2026 (run `20261214T230157Z-e07cd2`, integration-validated on the simulator, verdict FAIL), saw the terminating picker serve requests for about 30 s (its `--drain-timeout`), then HTTP 500 for every request until the picker returned, after a median of about 9 s and up to 20 s. Restore:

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

**Check the effective policies too.** NetworkPolicies add up: if another policy, such as Part 9's, already allows 5600 to the prefill pods, this one cannot revoke it. List the policies that select the prefill pods first, and use a lab-only policy set rather than weakening a production one.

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

The Part 7 manifest sets no `fallback`, so the documented behaviour is that the HPA stops acting. Also try the other failure: keep Prometheus up and remove the vLLM series. KEDA's Prometheus scaler defaults to `ignoreNullValues: true`, so an empty result reads as 0 and the HPA scales toward `minReplicas` unless the trigger sets `ignoreNullValues: "false"`. Restore:

```bash
kubectl patch prometheus "$PROMETHEUS_NAME" -n monitoring --type merge -p '{"spec":{"replicas":1}}'
```

### A Spot GPU node is reclaimed

Prerequisite: at least two GPU nodes, so the service keeps a replica. This deletes a GPU VM. The node pool's managed instance group creates a replacement VM, which bills from the moment it starts. It approximates a Spot reclaim; it is not the same event, and GKE's graceful shutdown timing may differ:

```bash
kubectl get nodes -l cloud.google.com/gke-accelerator=nvidia-h100-80gb -o wide
gcloud compute instances delete NODE_NAME --zone ZONE
```

Measure the error burst and the time until goodput returns to its level before the deletion. On a real Spot reclaim, regular Pods get 15 s of the node's default 30 s shutdown while KServe's preset needs 60 s, so vLLM is killed before it drains. Treat both figures as allowances, not guarantees.

### A new adapter underperforms

Prerequisite: a LoRA adapter served through KServe, which this repository does not package; see [post-training/adapter-handoff-design.md](../post-training/adapter-handoff-design.md). Serve the new adapter as a second `LLMInferenceService` in the same `router.route.group`, then annotate it with `serving.kserve.io/stop: "true"` under load and count failed requests during the switch. Do not roll back with `weight: 0`: KServe's code notes that Envoy Gateway can still send traffic to a weight-0 backend. A weighted split across InferencePool members does not happen on Envoy AI Gateway v1.1.0; Agent Router v1.3.0's release notes say it needs Envoy Gateway v1.11 or later, which is not released (latest v1.10.1, where such a rule returns 500).
