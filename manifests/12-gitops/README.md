# Part 12: the stack as Argo CD Applications

Article: [GitOps and release engineering](https://aymensegni.com/posts/distributed-inference-12-gitops-release-engineering), Step 1. Composition: B1. Argo CD v3.6.6.

| File | What it holds |
| --- | --- |
| [00-argocd-cm-health.yaml](00-argocd-cm-health.yaml) | The `argoproj.io_Application` health check (verbatim from Argo CD v3.6.6 `docs/operator-manual/health.md`, which says app-of-apps waves need it) and an `LLMInferenceService` check on its Ready condition. Merge the keys into your `argocd-cm` |
| [01-appproject.yaml](01-appproject.yaml) | Project `inference-platform`: one source repository, named destinations, a cluster-resource allowlist |
| [02-root-application.yaml](02-root-application.yaml) | The app of apps, applied once by hand, so break-glass can suspend it |
| [apps/](apps/) | One Application per layer, sync waves 0 to 8 in Part 5's install order; `selfHeal: true`, `prune: false`, server-side apply, bounded retries, no cascading finalizer |

## Layers to vendor into the platform repository

The Applications read `https://git.example.com/platform/inference.git` (placeholder), so that every upgrade is a reviewed diff, as Part 12 recommends. Vendor each layer at its pin:

| Wave | Application | Path | Contents |
| --- | --- | --- | --- |
| 0 | `cert-manager` | `layers/00-cert-manager/v1.17.0` | cert-manager v1.17.0 release manifest |
| 1 | `api-crds` | `layers/10-api-crds/gateway-api-v1.5.1-gie-v1.5.0` | Gateway API v1.5.1 standard CRDs, Inference Extension v1.5.0 CRDs |
| 2 | `gateway` | `layers/20-gateway/envoy-gateway-v1.8.1-ai-gateway-v1.1.0` | Envoy Gateway v1.8.1 with [security/gateway-config](../../security/gateway-config/), Envoy AI Gateway v1.1.0, GatewayClass `envoy` |
| 3 | `lws` | `layers/30-lws/v0.8.0` | LeaderWorkerSet v0.8.0 |
| 4 | `kserve` | `layers/40-kserve/v0.21.0` | KServe v0.21.0 LLMInferenceService CRDs and controller |
| 5 | `kserve-presets` | `layers/50-kserve-presets/v0.21.0` | The v0.21.0 presets |
| 6 | `platform` | `layers/60-platform` | KEDA 2.20.2, kube-prometheus-stack 94.2.2, External Secrets, Redis, namespace `support` |
| 7 | `edge` | `layers/70-edge` | [manifests/09-security](../09-security/) files 00 to 80 |
| 8 | `support` | `layers/80-support` | `90-support-assistant-hardened.yaml`, Part 7's InferenceObjectives, PDBs, rules, admission policy |

Numeric waves order the syncs; they do not prove readiness. Wave 4 is healthy when its Deployments are, which is not the same as KServe's webhook serving. Test the order on the CPU lab: bootstrap, then check that each wave's dependents apply without "connection refused".

The historical baseline in `manifests/05-baseline` to `07-disaggregation-autoscaling` is unchanged and not managed by these Applications.

Validation status: static-validated (kubeconform against the Argo CD v3.6.6 CRDs: 12 resources valid; structure tests in [operations/release-gate/tests/test_gitops.py](../../operations/release-gate/tests/test_gitops.py)). The custom Lua check has not been executed. Not run on a cluster. Rollback and emergency control: [operations/rollback-and-break-glass.md](../../operations/rollback-and-break-glass.md). Cost: none by itself; the layers it syncs create what their own pages describe. Cleanup: delete the root Application, then the layers in reverse wave order (no finalizers, so nothing cascades).
