# Envoy Gateway configuration fragment

[envoy-gateway-ratelimit.fragment.yaml](envoy-gateway-ratelimit.fragment.yaml) is the part of the EnvoyGateway configuration that Part 9's global rate limit needs: a Redis backend, a 100 ms timeout and `failClosed: true`. It is a fragment, not a Kubernetes object: merge it into the `envoy-gateway.yaml` key of the `envoy-gateway-config` ConfigMap (or the Helm value), keeping what KServe's installer and Envoy AI Gateway already set.

Envoy Gateway v1.8.1 lets traffic through when the rate limit service cannot answer, unless `rateLimit.failClosed` is true (`api/v1alpha1/envoygateway_types.go`; `internal/xds/translator/ratelimit.go` maps it to `failure_mode_deny`). Part 9 does not set it, so on its configuration a Redis outage lifts every tenant's quota. This fragment chooses the opposite: the quota is a security control, so an outage refuses requests with HTTP 500, and Redis becomes an availability dependency.

Validation status: integration-validated (`cpu-gateway`): `tests/security/lab/setup.sh` merged it into the lab's Envoy Gateway v1.8.1 on 15 December 2026, with a Valkey store, and the quota case passed. The failure exercise `rate-limiter-unavailable` in [operations/failure-contract.yaml](../../operations/failure-contract.yaml) checks the behavior. Cost: none in itself; Redis runs in the cluster. Cleanup: remove the keys.
