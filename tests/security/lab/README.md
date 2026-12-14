# CPU-lab overlay for the security cases

Apply after `manifests/09-security` in a disposable lab only:

| File | What it adds |
| --- | --- |
| [request-recorder.yaml](request-recorder.yaml) | The test-only [request recorder](../../../security/request-recorder/), reachable only from the gateway's proxies |
| [lab-overlay.yaml](lab-overlay.yaml) | A lab route `/support/lab-recorder/v1/chat/completions` to the recorder with the same listeners, identity and processor; low quotas (helpdesk 5 per minute); the tenant-salt entitlements extended with the lab route |

The overlay replaces the `tenant-salt-entitlements` ConfigMap and the `tenant-limits` policy of the same names, so restart tenant-salt after applying it (`kubectl rollout restart deployment/tenant-salt -n support`). Never apply it where real tenants send traffic.

Validation status: static-validated (kubeconform through `scripts/test-security.sh`). Not run. Cost: none beyond the lab. Cleanup: delete both files' objects and re-apply `manifests/09-security/50-tenant-salt.yaml` and `60-rate-limits.yaml`.
