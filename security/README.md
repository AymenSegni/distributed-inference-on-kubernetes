# Security components for Part 9

Article: [Security and multi-tenancy](https://aymensegni.com/posts/distributed-inference-09-security-multi-tenancy) (Part 9). Composition: B1, proposed ([registry](../compositions/registry.yaml)). Work package M2 of DI-OPERATE-01.

| Directory | What it is | Validation status |
| --- | --- | --- |
| [tenant-salt/](tenant-salt/) | Envoy ext_proc service that sets each tenant's `cache_salt`, removes `kv_transfer_params` and refuses unknown tenants, unentitled models and malformed input | Static-validated (unit tests); image not built; not run on a cluster |
| [request-recorder/](request-recorder/) | Test-only backend that records what reached it after the gateway | Static-validated (unit tests) |
| [artifact-verifier/](artifact-verifier/) | Download-then-verify init container for model and adapter trees (OpenSSF model signing) | Static-validated (unit tests); KServe v0.21.0 render order tested against KServe's own code |
| [kubeconform/](kubeconform/) | Pinned schema fetch for the Part 9 and Part 12 manifests | Used by `scripts/test-security.sh` and `scripts/test-release.sh` |
| [gateway-config/](gateway-config/) | Fragment of the Envoy Gateway configuration: Redis rate limit backend, failing closed | Design |

The Kubernetes objects that deploy these components are in [manifests/09-security/](../manifests/09-security/). The CPU-lab cases that exercise them are in [tests/security/](../tests/security/).

Run every offline test with `scripts/test-security.sh`. It needs Go 1.26, uv and kubeconform, no cluster and no GPU, and costs nothing. Nothing here creates cloud resources; cleanup is deleting the local `.venv` directories and the schema cache it prints.
