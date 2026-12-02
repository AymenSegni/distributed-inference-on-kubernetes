# Changelog

Each release names the series revision it was extracted from, so every artifact can be traced to the article text it came from.

## Unreleased

Follows the corrections accepted on 2 December 2026. They are in blog PR 16 (private repository) and not yet published; see [docs/corrections.md](docs/corrections.md).

- `support-assistant-pd.yaml`: removed `keda.advanced.horizontalPodAutoscalerConfig`, which KServe v0.21.0's CRD rule rejects. The v0.1.0 file is not admitted by a v0.21.0 API server.
- `chat-baseline.yml`, `chat-many-prefixes.yml`: now state `num_requests: 2000`. The load does not change.
- Part 7 README: stop, apply, start instead of an in-place update; checks for the router profile and the KV connector.
- Part 5 README, cost and cleanup: the gateway load balancer's cost, public exposure and leftovers.
- Failure modes: the NetworkPolicy exercise checks enforcement first and closes only the NIXL ports.
- `check_static_content.py`: now requires one `--kv-transfer-config` per P/D role, no HPA behavior block and a stated sweep size. A new known-gap fixture covers the CRD's CEL rule (a validation rule written in the CRD).
- `tests/kserve-v0.21.0`: render and envtest checks for the Part 6 and 7 manifests. A maintainer runs them; CI does not.

Nothing here is runtime-validated.

## 0.1.0 (1 December 2026)

First release. Extracted from the series at blog commit `6807b4c1aa64bcced71316c5fad2194e5b67ac38` (30 November 2026), with versions pinned as of that date.

- Design sheet from Part 4 and its build status from Part 7, plus an empty template.
- Manifests for Parts 5 to 7: the baseline service, the gateway and ServiceMonitor; the four cells of the routing and CPU-tier measurement and a scheduler weights variant; the disaggregated service with KEDA scaling and the InferenceObjectives; one experimental router v1.0.0 configuration.
- inference-perf v0.7.1 configurations for the chat baseline, the documents profile, many prefixes and multi-turn sessions; PromQL queries; empty result templates; a calculator for the 2x2 effects.
- Runbook and failure modes from Part 8, with sandbox-only exercise steps.
- OpenRL v0.0.9 quickstart and the adapter hand-off design.
- Apache License 2.0.
- Static validation in CI: yamllint, shellcheck, markdownlint, lychee, kubeconform against the pinned CRD schemas, inference-perf's config loader, promtool, actionlint and gitleaks.

Nothing in this release is runtime-validated. See [docs/validation-status.md](docs/validation-status.md).
