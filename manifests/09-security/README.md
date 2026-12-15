# Part 9: the trust boundary, deployable

Article: [Security and multi-tenancy](https://aymensegni.com/posts/distributed-inference-09-security-multi-tenancy). Composition: B1, proposed. Every file starts with a header naming its article section, sources and changes from the article.

## Apply order

| File | What it holds | Changes from the article |
| --- | --- | --- |
| [00-service-accounts.yaml](00-service-accounts.yaml) | Decode, prefill and tenant-salt accounts | One account per role; prefill and tenant-salt mount no token; no Secret listed |
| [10-gateway.yaml](10-gateway.yaml) | EnvoyProxy (ClusterIP) and the Gateway with HTTPS 443 and 8443 | The EnvoyProxy the article only describes |
| [20-client-traffic-policies.yaml](20-client-traffic-policies.yaml) | Early removal of every router header, per listener | Batch variant written out; `%2F` paths and underscore headers refused |
| [30-security-policies.yaml](30-security-policies.yaml) | JWT and claim headers for the apps; API key for the batch job; default-deny authorization | Batch listener gets an authorization rule; every rule is POST only |
| [40-inference-route.yaml](40-inference-route.yaml) | The only HTTPRoute | Exact path, `method: POST`, `ReplaceFullPath`; both listeners named |
| [45-endpoint-picker-per-route.yaml](45-endpoint-picker-per-route.yaml) | EnvoyPatchPolicy that runs the Endpoint Picker on the inference route only | New: without it, a request with no route reaches the picker before authentication (F57); it copies the filter Envoy AI Gateway generates, so check it after every upgrade |
| [50-tenant-salt.yaml](50-tenant-salt.yaml) | Entitlements, Deployment, Service, PDB and EnvoyExtensionPolicy of the body processor | The article's design made deployable |
| [60-rate-limits.yaml](60-rate-limits.yaml) | Global rate limit, one rule per tenant | Exact per-tenant rules instead of one `Distinct` rule |
| [70-resource-quota.yaml](70-resource-quota.yaml) | GPU quota | None |
| [80-network-policies.yaml](80-network-policies.yaml) | Default deny and the port map, per role | Namespace and pod selectors together; TCP only; UCX bounded; tenant-salt reachable |
| [90-support-assistant-hardened.yaml](90-support-assistant-hardened.yaml) | The service with verified artifacts | Storage-initializer off, `fetch-and-verify` in both roles, read-only model mount, images by digest |

Before you apply, replace the placeholders: `assistant.example.com`, the identity provider URLs, `REGISTRY` and `DIGEST` (tenant-salt and verifier images), `MODEL_BUCKET`, `CONTROL_PLANE_IP/32`, `MODEL_SOURCE_CIDR`. Create, outside Git: the `support-assistant-tls` certificate (cert-manager), the `support-batch-api-keys` and `tenant-salts` Secrets (External Secrets), and the `model-signing-trust` ConfigMap (policy and public key from the mirror pipeline). Merge [security/gateway-config](../../security/gateway-config/) into the Envoy Gateway configuration. The cluster needs an enforcing CNI (Dataplane V2).

These files replace Part 5's `kserve-ingress-gateway` and Part 7's `support-assistant`; the historical files in `05-baseline`, `06-routing-cache` and `07-disaggregation-autoscaling` are unchanged. Every `LLMInferenceService` here is still named `support-assistant`: apply one at a time.

## Validation

`scripts/test-security.sh` runs:

- kubeconform, strict, against Envoy Gateway v1.8.1, Gateway API v1.5.1, KServe v0.21.0 and Kubernetes v1.36.2 schemas ([security/kubeconform](../../security/kubeconform/)): 35 resources valid; four negative fixtures rejected;
- [tests/security/test_policy_set.py](../../tests/security/test_policy_set.py): cross-object checks, for example that every router header is removed or overwritten on both listeners, that gateway authorization and processor entitlements name the same tenant and objective pairs, that the only route is exact and POST-only, and that both roles verify before starting;
- [tests/security/test_network_policy.py](../../tests/security/test_network_policy.py): the effective allow set of `80-network-policies.yaml` equals [connectivity-matrix.yaml](../../tests/security/connectivity-matrix.yaml) exactly, and the article's policies allow 128 more connections in the same probe set.

Validation status: files 00 to 80 ran on the CPU lab on 15 December 2026 through [tests/security/lab](../../tests/security/lab/), with the substitutions that directory lists; 90 needs GPUs and has not run. The case records are in [docs/operate-closure/evidence/security-20261215T101307Z-05468d](../../docs/operate-closure/evidence/security-20261215T101307Z-05468d/), seven of nine passing, and, with 45, in [security-20261215T115122Z-25c8a2](../../docs/operate-closure/evidence/security-20261215T115122Z-25c8a2/), eight passing; the credentials case fails in both on its own token (F59). 45 was added after the lab showed requests with no route reaching the picker (F57). `20-client-traffic-policies.yaml` gained `connection.bufferLimit: 4Mi` after the lab showed Envoy's 32 KiB default refusing larger bodies (F58).

## Open items

- A user-managed route next to a scheduler ran on the CPU lab with the simulator: the service stayed Ready and served through the route. It has not run with the GPU service.
- Whether UCX in `vllm/vllm-openai:v0.35.0` honors `UCX_TCP_PORT_RANGE`; if not, P/D transfers fail under the policy and P/D stays unqualified.
- The Prometheus pod label (`app.kubernetes.io/name: prometheus`) and the kube-dns label are assumptions to confirm with the lab's positive probes.
- The body the Endpoint Picker sees after the processor is inferred from Envoy's filter chain, not observed.

Cost: no file creates cloud resources by itself; the `LLMInferenceService` requests GPUs. Cleanup: delete the objects in reverse order.
