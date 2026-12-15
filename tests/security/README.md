# Part 9 security tests

Offline tests of the Part 9 policy set, and the CPU-lab contract cases of spec 5.1, as one uv project (Python 3.12, PyYAML 6.0.4, jsonschema 4.26.0, pytest 9.2.0).

```bash
# shellcheck disable=SC2164 # '|| exit' would close an interactive shell
cd tests/security
uv sync --frozen
uv run pytest -q
```

## Offline (run everywhere, no cluster)

| File | Checks |
| --- | --- |
| [test_policy_set.py](test_policy_set.py) | The objects in `manifests/09-security` agree with each other: listeners, header removal, identity headers, authorization against processor entitlements, quota rules per tenant, the exact POST-only route, the fail-closed buffered processor, the verifier in both roles, digests |
| [test_network_policy.py](test_network_policy.py) | The effective allow set of `80-network-policies.yaml`, computed by [di_security/netpol.py](di_security/netpol.py), equals [connectivity-matrix.yaml](connectivity-matrix.yaml); the article's own policies ([fixture](fixtures/part9-article-network-policies.yaml)) allow every protocol and port between roles, any pod in `monitoring` and `envoy-gateway-system`, and no path to tenant-salt |
| [test_evidence.py](test_evidence.py) | Records the cases write validate against `schemas/evidence-result.schema.json`; a PASS without assertions is impossible; the lab cases skip without a lab |

[fixtures/invalid](fixtures/invalid/) holds manifests kubeconform must reject (`scripts/test-security.sh`).

## CPU lab (skipped unless `DI_SEC_LAB=1`)

[cases/test_lab_security.py](cases/test_lab_security.py) has one case per required CPU test: credentials (missing, forged, expired, wrong API key), valid identity per tenant, unknown tenant and entitlement denials (objective, model, adapter), malformed and oversized bodies, the route allowlist (other paths, suffixes, encoded slashes, other methods, both listeners), what reaches the backend (salt, stripped KV fields and spoofed headers, rewritten path, through the [request recorder](../../security/request-recorder/)), the per-tenant quota, positive and negative network probes, and a tampered model blocking the engine.

Each case writes one evidence record to `DI_SEC_EVIDENCE_DIR` (default `results/security/`, git-ignored). A case whose inputs are missing writes SKIPPED, which the release gate holds on. The gateway-dependency faults (processor unavailable, timeout, malformed response; rate limit store outage) are failure exercises owned by [operations/failure-contract.yaml](../../operations/failure-contract.yaml), not duplicated here; tenant-salt's `fault-processor` is an injection tool for them. Inputs are listed at the top of the file; tokens come from a disposable test identity provider, never from a real one. [lab/](lab/) holds the lab overlay.

Synthetic marker tests here establish simulated trust-boundary behavior only. Cache isolation on a GPU is a separate GPU test.

Validation status: offline tests pass (37). The 9 lab cases ran on the CPU lab on 15 December 2026, set up and run by [lab/](lab/). Without `manifests/09-security/45-endpoint-picker-per-route.yaml`, seven pass ([records](../../docs/operate-closure/evidence/security-20261215T101307Z-05468d/)): the route allowlist fails because requests that match no route reach the Endpoint Picker (F57). With it, eight pass ([records](../../docs/operate-closure/evidence/security-20261215T115122Z-25c8a2/)); the credentials case failed in both runs because its forged token had no audience, so Envoy answered 403 rather than 401 (F59). With the owner's approval, that token now carries the right audience (401) and a token signed for another audience is checked separately (403). With the patch and the corrected case, all nine pass ([records](../../docs/operate-closure/evidence/security-20261215T143243Z-cbe651/)). Cost: none offline. Cleanup: `results/security/` and `.venv`.
