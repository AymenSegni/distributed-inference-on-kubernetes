# Cost and cleanup

Following the series on GKE costs money from the first `gcloud` command, and GPU nodes cost the most. This page lists every cost-bearing resource the series creates, what creates it, and the command that removes it, with what each command deletes. It does not quote prices: they depend on region and Spot availability and change over time. Use the [Google Cloud pricing calculator](https://cloud.google.com/products/calculator) for your region before you start.

Nothing in this repository creates cloud resources automatically. CI runs no cluster and spends nothing. The offline test scripts and the CPU lab need no cloud account.

## What costs money

| Resource | Created by | Held during | Notes |
| --- | --- | --- | --- |
| GKE cluster (control plane) | `gcloud container clusters create` (Part 5) | The whole series | GKE charges a cluster management fee |
| Default node pool | The same command | The whole series | One node per zone of the location: one node for a zonal location, usually three for a region. Machine type is the GKE default unless you set one. |
| `h100-pool` Spot GPU nodes (`a3-highgpu-1g`) | `gcloud container node-pools create` (Part 5), then `gcloud container clusters resize` (Parts 5 and 6) or the cluster autoscaler (Part 7) | Parts 5 to 7 | 1 to 2 GPUs in Part 5, 2 in Part 6, 3 to 9 in Part 7 |
| Boot disks of every node | Node creation | While the node exists | |
| Cloud load balancer, forwarding rule and public address for the gateway | Envoy Gateway's `LoadBalancer` Service for `kserve-ingress-gateway`, on the one-shot install path | From the KServe install until the Gateway, the Service or the cluster is deleted | Envoy Gateway v1.8.1 defaults to `LoadBalancer`. On GKE 1.37 that is a regional external passthrough Network Load Balancer, open to any source address unless `loadBalancerSourceRanges` is set. Google [charges](https://cloud.google.com/load-balancing/pricing) for the forwarding rule and the processed traffic. The exercises do not need it: the series reaches the gateway through `kubectl port-forward`. The listener is plain HTTP without authentication; see [exposure](#exposure). |
| Persistent disks for Prometheus, Grafana or Redis, if their charts request them | Helm charts and the OpenRL bundle | Until the PVC is deleted | The OpenRL bundle requests a 20Gi ReadWriteOnce volume for Redis |
| Filestore instance, 1 TiB | The OpenRL bundle's `open-rl-shared-pvc` on `standard-rwx` | Part 8, until the PVC is deleted | Filestore bills for provisioned capacity, used or not |
| Network egress | Model downloads from Hugging Face, image pulls | Each pod start | About 28 GB of weights per vLLM pod start |

### Added by the Operate parts (9 to 15)

| Resource | Created by | Held during | Notes |
| --- | --- | --- | --- |
| GPU nodes for the hardened service | [manifests/09-security/90-support-assistant-hardened.yaml](../manifests/09-security/90-support-assistant-hardened.yaml) | While the service exists | 3 GPUs at the minimum replicas, up to 9; the namespace quota allows 11 |
| Regional model mirror bucket | You, following Part 9 (`MODEL_BUCKET`) | Until deleted | Billed for stored bytes, and for soft-deleted and noncurrent objects too: deleting an object keeps it restorable for the bucket's soft-delete retention, 7 days by default |
| Secret manager secrets and a KMS key | You, for External Secrets and Secret encryption (Part 9) | Until deleted | Billed per secret version, key version and operation |
| Redis for the gateway's rate limits, tenant salt service, Argo CD | [manifests/12-gitops/](../manifests/12-gitops/) layers and [manifests/09-security/](../manifests/09-security/) | While the cluster runs | CPU pods on the default pool; a Redis volume if its chart requests one |
| Regional log bucket `support-logs` | You, following Part 14 | Its retention | Cloud Logging bills storage beyond the free allotment and retention beyond the default |
| Dedicated `contract-review` pool | [manifests/14-governance/contract-review-pool.yaml](../manifests/14-governance/contract-review-pool.yaml) | While it exists | 1 GPU more |
| Evaluation references | [manifests/15-quality/20-references.yaml](../manifests/15-quality/20-references.yaml) | While `quality-eval` exists | 4 GPUs, capped by the namespace quota; the evaluation gateway's Service is ClusterIP, so it adds no load balancer |
| Evaluation output and report buckets | You, for Part 15's results and Part 13's replay records | Until deleted | Same soft-delete note as the mirror bucket |
| GPU qualification lab | An owner-approved run of [operations/gpu-qualification/](../operations/gpu-qualification/README.md) | The approved window only | See [GPU qualification](#gpu-qualification) |

The cost calculator, the governance checks, the quality gate and the release gate run locally and create nothing.

### The CPU lab costs nothing in the cloud

[operations/cpu-lab/](../operations/cpu-lab/) runs a kind cluster on your machine: no cloud account, no GPU, no paid resource. It downloads the KServe installer and container images, and it uses about 10 CPUs and 24 GB of memory while it runs. Its cleanup deletes the cluster and checks that it is gone:

```bash
operations/cpu-lab/cleanup.sh
```

It stops the port-forward, deletes the `di-operate-cpu` kind cluster, fails if the cluster still exists, and removes the lab's kubeconfig, environment file and allowlist from `operations/cpu-lab/.state/`. Delete any `results/` directory you no longer need yourself; it holds evidence, not state.

### GPU qualification

The procedures in [operations/gpu-qualification/](../operations/gpu-qualification/README.md) have not been run. Running one creates paid GPU resources, so each run needs the owner's written approval of the composition, the exercises, the lab project, a budget ceiling and an end time. The cost controls the procedures require:

- a disposable lab project that serves no users and holds no real prompts;
- a budget alert on that project at the approved ceiling;
- a node pool with a hard maximum node count, and Spot where the exercise allows it;
- a written end time after which the teardown runs, whatever state the exercise is in.

The teardown, for every procedure: undo the injection and verify it, delete the lab cluster and every resource the run created by the labels the run applied, check for leftovers with the commands at the end of this page, and record the teardown time and the final cost reading in the evidence. This page quotes no prices for it either.

## Exposure

Keep the cluster in a lab project, send it no private data, and remove the load balancer when you do not need it. The load balancer gives the gateway a public address. Once an `LLMInferenceService` with a route exists, its OpenAI-compatible endpoints answer on that address over HTTP. The series configures no authentication. To see what is exposed (read-only):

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

### After Parts 9 to 15: release the extra GPUs

Deletes the dedicated `contract-review` pool and its GPU:

```bash
kubectl delete llminferenceservice support-assistant-contract-review -n support
```

Deletes the evaluation namespace with its three reference services, gateway, route, policies and Job, and releases their four GPUs. Copy the evaluator's results first:

```bash
kubectl delete namespace quality-eval
```

Buckets, log buckets, secrets and KMS keys outlive the cluster. Delete them in the Google Cloud console or with `gcloud` once you no longer need them, and remember that a deleted bucket object stays restorable, and billed, for the soft-delete retention.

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

On GKE 1.37 the gateway's load balancer uses a backend service and network endpoint groups. Older versions use target pools.

For the Operate parts, also list what you may have created by hand (these only list):

```bash
gcloud storage buckets list
gcloud logging buckets list --project=PROJECT_ID
gcloud secrets list
gcloud kms keyrings list --location=REGION
```

`--filter="-users:*"` lists disks attached to no VM, for example volumes whose PVC was deleted with a `Retain` reclaim policy. Delete what you created for the series and nothing else; check names and creation times before you delete anything.
