# Distributed AI Inference on Kubernetes: companion repository

This repository holds the artifacts from the fifteen-part series [Distributed AI Inference on Kubernetes](https://aymensegni.com/series/distributed-inference/). Design (Parts 1 to 4) gives the design sheet. Build (Parts 5 to 8) gives the manifests, the inference-perf benchmark configurations, the runbook and the OpenRL quickstart. Operate (Parts 9 to 15) gives the security policies and verifiers, the failure contract and its runner, the GitOps layout and release gate, the cost calculator, the data-governance checks and the quality gate.

The series builds one service, an internal support assistant, from a single `LLMInferenceService` on one H100 to a fleet with cache-aware routing, a CPU tier under the KV cache, separate prefill and decode roles, and KEDA scaling on vLLM metrics, and then operates it. Each article explains why a change is made. This repository gives you the files, where each one came from, and what has and has not been checked.

## What has been validated, and what has not

No GPU has served a request for this repository, and no artifact is GPU-validated. The series publishes a method, not measurements from its own GPUs, and so does this repository. Every claim carries one of these scopes, listed per file in [docs/validation-status.md](docs/validation-status.md). A file can hold several, one per claim.

| Scope | Meaning |
| --- | --- |
| source-derived | Inferred from a named upstream source at a pinned tag or commit |
| design | Proposed or incomplete; not claimed to work end to end |
| static-validated | Parsed, schema-checked or unit-tested by named tooling; no cluster involved |
| integration-validated | Run against a real API server, controller or CPU environment, with the subtype named: `api-server`, `controller`, `cpu-simulator` or `cpu-gateway` |
| gpu-validated | Tested on real accelerators, serving and connector paths. Nothing has this scope. |
| production-observed | Observed under real operating conditions, with publishable evidence. Nothing has this scope. |

A passed unit test is not a passed cluster test, a CPU simulator result says nothing about NIXL or a real KV cache, and a benchmark says nothing about model quality or tenant isolation. A green CI run tells you the files are well formed for the pinned versions and that the offline tests pass, nothing more.

### Compositions

Every manifest, test and result names the composition it applies to, from [compositions/registry.yaml](compositions/registry.yaml):

| ID | Meaning | Status |
| --- | --- | --- |
| B0 | The Build baseline of Parts 5 to 8, as published with their corrections | Historical |
| B1 | The hardened operating target of Parts 9 to 15, with a patched vLLM by digest and a pinned model revision | Proposed, not qualified |
| B2 | B1 plus evidence that every required gate passed | Does not exist; nothing may claim it |
| B3 | The KServe v0.22.0-rc1 upgrade line | Candidate, recorded for separate qualification |

## Chapter-to-directory map

### Design (Parts 1 to 4)

| Part | Article | Artifacts in this repository |
| --- | --- | --- |
| 1 | [The Mental Model](https://aymensegni.com/posts/distributed-inference-01-mental-model) | [design/design-sheet-template.yaml](design/design-sheet-template.yaml) |
| 2 | [Fitting the Model to the Hardware](https://aymensegni.com/posts/distributed-inference-02-scaling-dimensions) | Sizing inputs in [design/support-assistant.yaml](design/support-assistant.yaml) |
| 3 | [KV Cache as a Cluster Resource](https://aymensegni.com/posts/distributed-inference-03-kv-cache) | [benchmarks/queries/prefix-cache-hit-rate.promql](benchmarks/queries/prefix-cache-hit-rate.promql) |
| 4 | [Topology and Blueprints](https://aymensegni.com/posts/distributed-inference-04-topology-blueprints) | [design/support-assistant.yaml](design/support-assistant.yaml), the complete design sheet |

### Build (Parts 5 to 8), composition B0

| Part | Article | Artifacts in this repository |
| --- | --- | --- |
| 5 | [Building the Platform and a Baseline](https://aymensegni.com/posts/distributed-inference-05-platform-baseline) | [manifests/05-baseline/](manifests/05-baseline/), [benchmarks/configs/chat-baseline.yml](benchmarks/configs/chat-baseline.yml), [benchmarks/configs/documents-baseline.yml](benchmarks/configs/documents-baseline.yml) |
| 6 | [Cache-Aware Routing and KV Cache Tiers](https://aymensegni.com/posts/distributed-inference-06-routing-kv-cache) | [manifests/06-routing-cache/](manifests/06-routing-cache/), the 2x2 measurement in [benchmarks/](benchmarks/) |
| 7 | [Disaggregation and Autoscaling](https://aymensegni.com/posts/distributed-inference-07-disaggregation-autoscaling) | [manifests/07-disaggregation-autoscaling/](manifests/07-disaggregation-autoscaling/), [benchmarks/queries/prefill-decode-ratio.promql](benchmarks/queries/prefill-decode-ratio.promql), [design/support-assistant.build-status.yaml](design/support-assistant.build-status.yaml) |
| 8 | [Closing the Loop with OpenRL and Day 2](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2) | [operations/runbook.md](operations/runbook.md), [operations/failure-modes.md](operations/failure-modes.md), [post-training/](post-training/) |

### Operate (Parts 9 to 15), composition B1

| Part | Article | Artifacts in this repository |
| --- | --- | --- |
| 9 | [Security and Multi-Tenancy](https://aymensegni.com/posts/distributed-inference-09-security-multi-tenancy) | [manifests/09-security/](manifests/09-security/), [security/](security/) (tenant salt service, artifact verifier, request recorder), [tests/security/](tests/security/) |
| 10 | [Failure-Mode Analysis](https://aymensegni.com/posts/distributed-inference-10-failure-mode-analysis) | [operations/failure-contract.yaml](operations/failure-contract.yaml), [operations/incident-response.md](operations/incident-response.md) |
| 11 | [Failure Injection as Executable Tests](https://aymensegni.com/posts/distributed-inference-11-failure-injection-tests) | [operations/failure-runner/](operations/failure-runner/), [operations/exercises/](operations/exercises/), [operations/cpu-lab/](operations/cpu-lab/), [operations/gpu-qualification/](operations/gpu-qualification/README.md) |
| 12 | [GitOps and Release Engineering](https://aymensegni.com/posts/distributed-inference-12-gitops-release-engineering) | [manifests/12-gitops/](manifests/12-gitops/), [operations/release-gate/](operations/release-gate/), [operations/release-policy.yaml](operations/release-policy.yaml), [operations/change-classes.yaml](operations/change-classes.yaml), [operations/rollback-and-break-glass.md](operations/rollback-and-break-glass.md) |
| 13 | [FinOps and the Cost of a Successful Inference](https://aymensegni.com/posts/distributed-inference-13-finops) | [benchmarks/finops/](benchmarks/finops/), [benchmarks/queries/finops-rules.yaml](benchmarks/queries/finops-rules.yaml) and its [promtool tests](benchmarks/queries/tests/) |
| 14 | [Inference Data Governance](https://aymensegni.com/posts/distributed-inference-14-data-governance) | [governance/](governance/) (data inventory, placement check, telemetry marker harness), [manifests/14-governance/](manifests/14-governance/) |
| 15 | [Model Quality and Behavioral Assurance](https://aymensegni.com/posts/distributed-inference-15-model-quality) | [quality/](quality/) (statistics, promotion gate, dataset and provenance checks), [manifests/15-quality/](manifests/15-quality/) |

Shared by the Operate parts: [compositions/](compositions/) (registry and lock files), [schemas/](schemas/) (the common evidence record and every input and output format), and [docs/operate-closure/](docs/operate-closure/) (baseline, the F01 to F56 traceability register, run evidence).

[docs/article-map.md](docs/article-map.md) maps each article section to its file, including the snippets this repository links to upstream instead of copying.

## Before you start

You need:

- a Google Cloud project with GKE, and H100 quota for `a3-highgpu-1g` Spot VMs in your zone. Google requires the 1-, 2- and 4-GPU A3 High machine types to run as Spot or Flex-start VMs.
- `gcloud`, `kubectl`, and Helm 3.
- Python 3.12 or later for inference-perf v0.7.1.
- For Part 8: Kubernetes 1.35 or later with the NVIDIA DRA driver, at least two GPUs, and a ReadWriteMany storage class.

To follow along without GPUs, use the CPU lab below. It runs the control plane and routing on kind with `llm-d-inference-sim` in place of vLLM. The objects and routing behave the same; the performance numbers are meaningless, and nothing about NIXL, the KV cache or GPU drain can be learned from it.

[docs/compatibility-matrix.md](docs/compatibility-matrix.md) lists every pinned version, image digest and model revision, and marks the ones that can change underneath you.

## What it costs

This repository does not quote prices. They depend on region, Spot availability and how long you leave things running. What it does tell you is which resources cost money and how many GPUs each step holds:

| Step | GPUs held | Other cost-bearing resources |
| --- | --- | --- |
| Part 5 baseline | 1, then 2 for the 1.8x test | GKE cluster, default node pool, a cloud load balancer for the gateway, boot disks |
| Part 6 measurement | 2 | as above |
| Part 7 disaggregation | 3 at minimum, up to 9 at the configured maximums | as above |
| Part 8 OpenRL quickstart | 2 or more | a 1 TiB Filestore volume from the `standard-rwx` class |
| CPU lab (Parts 10 to 12) | 0 | none: a local kind cluster, no cloud resource |
| Part 9 hardened service | 3 at minimum, up to 9; the namespace quota allows 11 | the gateway's Service is ClusterIP, so no load balancer |
| Part 14 contract-review pool | 1 more, while it exists | none |
| Part 15 evaluation | 4 while the reference services exist (`quality-eval` quota) | none |
| GPU qualification runs | set per run in the owner's approval | a disposable lab project with a budget alert and a written end time |

Check current prices with the [Google Cloud pricing calculator](https://cloud.google.com/products/calculator) before you create anything. [docs/cost-and-cleanup.md](docs/cost-and-cleanup.md) lists every cost-bearing resource, the command that removes it, and what each command deletes.

## Run the CPU lab

[operations/cpu-lab/](operations/cpu-lab/) builds a disposable kind cluster with KServe v0.21.0's LLM path and the support assistant on the llm-d inference simulator, then runs the failure exercises against it. It needs no cloud account and no GPU, uses its own kubeconfig under `operations/cpu-lab/.state/`, and never changes your current kubectl context.

What it needs:

- kind v0.30.0 (the script refuses other versions), kubectl, Docker or another container runtime, curl, uuidgen, yq and uv;
- three kind nodes; the lab ran on a runtime with 10 CPUs and 24 GB of memory;
- inotify limits raised inside the runtime's VM to `fs.inotify.max_user_instances=512` and `fs.inotify.max_user_watches=524288`; with the defaults, the cluster's pods failed to start;
- network access to download the KServe installer and images; the installer and the Inference Extension bundle are checked against pinned SHA-256 values.

Status: the full sequence below ran end to end on kind v0.30.0 on a local machine on 14 December 2026, and again the same day on a cluster rebuilt from the scripts alone. Treat the lab as integration tooling for the `cpu-simulator` and `cpu-gateway` subtypes only.

```bash
operations/cpu-lab/bootstrap.sh          # creates kind-di-operate-cpu; refuses to reuse a cluster
operations/cpu-lab/port-forward.sh start # gateway on 127.0.0.1:18080
operations/cpu-lab/verify-ready.sh       # API, webhook, Ready service, a streamed request, NetworkPolicy enforcement
uv run --project operations/failure-runner --locked failure-runner run --composition B1 --tier cpu \
  --environment di-operate-cpu --env-file operations/cpu-lab/.state/lab.env \
  --allowlist operations/cpu-lab/.state/sandbox-allowlist.yaml --exercise picker-unavailable
operations/cpu-lab/cleanup.sh            # deletes the cluster and verifies it is gone
```

The runner writes every attempt, passed or not, under `results/<run-id>/`. The first exercise result, `picker-unavailable` on B1's CPU tier, failed its contract; [docs/corrections.md](docs/corrections.md) has the numbers and [docs/operate-closure/evidence/](docs/operate-closure/evidence/) the record. [operations/failure-runner/README.md](operations/failure-runner/README.md) explains the verdicts, the sandbox checks and the other exercises.

## Deploy in order

Nothing in this repository creates cloud resources by itself. Every command that does is written out in the documentation, with what it creates, for you to read and run: in the READMEs listed below and in [operations/failure-modes.md](operations/failure-modes.md).

1. [manifests/README.md](manifests/README.md): install order and the rules for applying alternatives.
2. [manifests/05-baseline/](manifests/05-baseline/): cluster, GPU pool, gateway, KServe, the baseline service, monitoring.
3. [benchmarks/](benchmarks/): the baseline measurement and the 1.8x test.
4. [manifests/06-routing-cache/](manifests/06-routing-cache/): routing and the CPU tier, one cell of the 2x2 at a time.
5. [manifests/07-disaggregation-autoscaling/](manifests/07-disaggregation-autoscaling/): prefill and decode roles, KEDA, priorities.
6. [operations/](operations/) and [post-training/](post-training/): day 2 and OpenRL.
7. Parts 9 to 15: [manifests/09-security/](manifests/09-security/), [manifests/12-gitops/](manifests/12-gitops/), [manifests/14-governance/](manifests/14-governance/) and [manifests/15-quality/](manifests/15-quality/), each with its own apply order and status. They describe B1, which is proposed: none of them has been applied to a GPU cluster.

## Clean up

Delete the cluster when you finish, then check for anything that outlives it:

```bash
gcloud container clusters delete CLUSTER_NAME --location CONTROL_PLANE_LOCATION
gcloud compute disks list --filter="-users:*"
gcloud filestore instances list
gcloud compute forwarding-rules list
```

The first command deletes the cluster, its node pools and the workloads on them. The other three list unattached disks, Filestore instances and load balancer forwarding rules that may remain. [docs/cost-and-cleanup.md](docs/cost-and-cleanup.md) covers each one and the per-part teardown.

## Run the static validation yourself

The checks CI runs need no cloud account and no GPU:

```bash
scripts/validate.sh
```

Each Operate package also has an offline test script: `scripts/test-security.sh`, `scripts/test-failure-runner.sh`, `scripts/test-release.sh`, `scripts/test-finops.sh`, `scripts/test-governance.sh` and `scripts/test-quality.sh`.

[docs/validation-status.md](docs/validation-status.md) lists the tools, their pinned versions, the exact commands, and the results of the last local run.

## Support boundaries

This repository supports the articles. It is not a product, a Helm chart or a production blueprint, and nobody is on call for it.

- No GPU result exists. Every GPU procedure in [operations/gpu-qualification/](operations/gpu-qualification/README.md) is written down and unexecuted; running one needs the owner's approval of the lab, the budget and the end time.
- B1 is proposed, not qualified. B2 does not exist, and no tool, record or article may claim it.
- Cost and quality examples are synthetic test inputs. None is a price, a measured cost or a measured score.

- Report a technical error, a version mismatch or an ambiguous claim with the [technical correction form](https://github.com/AymenSegni/distributed-inference-on-kubernetes/issues/new?template=technical-correction.yml).
- Report a problem reproducing an artifact with the [implementation issue form](https://github.com/AymenSegni/distributed-inference-on-kubernetes/issues/new?template=implementation-issue.yml).
- Report a security problem privately, as described in [SECURITY.md](SECURITY.md). Do not open a public issue for it.
- Corrections that change an article are logged in [docs/corrections.md](docs/corrections.md).

Upstream projects (KServe, llm-d, vLLM, inference-perf, OpenRL) answer questions about their own software. This repository is not affiliated with or endorsed by any of them.

## License

Apache License 2.0; see [LICENSE](LICENSE). Several files are derived from Apache-2.0 upstream projects; [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) lists them and their sources.
