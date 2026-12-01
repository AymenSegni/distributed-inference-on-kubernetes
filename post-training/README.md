# Post-training with OpenRL

From Part 8, [Closing the Loop with OpenRL and Day 2](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2). This directory holds two different kinds of material, and they have different statuses:

| Material | Status |
| --- | --- |
| The OpenRL quickstart below: install the v0.0.9 LoRA bundle and run the `tiny_rl.py` example | Documentation-derived from OpenRL's getting-started guide. Not run for this repository. |
| [adapter-handoff-design.md](adapter-handoff-design.md): how an adapter trained on OpenRL could reach the support assistant on KServe | Experimental / untested. A design, not a procedure. OpenRL documents no export or serving hand-off. |

## OpenRL is a research preview

OpenRL's latest release is v0.0.9 (7 November 2026). Its CNCF application calls it "a research preview", its CRDs are `v1alpha1`, and its API server has no authentication. Reach the API server only through `kubectl port-forward`, never through a public Service or Ingress. Its roadmap says it has been tested with dense Qwen and Gemma models "up to the 10B range"; start with a small model.

## Prerequisites

From OpenRL's [getting-started guide](https://github.com/openrl-dev/openrl/blob/v0.0.9/docs/getting-started.md):

- Kubernetes 1.35 or later with the NVIDIA DRA driver (OpenRL claims GPUs through Dynamic Resource Allocation, not the device plugin),
- at least two GPUs,
- a ReadWriteMany storage class. The bundle requests a 1 TiB volume from GKE's `standard-rwx` class, which GKE backs with Filestore.

The GKE cluster from Part 5 does not meet these as created; the getting-started guide covers creating one that does.

## Install

Labels a GPU node for OpenRL, then installs the v0.0.9 LoRA bundle. The bundle creates the `openrl-system` namespace; two CRDs (`workloads.openrl.io`, `claimledgers.openrl.io`); the API server, scheduler and Redis Deployments with their Services and ConfigMaps; a DCGM exporter DaemonSet; namespaced RBAC plus a ClusterRole and ClusterRoleBinding; a GKE `PodMonitoring` for the DCGM exporter, which needs Google Cloud Managed Service for Prometheus and its CRD; a 20Gi ReadWriteOnce volume for Redis; and the 1 TiB ReadWriteMany volume, which provisions a Filestore instance that bills until you delete it.

The article applies the bundle straight from its release URL, server-side because the `Workload` CRD is too large for client-side apply. The commands below add a checksum check against the release's `checksums.sha256` before applying the same file:

```bash
GPU_NODE=REPLACE_WITH_A_GPU_NODE_NAME
kubectl label nodes "$GPU_NODE" openrl.io/enabled=true

curl -sSLO https://github.com/openrl-dev/openrl/releases/download/v0.0.9/openrl-lora.yaml
echo "9c20f4660d900260cc274aad3c66b2ee03865d6b4dc58979f0e8e8a0067374c9  openrl-lora.yaml" | shasum -a 256 -c
kubectl apply --server-side -f openrl-lora.yaml

kubectl -n openrl-system wait --for=jsonpath='{.status.phase}'=Bound pvc/open-rl-shared-pvc --timeout=5m
kubectl -n openrl-system rollout status deploy/redis-store
kubectl -n openrl-system rollout status deploy/open-rl-scheduler
kubectl -n openrl-system rollout status deploy/open-rl-api-server
```

## Run the tiny RL example

In a separate terminal, forward the API server to your machine. It keeps running until you stop it:

```bash
kubectl -n openrl-system port-forward svc/open-rl-api-server-service 9003:8000
```

Then check the API, clone the OpenRL repository and run the example. The client runs on your machine; the cluster starts a trainer pod and a sampler pod, each holding a GPU, and downloads the model. The first run can take up to ten minutes:

```bash
curl http://127.0.0.1:9003/api/v1/healthz

git clone --branch v0.0.9 https://github.com/openrl-dev/openrl.git
# shellcheck disable=SC2164 # typed interactively; "|| exit" would close your shell
cd openrl
uv --project examples sync
uv --project examples run openrl-doctor

uv --project examples run python examples/tiny/tiny_rl.py base_model=google/gemma-4-e2b steps=10 learning_rate=1e-4
```

The article clones the default branch, at commit `eae6e40` when it was written. This repository pins the clone to the `v0.0.9` tag so the client matches the installed bundle. Between the two, `docs/getting-started.md`, `examples/tiny/` and `examples/pyproject.toml` are unchanged.

Watch the `Workload` objects, DRA claims and worker pods appear (read-only):

```bash
kubectl -n openrl-system get workloads,resourceclaims,pods
```

The getting-started guide shows the expected output. OpenRL releases the workers about two minutes after the client exits.

## Remove OpenRL

Deletes everything the bundle created, including both volumes and the cluster-wide RBAC. Whether the Filestore instance behind the 1 TiB volume is deleted with it depends on the reclaim policy of the `standard-rwx` StorageClass, so check it, and check afterwards. Run these from the directory where you downloaded `openrl-lora.yaml`, not from inside the `openrl` clone:

```bash
kubectl get storageclass standard-rwx -o jsonpath='{.reclaimPolicy}{"\n"}'
kubectl delete -f openrl-lora.yaml
gcloud filestore instances list
```

## Results reported by the OpenRL project

These numbers are OpenRL's own, from [Post-training legal agents](https://openrl.dev/blog/post-training-legal-agents/) (9 November 2026), as cited in Part 8. They are held-out pass rates on the Harvey Legal Agent Benchmark with LoRA post-training. Nobody measured them for this series or this repository.

| Model and method | Base | After |
| --- | --- | --- |
| Qwen3.5-9B, RL, 35 steps on 8x H100 | 0.54 | 0.78 |
| Gemma-4-31B, RL only | 0.53 | 0.55 |
| Gemma-4-31B, SFT on traces from a larger model | 0.53 | 0.75 |
| Gemma-4-31B, SFT, then 20 RL steps | 0.53 | 0.80 |

Google's announcement summarizes the same benchmark differently and names neither the model size nor the metric. When you quote a number, use the project's table and say which model it belongs to.

## Upstream sources

- OpenRL [v0.0.9 release](https://github.com/openrl-dev/openrl/releases/tag/v0.0.9), [getting started](https://github.com/openrl-dev/openrl/blob/v0.0.9/docs/getting-started.md), [architecture](https://github.com/openrl-dev/openrl/blob/v0.0.9/docs/architecture.md), [tiny_rl.py](https://github.com/openrl-dev/openrl/blob/v0.0.9/examples/tiny/tiny_rl.py) and [roadmap](https://github.com/openrl-dev/openrl/blob/v0.0.9/ROADMAP.md). OpenRL is licensed under Apache-2.0.
