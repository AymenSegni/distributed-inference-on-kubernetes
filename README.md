# Distributed AI Inference on Kubernetes: companion repository

This repository holds the artifacts from the eight-part series [Distributed AI Inference on Kubernetes](https://aymensegni.com/posts/distributed-inference-01-mental-model): the design sheet, the manifests from the build half (Parts 5 to 7), the inference-perf benchmark configurations, the runbook and failure modes from Part 8, and the OpenRL quickstart.

The series builds one service, an internal support assistant, from a single `LLMInferenceService` on one H100 to a fleet with cache-aware routing, a CPU tier under the KV cache, separate prefill and decode roles, and KEDA scaling on vLLM metrics. Each article explains why a change is made. This repository gives you the files, where each one came from, and what has and has not been checked.

## What has been validated, and what has not

Nothing in this repository has run on a cluster. The series publishes a method, not measurements from its own GPUs, and so does this repository. Every artifact has one of four statuses, listed per file in [docs/validation-status.md](docs/validation-status.md):

| Status | Meaning |
| --- | --- |
| Documentation-derived | Extracted or adapted from an article or an upstream source |
| Static-validated | Parsed and checked by named tooling against the pinned versions and schemas |
| Runtime-validated | Executed in a documented environment, with evidence. No artifact has this status. |
| Experimental / untested | Proposed or incomplete; not claimed to work end to end |

Static validation means, for example, that every Kubernetes manifest passes kubeconform in strict mode against the CRD schemas of KServe v0.21.0, Gateway API v1.5.1, llm-d router v0.10.0 and kube-prometheus-stack 94.2.2, and that every benchmark configuration loads in inference-perf v0.7.1's own strict config loader. It does not mean a GPU served a request. A green CI run tells you the files are well formed for these versions, nothing more.

## Chapter-to-directory map

| Part | Article | Artifacts in this repository |
| --- | --- | --- |
| 1 | [The Mental Model](https://aymensegni.com/posts/distributed-inference-01-mental-model) | [design/design-sheet-template.yaml](design/design-sheet-template.yaml) |
| 2 | [Fitting the Model to the Hardware](https://aymensegni.com/posts/distributed-inference-02-scaling-dimensions) | Sizing inputs in [design/support-assistant.yaml](design/support-assistant.yaml) |
| 3 | [KV Cache as a Cluster Resource](https://aymensegni.com/posts/distributed-inference-03-kv-cache) | [benchmarks/queries/prefix-cache-hit-rate.promql](benchmarks/queries/prefix-cache-hit-rate.promql) |
| 4 | [Topology and Blueprints](https://aymensegni.com/posts/distributed-inference-04-topology-blueprints) | [design/support-assistant.yaml](design/support-assistant.yaml), the complete design sheet |
| 5 | [Building the Platform and a Baseline](https://aymensegni.com/posts/distributed-inference-05-platform-baseline) | [manifests/05-baseline/](manifests/05-baseline/), [benchmarks/configs/chat-baseline.yml](benchmarks/configs/chat-baseline.yml), [benchmarks/configs/documents-baseline.yml](benchmarks/configs/documents-baseline.yml) |
| 6 | [Cache-Aware Routing and KV Cache Tiers](https://aymensegni.com/posts/distributed-inference-06-routing-kv-cache) | [manifests/06-routing-cache/](manifests/06-routing-cache/), the 2x2 measurement in [benchmarks/](benchmarks/) |
| 7 | [Disaggregation and Autoscaling](https://aymensegni.com/posts/distributed-inference-07-disaggregation-autoscaling) | [manifests/07-disaggregation-autoscaling/](manifests/07-disaggregation-autoscaling/), [benchmarks/queries/prefill-decode-ratio.promql](benchmarks/queries/prefill-decode-ratio.promql), [design/support-assistant.build-status.yaml](design/support-assistant.build-status.yaml) |
| 8 | [Closing the Loop with OpenRL and Day 2](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2) | [operations/](operations/), [post-training/](post-training/) |

[docs/article-map.md](docs/article-map.md) maps each article section to its file, including the snippets this repository links to upstream instead of copying.

## Before you start

You need:

- a Google Cloud project with GKE, and H100 quota for `a3-highgpu-1g` Spot VMs in your zone. Google requires the 1-, 2- and 4-GPU A3 High machine types to run as Spot or Flex-start VMs.
- `gcloud`, `kubectl`, and Helm 3.
- Python 3.12 or later for inference-perf v0.7.1.
- For Part 8: Kubernetes 1.35 or later with the NVIDIA DRA driver, at least two GPUs, and a ReadWriteMany storage class.

To follow along without GPUs, Part 5 describes a kind cluster with KServe's CPU sample (`facebook/opt-125m` on the `vllm-openai-cpu` image) or `llm-d-inference-sim`. This repository does not package that path. The objects and routing behave the same; the performance numbers are meaningless.

[docs/compatibility-matrix.md](docs/compatibility-matrix.md) lists every pinned version, image digest and model revision, and marks the ones that can change underneath you.

## What it costs

This repository does not quote prices. They depend on region, Spot availability and how long you leave things running. What it does tell you is which resources cost money and how many GPUs each step holds:

| Step | GPUs held | Other cost-bearing resources |
| --- | --- | --- |
| Part 5 baseline | 1, then 2 for the 1.8x test | GKE cluster, default node pool, a cloud load balancer for the gateway, boot disks |
| Part 6 measurement | 2 | as above |
| Part 7 disaggregation | 3 at minimum, up to 9 at the configured maximums | as above |
| Part 8 OpenRL quickstart | 2 or more | a 1 TiB Filestore volume from the `standard-rwx` class |

Check current prices with the [Google Cloud pricing calculator](https://cloud.google.com/products/calculator) before you create anything. [docs/cost-and-cleanup.md](docs/cost-and-cleanup.md) lists every cost-bearing resource, the command that removes it, and what each command deletes.

## Deploy in order

Nothing in this repository creates cloud resources by itself. Every command that does is written out in the documentation, with what it creates, for you to read and run: in the READMEs listed below and in [operations/failure-modes.md](operations/failure-modes.md).

1. [manifests/README.md](manifests/README.md): install order and the rules for applying alternatives.
2. [manifests/05-baseline/](manifests/05-baseline/): cluster, GPU pool, gateway, KServe, the baseline service, monitoring.
3. [benchmarks/](benchmarks/): the baseline measurement and the 1.8x test.
4. [manifests/06-routing-cache/](manifests/06-routing-cache/): routing and the CPU tier, one cell of the 2x2 at a time.
5. [manifests/07-disaggregation-autoscaling/](manifests/07-disaggregation-autoscaling/): prefill and decode roles, KEDA, priorities.
6. [operations/](operations/) and [post-training/](post-training/): day 2 and OpenRL.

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

[docs/validation-status.md](docs/validation-status.md) lists the tools, their pinned versions, the exact commands, and the results of the last local run.

## Support boundaries

This repository supports the articles. It is not a product, a Helm chart or a production blueprint, and nobody is on call for it.

- Report a technical error, a version mismatch or an ambiguous claim with the [technical correction form](https://github.com/AymenSegni/distributed-inference-on-kubernetes/issues/new?template=technical-correction.yml).
- Report a problem reproducing an artifact with the [implementation issue form](https://github.com/AymenSegni/distributed-inference-on-kubernetes/issues/new?template=implementation-issue.yml).
- Report a security problem privately, as described in [SECURITY.md](SECURITY.md). Do not open a public issue for it.
- Corrections that change an article are logged in [docs/corrections.md](docs/corrections.md).

Upstream projects (KServe, llm-d, vLLM, inference-perf, OpenRL) answer questions about their own software. This repository is not affiliated with or endorsed by any of them.

## License

Apache License 2.0; see [LICENSE](LICENSE). Several files are derived from Apache-2.0 upstream projects; [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) lists them and their sources.
