# Third-party notices

Several files in this repository are derived from, or quote, files from the projects below. Each derived file names its upstream source in its header comment, and [docs/provenance.md](docs/provenance.md) lists every change. Where an upstream file is only quoted in an article, this repository links to it at its release tag instead of copying it.

| Project | Licence | Used in | Upstream |
| --- | --- | --- | --- |
| KServe | Apache License 2.0 | Manifests in `manifests/05-baseline/`, `manifests/06-routing-cache/`, `manifests/07-disaggregation-autoscaling/` are built on KServe v0.21.0 samples; `gateway.yaml` is derived from a KServe setup script | [kserve/kserve v0.21.0](https://github.com/kserve/kserve/tree/v0.21.0) |
| llm-d | Apache License 2.0 | The HPA behaviour block in `support-assistant-pd.yaml` (llm-d v1.0.0 KEDA recipe) | [llm-d/llm-d v1.0.0](https://github.com/llm-d/llm-d/tree/v1.0.0) |
| llm-d router | Apache License 2.0 | `experimental/selective-pd-epp-config.router-v1.0.0.yaml` (from `deploy/config/pd-epp-config.yaml` v1.0.0); CRD schemas fetched at v0.10.0 for validation | [llm-d/llm-d-router](https://github.com/llm-d/llm-d-router) |
| inference-perf (Kubernetes SIGs) | Apache License 2.0 | Configuration keys in `benchmarks/configs/`; the package is installed, not copied, for validation | [kubernetes-sigs/inference-perf v0.7.1](https://github.com/kubernetes-sigs/inference-perf/tree/v0.7.1) |
| OpenRL | Apache License 2.0 | Commands in `post-training/README.md`; nothing copied | [openrl-dev/openrl v0.0.9](https://github.com/openrl-dev/openrl/tree/v0.0.9) |
| kubeconform | Apache License 2.0 | `scripts/fetch-schemas.sh` downloads `openapi2jsonschema.py` v0.8.0 at run time; nothing copied | [yannh/kubeconform](https://github.com/yannh/kubeconform) |
| Google Cloud documentation | Content under CC BY 4.0, code samples under Apache License 2.0 | The `gcloud container clusters create` command in `manifests/05-baseline/README.md`, from the GKE tutorial "Serve Gemma using GPUs with vLLM" | [docs.cloud.google.com](https://docs.cloud.google.com/kubernetes-engine/docs/tutorials/serve-gemma-gpu-vllm) |

The CRD schemas used by CI (KServe, Gateway API, llm-d router, Prometheus Operator) are downloaded at run time by `scripts/fetch-schemas.sh` and are not part of this repository.

This repository is licensed under the Apache License 2.0. Its [LICENSE](LICENSE) file is the copy of the licence that section 4(a) asks redistributors to provide. Modified files carry a notice of the change in their header comment, as section 4(b) requires.

Product and project names belong to their owners. This repository is not affiliated with or endorsed by any of the projects listed here.
