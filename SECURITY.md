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
