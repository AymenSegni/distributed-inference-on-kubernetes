# CPU-lab setup for the security cases

These files run the Part 9 security cases ([cases/test_lab_security.py](../cases/test_lab_security.py)) on the disposable kind lab of [operations/cpu-lab](../../../operations/cpu-lab/). Never apply them where real tenants send traffic: they replace quotas and entitlements and add pods that carry the gateway proxies' labels.

| File | What it does |
| --- | --- |
| [make_inputs.py](make_inputs.py) | Generates disposable inputs into the lab state: a CA and a certificate for `assistant.example.com`, the identity provider's key set and test tokens, an API key, tenant salts, and a model-signing key |
| [make_model.sh](make_model.sh) | Signs a small model tree with the verifier's own CLI, makes a copy with one byte appended after signing, and checks both locally |
| [setup.sh](setup.sh) | Loads the lab images into kind, adds the rate limit store and Envoy Gateway's rate limit configuration, applies `manifests/09-security` 00 to 70, routes the simulator service through Part 9's HTTPRoute, then applies the overlay, the probe pods and the artifact pods |
| [run.sh](run.sh) | Probes the connectivity matrix before any policy, applies `80-network-policies.yaml`, runs the cases, records the observations, and writes `results/security/<run-id>/` with a `MANIFEST.sha256` |
| [observe.py](observe.py) | The observations `run.sh` keeps apart from the cases: probes, one request per tenant, request body sizes, and the artifact pods |
| [request-recorder.yaml](request-recorder.yaml) | The test-only [request recorder](../../../security/request-recorder/), reachable only from the gateway's proxies |
| [lab-overlay.yaml](lab-overlay.yaml) | A lab route `/support/lab-recorder/v1/chat/completions` to the recorder with the same listeners, identity and processor; low quotas (helpdesk 5 per minute); the tenant-salt entitlements extended with the lab route |
| [rate-limit-store.yaml](rate-limit-store.yaml) | A Valkey store at the address [the rate limit fragment](../../../security/gateway-config/) names |
| [probe-pods.yaml](probe-pods.yaml) | One BusyBox pod per probe source, with that source's namespace and labels |
| [artifact-pods.yaml](artifact-pods.yaml) | The artifact verifier as an init container, once on a signed model and once on a copy tampered after signing |
| [gateway-access.yaml](gateway-access.yaml) | A lab NodePort into the gateway's proxies. `run.sh` reaches it through a socat container on kind's Docker network, because `kubectl port-forward` exits when a client resets a connection, as the oversized-body case does |

## Lab substitutions

The lab runs the Part 9 objects as written, apart from the overlay above and these substitutions, which `setup.sh` and `run.sh` record in each run's `substitutions.txt`:

- The JWT provider reads an inline key set (`localJWKS`) instead of fetching `https://idp.example.com/.well-known/jwks.json`. Issuer, audience, claims and authorization rules are unchanged.
- Images are built from this repository's Dockerfiles and loaded into kind.
- The lab's simulator service routes through `support-assistant-inference`, as the hardened service in `90-support-assistant-hardened.yaml` does. The GPU service itself does not run here.
- `80-network-policies.yaml` gets the lab's API server endpoint for `CONTROL_PLANE_IP` and `192.0.2.0/24`, an unused documentation range, for `MODEL_SOURCE_CIDR`.
- The test client reaches the gateway through `gateway-access.yaml` and a socat container, not through the proxies' own Service, which stays ClusterIP.

## Run

With Rancher Desktop, set `DOCKER_HOST=unix://$HOME/.rd/docker.sock` for the Docker and kind commands. From the repository root, after `operations/cpu-lab/bootstrap.sh`:

```bash
S=operations/cpu-lab/.state/security
uv run --no-project --python 3.12 --with cryptography==51.0.1 python tests/security/lab/make_inputs.py "$S"
for name in request-recorder artifact-verifier; do docker build -t "di-lab/$name:dev" "security/$name"; done
docker build --target tenant-salt -t di-lab/tenant-salt:dev security/tenant-salt
```

Then run `tests/security/lab/make_model.sh "$S"`, `tests/security/lab/setup.sh` and `tests/security/lab/run.sh`. Cleanup: `operations/cpu-lab/cleanup.sh` deletes the cluster; the generated inputs stay in the git-ignored lab state until you delete them.
