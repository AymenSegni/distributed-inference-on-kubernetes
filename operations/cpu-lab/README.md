# CPU lab

> **Provenance.** Form: composed for DI-OPERATE-01 (work package M5). Status: integration environment; it has run end to end on kind (see [What has run](#what-has-run)). It proves control-plane, routing and client behavior with the llm-d inference simulator in place of vLLM. It proves nothing about KV transfer, caches, GPU latency or model quality.

A disposable kind cluster running KServe v0.21.0's LLM path and the support assistant's prefill/decode shape on the simulator, for the CPU tier of the failure exercises in [operations/failure-contract.yaml](../failure-contract.yaml).

## Entry points

```bash
operations/cpu-lab/bootstrap.sh      # create the cluster, install KServe v0.21.0, deploy the service
operations/cpu-lab/port-forward.sh start
operations/cpu-lab/verify-ready.sh   # API, webhook, Ready, a real streaming request, CNI enforcement
# run exercises with the failure runner (operations/failure-runner/README.md), for example:
KUBECONFIG=operations/cpu-lab/.state/kubeconfig \
  uv run --project operations/failure-runner --locked failure-runner run \
  --composition B1 --tier cpu --environment di-operate-cpu \
  --env-file operations/cpu-lab/.state/lab.env \
  --allowlist operations/cpu-lab/.state/sandbox-allowlist.yaml --exercise picker-unavailable
operations/cpu-lab/cleanup.sh        # delete the cluster and verify it is gone
```

`DI_OPERATE_LAB_STATE_DIR` moves the state directory (default `operations/cpu-lab/.state/`, git-ignored). The lab uses a private kubeconfig there, so your current kubectl context never changes. `bootstrap.sh` refuses to reuse an existing cluster.

## What it installs

| Piece | Version | Source |
| --- | --- | --- |
| kind | v0.30.0 (checked) | your PATH |
| Nodes | `kindest/node:v1.34.0@sha256:7416a61b…` × 3 (one control plane, two workers) | [kind-config.yaml](kind-config.yaml) |
| CNI | kindnet, kind's default; `verify-ready.sh` proves it enforces NetworkPolicy | kind |
| KServe LLM path and its dependencies | KServe's v0.21.0 one-shot installer, sha256 `a81ad8b2…acaec47`, with `PLATFORM=kubernetes` (no host-level load balancer helper) | KServe release v0.21.0 |
| Missing InferencePool CRD | `inferencepools.inference.networking.x-k8s.io` from the v0.21.0 tag's `config/llmisvc/gateway-inference-extension.yaml`, sha256 `32f0e091…acf595` | KServe tag v0.21.0 |
| The service | [manifests/support-assistant-sim.yaml](manifests/support-assistant-sim.yaml): `llm-d-inference-sim` v1.1.0 by digest, 2 decode and 2 prefill replicas, the scheduler | derived from KServe's `workload-llmd-simulator-pd` fixture |

## Two upstream defects it works around

The v0.21.0 one-shot installer asset was built on 24 September 2026 from a snapshot that does not match the v0.21.0 tag:

- It ships a `kserve-config-sglang-template` preset that uses `.Spec.TrustRemoteCode`, a field the v0.21.0 controller does not have. Admission rejects that one preset and the script exits non-zero. `bootstrap.sh` tolerates exactly that error and checks that every preset the service needs exists.
- It installs only GIE's `v1-manifests.yaml`. The v0.21.0 decode preset starts the routing sidecar with `--enable-ssrf-protection=true --pool-group=inference.networking.x-k8s.io`, so without that group's InferencePool CRD the sidecar never becomes ready and a prefill/decode service never reaches Ready. `bootstrap.sh` applies that one CRD from the tag and restarts the controller.

It also installs LeaderWorkerSet v0.10.0, while the tag's `kserve-deps.env` says v0.8.0.

## Requirements and cost

A container runtime with about 10 CPUs and 24 GB for the VM, kind, kubectl, curl, uuidgen and yq. Three kind nodes need more inotify instances than some desktop VMs allow: on Rancher Desktop the lab needed `fs.inotify.max_user_instances=512` and `fs.inotify.max_user_watches=524288`, kind's documented fix. No cloud account, no GPU, no paid resource. Image pulls come from public registries.

## What has run

| Date | What | Result |
| --- | --- | --- |
| 14 December 2026 | Bootstrap and `verify-ready.sh` on Rancher Desktop (moby, 10 CPUs, 24 GB), kind v0.30.0 | All five readiness checks passed, including kindnet enforcing a deny policy |
| 14 December 2026 | `picker-unavailable` on composition B1's CPU tier | Verdict FAIL with verified cleanup and recovery; evidence in [docs/operate-closure/evidence/20261214T230157Z-e07cd2](../../docs/operate-closure/evidence/20261214T230157Z-e07cd2/) |
| 14 December 2026 | `cleanup.sh`, then `bootstrap.sh`, `port-forward.sh` and `verify-ready.sh` with no manual step | Cleanup verified; bootstrap took 5 minutes with images already cached; all five readiness checks passed |
| 14 December 2026 | `picker-unavailable` again, on that rebuilt cluster | Verdict FAIL (A2, A4) with verified cleanup; recovery 98.1 s; evidence in [docs/operate-closure/evidence/20261214T231926Z-17fd28](../../docs/operate-closure/evidence/20261214T231926Z-17fd28/) |

The first run's cluster was finished by hand after the installer stopped; `bootstrap.sh` now encodes those steps, and the rebuild above used the scripts alone. Each exercise run took just over 5 minutes.

## Cleanup

`cleanup.sh` stops the port-forward, deletes the cluster and fails if a cluster named `di-operate-cpu` still exists. Nothing outside the cluster and `.state/` is created. The inotify settings above are runtime-only and reset when the VM restarts.
