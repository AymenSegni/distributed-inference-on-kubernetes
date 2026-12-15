# Pinned schemas for the Part 9 and Part 12 manifests

[fetch-schemas.sh](fetch-schemas.sh) downloads, verifies by SHA-256 and converts the schemas that `scripts/test-security.sh` and `scripts/test-release.sh` pass to kubeconform:

| Source | Pin |
| --- | --- |
| Envoy Gateway CRDs | v1.8.1 release asset `envoy-gateway-crds.yaml` |
| Argo CD Application and AppProject CRDs | v3.6.6, `manifests/crds/` |
| Gateway API standard CRDs | v1.5.1 (same file and checksum as `scripts/fetch-schemas.sh`) |
| KServe LLMInferenceService CRD | v0.21.0 chart (same as `scripts/fetch-schemas.sh`) |
| Kubernetes core schemas | v1.36.2-standalone-strict from `yannh/kubernetes-json-schema` at commit `8f3a9bd` |
| Converter | kubeconform v0.8.0 `openapi2jsonschema.py` |

It writes to `${TMPDIR:-/tmp}/di-security-schemas` (or the path given) and reuses it when every file still verifies. It does not touch `.schemas/`, which the shared `scripts/fetch-schemas.sh` owns. The shared `scripts/validate.sh` kubeconform step does not have these schemas yet, so it cannot validate `manifests/09-security` or `manifests/12-gitops` on its own.

Network: HTTPS to github.com and raw.githubusercontent.com on first use. Cost: none. Cleanup: delete the output directory.
