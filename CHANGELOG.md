# Changelog

Each release names the series revision it was extracted from, so every artifact can be traced to the article text it came from.

## Unreleased (proposed as 0.2.0, not tagged)

Adds the Operate chapter, Parts 9 to 15, and the corrections of mission DI-OPERATE-01. Nothing is tagged or released until the owner approves it. The Build artifacts of 0.1.1 stay reproducible as composition B0; the Operate artifacts target B1, which is proposed and not qualified. B2 does not exist. No GPU result exists. The CPU lab ran end to end on kind on 14 December 2026, and its first exercise result is recorded, a FAIL, in [docs/corrections.md](docs/corrections.md).

Added:

- Compositions: [compositions/registry.yaml](compositions/registry.yaml) and lock files for B0, B1 and B3.
- Common evidence record: [schemas/evidence-result.schema.json](schemas/evidence-result.schema.json), shared by failure, security, governance, quality, release and cost checks, and the traceability register [docs/operate-closure/traceability.yaml](docs/operate-closure/traceability.yaml).
- Part 9: deployable trust boundary in [manifests/09-security/](manifests/09-security/), the tenant salt service, artifact verifier and request recorder in [security/](security/), and [tests/security/](tests/security/).
- Parts 10 and 11: the failure contract, the [failure runner](operations/failure-runner/), exercise adapters, the [CPU lab](operations/cpu-lab/) and the [GPU qualification procedures](operations/gpu-qualification/README.md), which have not run.
- Part 12: Argo CD layout in [manifests/12-gitops/](manifests/12-gitops/), the [release gate](operations/release-gate/), release policy and change classes.
- Part 13: the [cost calculator and worksheet](benchmarks/finops/) and corrected recording rules with promtool tests in [benchmarks/queries/](benchmarks/queries/README.md).
- Part 14: the data inventory, placement check and telemetry marker harness in [governance/](governance/), and [manifests/14-governance/](manifests/14-governance/).
- Part 15: statistics, the promotion gate and dataset, record and provenance checks in [quality/](quality/), and the isolated evaluation environment in [manifests/15-quality/](manifests/15-quality/).
- One offline test script per package: `scripts/test-security.sh`, `test-failure-runner.sh`, `test-release.sh`, `test-finops.sh`, `test-governance.sh`, `test-quality.sh`.

Fixed after the CPU lab:

- Part 9: `20-client-traffic-policies.yaml` sets `connection.bufferLimit: 4Mi` on both listeners. With Envoy Gateway's 32 KiB default, any request body of 32 KiB or more got 413 before the body processor saw it.
- `security/tenant-salt/Dockerfile` copies `testdata/`, without which its `go test` step failed and the image never built.
- Part 9: [45-endpoint-picker-per-route.yaml](manifests/09-security/45-endpoint-picker-per-route.yaml) runs the Endpoint Picker on the inference route only. Before it, a request that matched no route reached the picker without authentication.
- The credentials case's forged token carries the right audience, so it tests the signature (401), and a token signed for another audience is checked separately (403). Changed with the owner's approval after the first runs failed on it.
- [tests/security/lab/](tests/security/lab/) sets up and runs the Part 9 cases on the CPU lab.

Migration notes from 0.1.1:

- **Pinned model revision.** B1 names the model by revision: `hf://Qwen/Qwen3.6-27B-FP8:a56219b8202864dc6d3e565be5ff1eea01f54cb4`. A manifest that still uses the bare `hf://Qwen/Qwen3.6-27B-FP8` follows the repository's `main` branch; add the revision before you compare results across runs.
- **Results.** Every check now writes one record in the common evidence schema, whatever its outcome. The failure record moves from the v1 template [benchmarks/results-template/failure-exercises.csv](benchmarks/results-template/failure-exercises.csv) to `summary.csv` version 2, derived from the records by `failure-runner summarize`; [the column mapping](operations/failure-runner/README.md#summary-csv-and-migration) lists every renamed field. The v1 template held no rows, so nothing needs converting.
- **Part 11 harness.** The published `run-exercise.sh` and `stream_outcomes.py` are replaced by `failure-runner`. Its exit codes differ: 0 PASS, 1 FAIL, 2 ERROR, 3 INCONCLUSIVE, 4 SKIPPED, 5 NOT_RUN. A failed cleanup is an ERROR, and a run against anything but an allowlisted disposable cluster is refused.
- **Part 13 rules.** `support:vllm_idle_replicas` and `support:gpu_not_serving` no longer fall back to zero. While telemetry is incomplete they are absent, and `support:finops_telemetry_state{state="unknown"}` and `support:finops_telemetry_problem` say why. Dashboards and alerts that read a missing series as 0 must read the state series instead. kube-state-metrics needs `cloud.google.com/gke-nodepool` in `metricLabelsAllowlist`.
- **Part 15 gate.** The published `quality/gate.py` is replaced by `python -m qgate gate`, which adds exit code 3 for invalid input and runner errors (held, never promoted) and requires the policy, both arms' lock hashes and the prerequisite evidence in its input.

## 0.1.1 (2 December 2026)

Corrective release. It replaces the v0.1.0 Part 7 manifest, which KServe v0.21.0 rejects, and follows the corrections published on 2 December 2026 in blog commit `848834a5bf3a842c0bdafd1e832c8b617b780085`. The files marked "as published" match that commit. The pinned versions are the same as in 0.1.0. See [docs/corrections.md](docs/corrections.md).

- `support-assistant-pd.yaml`: removed `keda.advanced.horizontalPodAutoscalerConfig`, which KServe v0.21.0's CRD rule rejects. The v0.1.0 file is not admitted by a v0.21.0 API server.
- `chat-baseline.yml`, `chat-many-prefixes.yml`: now state `num_requests: 2000`. The load does not change.
- Part 7 README: stop, apply, start instead of an in-place update; checks for the router profile and the KV connector.
- Part 5 README, cost and cleanup: the gateway load balancer's cost, public exposure and leftovers.
- Failure modes: the NetworkPolicy exercise checks enforcement first and closes only the NIXL ports.
- `check_static_content.py`: now requires one `--kv-transfer-config` per P/D role, no HPA behavior block and a stated sweep size. A new known-gap fixture covers the CRD's CEL rule (a validation rule written in the CRD).
- `tests/kserve-v0.21.0`: render and envtest checks for the Part 6 and 7 manifests. A maintainer runs them; CI does not.
- README: the series link opens the series page instead of Part 1.

Nothing in this release is runtime-validated. See [docs/validation-status.md](docs/validation-status.md).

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
