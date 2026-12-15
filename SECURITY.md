# Security

## Report a problem privately

If you find a security problem in this repository, such as a manifest that exposes a service without authentication, a leaked credential, or instructions that would weaken a cluster's security, do not open a public issue or pull request. Contact the maintainer privately through the [contact page](https://aymensegni.com/contact) and include:

- the file and line, or the article and section,
- what an attacker could do, and under which conditions,
- how you found it, without exploit code against systems you do not own.

You will get an acknowledgement, and the fix will be logged in [docs/corrections.md](docs/corrections.md) once it is public. Tell us whether you want to be credited.

## Problems in upstream projects

Vulnerabilities in KServe, llm-d, vLLM, inference-perf, OpenRL, KEDA, Envoy Gateway or any other upstream project belong to that project. Report them through its own security policy. If an article or a file here makes you exposed to a known upstream vulnerability, report that here as well.

## What this repository does and does not contain

The repository contains example manifests and configurations with placeholder values only: no real keys, tokens or endpoints. CI scans every push and pull request for secrets with gitleaks.

Some of what the series deploys has known security limits. Read these before you run anything:

- OpenRL v0.0.9's API server has no authentication. Reach it only through `kubectl port-forward`.
- vLLM's prefix cache and any persisted KV cache tier hold data derived from prompts. Part 3 of the series covers `cache_salt`, separate volumes per tenant, and retention.
- KV cache transfer between prefill and decode pods is not encrypted.
- The clusters in the series are labs. They are not hardened for production traffic.

## Test boundaries for the security tooling and the CPU lab

The Operate parts add tools that probe a trust boundary on purpose. Use them only where a mistake cannot reach real tenants or real credentials:

- **Disposable clusters only.** The CPU lab ([operations/cpu-lab](operations/cpu-lab/)) creates a local kind cluster and deletes it with `cleanup.sh`. The lab cases in [tests/security](tests/security/) and the failure exercises run only when you set their lab variables (`DI_SEC_LAB=1`, the failure runner's sandbox allowlist), against a context you name; nothing defaults to a real cluster. Never point them at a shared or production cluster.
- **Generated keys and synthetic identities only.** The artifact verifier's tests generate their signing keys per run and discard them; tenant salts in the tenant-salt tests are generated per run. Lab tokens must come from a disposable test identity provider, and the lab's API key and salts from throwaway Secrets. Production signing keys, salts and API keys never enter this repository, its tests or its CI.
- **No cloud credentials.** No test, script or workflow here needs a cloud account, and CI runs with a read-only token and no secrets. The GPU qualification procedures in [operations/gpu-qualification](operations/gpu-qualification/) are documentation until the owner approves a lab and a budget.
- **Test-only components stay in the lab.** The request recorder (`security/request-recorder`), the fault processor (`security/tenant-salt/cmd/fault-processor`) and the lab overlay (`tests/security/lab`) weaken or observe the request path by design. Never deploy them where real traffic can reach them.
- **Lab state is local.** `operations/cpu-lab/.state/` holds the lab's kubeconfig, including a client key for the disposable cluster. It is git-ignored; do not copy it into issues, logs or evidence. A local `gitleaks dir` scan reports it while a lab exists, which is expected.
- **Evidence is synthetic.** Records under `docs/operate-closure/evidence/` come from synthetic prompts and identities. Do not add records from runs that carried real prompts.

The security controls in [manifests/09-security](manifests/09-security/) are static-validated, not proven on a running gateway. Treat their guarantees as configured, not observed, until the CPU-lab cases and the GPU qualification have run.
