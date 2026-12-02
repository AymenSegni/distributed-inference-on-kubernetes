# Cost and cleanup

Following the series on GKE costs money from the first `gcloud` command, and GPU nodes cost the most. This page lists every cost-bearing resource the series creates, what creates it, and the command that removes it, with what each command deletes. It does not quote prices: they depend on region and Spot availability and change over time. Use the [Google Cloud pricing calculator](https://cloud.google.com/products/calculator) for your region before you start.

Nothing in this repository creates cloud resources automatically. CI runs no cluster and spends nothing.

## What costs money

| Resource | Created by | Held during | Notes |
| --- | --- | --- | --- |
| GKE cluster (control plane) | `gcloud container clusters create` (Part 5) | The whole series | GKE charges a cluster management fee |
| Default node pool | The same command | The whole series | One node per zone of the location: one node for a zonal location, usually three for a region. Machine type is the GKE default unless you set one. |
| `h100-pool` Spot GPU nodes (`a3-highgpu-1g`) | `gcloud container node-pools create` (Part 5), then `gcloud container clusters resize` (Parts 5 and 6) or the cluster autoscaler (Part 7) | Parts 5 to 7 | 1 to 2 GPUs in Part 5, 2 in Part 6, 3 to 9 in Part 7 |
| Boot disks of every node | Node creation | While the node exists | |
| Cloud load balancer, forwarding rule and public address for the gateway | Envoy Gateway's `LoadBalancer` Service for `kserve-ingress-gateway`, on the one-shot install path | From the KServe install until the Gateway, the Service or the cluster is deleted | Envoy Gateway v1.8.1 defaults to `LoadBalancer`. On GKE 1.37 that is a regional external passthrough Network Load Balancer, open to any source address unless `loadBalancerSourceRanges` is set. Google [charges](https://cloud.google.com/load-balancing/pricing) for the forwarding rule and the processed traffic. The series reaches the gateway through `kubectl port-forward`, so the exercises do not need it. The listener is plain HTTP without authentication: see [exposure](#exposure). |
| Persistent disks for Prometheus, Grafana or Redis, if their charts request them | Helm charts and the OpenRL bundle | Until the PVC is deleted | The OpenRL bundle requests a 20Gi ReadWriteOnce volume for Redis |
| Filestore instance, 1 TiB | The OpenRL bundle's `open-rl-shared-pvc` on `standard-rwx` | Part 8, until the PVC is deleted | Filestore bills for provisioned capacity, used or not |
| Network egress | Model downloads from Hugging Face, image pulls | Each pod start | About 28 GB of weights per vLLM pod start |

## Exposure

The load balancer gives the gateway a public address. Once an `LLMInferenceService` with a route exists, its OpenAI-compatible endpoints answer on that address over HTTP, with no authentication configured by the series. Keep the cluster in a lab project, send it no private data, and remove the load balancer when you do not need it. To see what is exposed (read-only):

```bash
kubectl get svc -n envoy-gateway-system -l serving.kserve.io/gateway=kserve-ingress-gateway
gcloud compute forwarding-rules list
```

## Tear down by part

Each command below states what it deletes. Run them against the cluster you created for the series.

### After Part 5, 6 or 7: release the GPUs

Deletes the `support-assistant` service, which deletes its pods, router objects and KEDA `ScaledObject`s. The GPU nodes keep billing until you resize the pool down or delete it; with autoscaling enabled (Part 7), the autoscaler removes idle nodes only down to `--min-nodes`:

```bash
kubectl delete llminferenceservice support-assistant -n support
```

Deletes the GPU node pool and its VMs and boot disks:

```bash
gcloud container node-pools delete h100-pool --cluster CLUSTER_NAME --location CONTROL_PLANE_LOCATION
```

### Remove the gateway's load balancer without deleting the cluster

Deletes the Gateway. Envoy Gateway then deletes the Envoy Deployment and the `LoadBalancer` Service it created for it, and Google Cloud releases the load balancer. Every HTTPRoute attached to the Gateway, including the one KServe created for `support-assistant`, stops receiving traffic, and the `kubectl port-forward` from Part 5 has nothing left to forward to. To restore it, apply [manifests/05-baseline/gateway.yaml](../manifests/05-baseline/gateway.yaml), which is the same Gateway the installer creates:

```bash
kubectl delete gateway kserve-ingress-gateway -n kserve
```

### After Part 8: remove OpenRL

Deletes everything the bundle created: the `openrl-system` namespace with its Deployments, DaemonSet, ConfigMaps, Services and both volumes, the two OpenRL CRDs, and the cluster-wide ClusterRole and ClusterRoleBinding. Run it from the directory where you downloaded `openrl-lora.yaml`. See [post-training/README.md](../post-training/README.md#remove-openrl) for the reclaim-policy check that decides whether the Filestore instance goes with them:

```bash
kubectl delete -f openrl-lora.yaml
```

### At the end: delete the cluster

Deletes the cluster, every node pool, every workload, and the boot disks of the nodes:

```bash
gcloud container clusters delete CLUSTER_NAME --location CONTROL_PLANE_LOCATION
```

## Check for leftovers

Deleting a cluster does not always delete resources that Kubernetes created in Google Cloud on its behalf. These commands only list; they delete nothing:

```bash
gcloud compute disks list --filter="-users:*"
gcloud filestore instances list
gcloud compute forwarding-rules list
gcloud compute backend-services list
gcloud compute network-endpoint-groups list
gcloud compute target-pools list
gcloud compute addresses list
```

On GKE 1.37 the gateway's load balancer is backend service-based, with network endpoint groups; older versions use target pools. `--filter="-users:*"` lists disks attached to no VM, for example volumes whose PVC was deleted with a `Retain` reclaim policy. Delete what you created for the series and nothing else; check names and creation times before you delete anything.
