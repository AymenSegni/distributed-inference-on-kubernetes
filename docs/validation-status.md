# Validation status

What has been checked for each artifact, by which tool, against which version, and what has not been checked. A passing CI run means the files are well formed for the pinned versions. It does not mean they serve a request.

Until 14 December 2026 nothing in this repository had run on a Kubernetes cluster. Two manifests had been run through KServe v0.21.0's admission and controller in envtest, an API server without nodes; that is marked where it applies. On 14 December 2026 the CPU lab ([operations/cpu-lab](../operations/cpu-lab/)) ran end to end on kind with the llm-d inference simulator, and one failure exercise ran on it (see [Recorded runs](#recorded-runs)). Nothing has run on a GPU, so nothing is gpu-validated, and no composition is qualified: B2 does not exist.

## Statuses

| Status | Meaning |
| --- | --- |
| Documentation-derived | Extracted or adapted from an article or an upstream source; not machine-checked beyond parsing |
| Static-validated | Parsed and checked by the named tooling against the pinned versions and schemas |
| Runtime-validated | Executed in a documented environment, with evidence. **No artifact has this status.** |
| Experimental / untested | Proposed or incomplete; not claimed to work end to end |

The operate work (DI-OPERATE-01) uses the vocabulary of its evidence model, which refines the statuses above without replacing their history. A single artifact can hold several statuses for different claims.

| Status | Meaning | Relation to the statuses above |
| --- | --- | --- |
| source-derived | Inferred from a named upstream source at a named tag or commit | Refines documentation-derived |
| design | A proposal, incomplete or untested | Same as experimental / untested |
| static-validated | Syntax, schema, configuration loader or unit-level logic checked by a named tool, with its result | Same as static-validated |
| integration-validated, with a subtype | Run against a real API server (`api-server`), a controller (`controller`), the CPU simulator (`cpu-simulator`) or the CPU simulator behind the real gateway (`cpu-gateway`), with evidence | New. The envtest runs of 2 December 2026 are `api-server` and `controller` |
| gpu-validated | Run on real accelerators and connector paths, with evidence | The GPU form of runtime-validated. **Nothing has this status.** |
| production-observed | A bounded observation under real operating conditions, with publishable evidence | **Nothing has this status.** |

A passed unit test is not a passed cluster test. A record proves only its own scope, composition and verdict: an integration-validated record with verdict FAIL is evidence that the stack violated its contract, not that it works.

## Artifacts

| Artifact | Form | Status | Checked by | Not checked |
| --- | --- | --- | --- | --- |
| `manifests/05-baseline/support-assistant-baseline.yaml` | As published | Static-validated | kubeconform, strict, KServe v0.21.0 `LLMInferenceService` v1alpha2 schema | CEL rules, KServe webhooks, preset merge, whether the model loads |
| `manifests/05-baseline/servicemonitor.yaml` | As published | Static-validated | kubeconform, strict, Prometheus Operator v0.95.2 `ServiceMonitor` v1 schema (kube-prometheus-stack 94.2.2) | Whether Prometheus selects it; the KServe-tested chart 83.4.0 |
| `manifests/05-baseline/gateway.yaml` | Derived | Static-validated | kubeconform, strict, Gateway API v1.5.1 `Gateway` v1 schema | CEL rules, Envoy Gateway's own validation |
| `manifests/06-routing-cache/cells/cell-a-baseline-two-replicas.yaml` | Composed | Static-validated | kubeconform, strict, KServe v0.21.0 schema | As above; never applied |
| `manifests/06-routing-cache/cells/cell-b-routing.yaml` | Composed | Static-validated | kubeconform, strict, KServe v0.21.0 schema | As above; never applied |
| `manifests/06-routing-cache/cells/cell-c-cpu-tier.yaml` | Composed | Static-validated | kubeconform, strict, KServe v0.21.0 schema | As above; never applied |
| `manifests/06-routing-cache/cells/cell-d-routing-cpu-tier.yaml` | As published | Static-validated | kubeconform, strict, KServe v0.21.0 schema; admitted and reconciled in envtest (2 December 2026) | Pods, routing, the model |
| `manifests/06-routing-cache/variants/scheduler-weights-override.yaml` | Composed | Static-validated, except the inline policy | kubeconform, strict, KServe v0.21.0 schema | **The inline `EndpointPickerConfig`**: the CRD stores it as free-form data and no schema exists for it (see known gaps) |
| `manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml` | As published | Static-validated | kubeconform, strict, KServe v0.21.0 schema; the `--kv-transfer-config` JSON parsed, exactly one flag per role, no `kvCacheOffloading`, no HPA behavior block; both KEDA trigger queries parsed by promtool; CEL rules, webhooks and reconciliation in envtest, and the presets' launch script with a stub `vllm` (2 December 2026) | vLLM's own validation of the connector JSON; NIXL over TCP; whether the trigger metrics exist; KEDA and the HPA; anything that needs a pod |
| `manifests/07-disaggregation-autoscaling/objectives.yaml` | As published | Static-validated | kubeconform, strict, llm-d router v0.10.0 `InferenceObjective` v1alpha2 schema | Whether the router honours the priorities |
| `manifests/07-disaggregation-autoscaling/experimental/selective-pd-epp-config.router-v1.0.0.yaml` | Derived | Experimental / untested | yamllint; CI diffs it against the upstream file (one value changed) | No schema exists for `EndpointPickerConfig`; not compatible with the pinned set; never run |
| `benchmarks/configs/chat-baseline.yml` | As published | Static-validated | inference-perf 0.7.1 `read_config`, strict | Never run against a server |
| `benchmarks/configs/chat-sessions.yml` | As published | Static-validated | inference-perf 0.7.1 `read_config`, strict | Never run against a server |
| `benchmarks/configs/chat-many-prefixes.yml` | Composed | Static-validated | inference-perf 0.7.1 `read_config`, strict | Never run against a server |
| `benchmarks/configs/documents-baseline.yml` | Composed | Static-validated | inference-perf 0.7.1 `read_config`, strict | Never run; its load stages and target are this repository's choices |
| `benchmarks/queries/*.promql` | As published | Static-validated | promtool 3.16.0 (PromQL parser) | Whether the metric names exist in your vLLM version's `/metrics` |
| `benchmarks/results-template/*.csv` | Composed | Documentation-derived | `check_static_content.py`: no cell holds a number | None needed |
| `benchmarks/scripts/compute_effects.py` | Composed | Static-validated | shellcheck n/a; Python unit tests with synthetic inputs | Arithmetic only; no statistics |
| `design/support-assistant.yaml`, `design/support-assistant.build-status.yaml` | As published | Documentation-derived | yamllint (parses) | Worksheets for people; nothing reads them |
| `design/design-sheet-template.yaml` | Composed | Documentation-derived | yamllint | As above |
| Shell commands in the READMEs | Documentation-derived, adapted as listed in [provenance.md](provenance.md#command-adaptations-in-the-readmes) | Static-validated (syntax and lint only) | `bash -n` and shellcheck on every `bash` block | **Never executed.** gcloud, Helm and kubectl commands have not run against any project or cluster. |
| `operations/runbook.md` | Derived | Documentation-derived | markdownlint, links | Not exercised |
| `operations/failure-modes.md`, documented behaviour table | Derived | Documentation-derived | markdownlint, links | Not exercised |
| `operations/failure-modes.md`, exercise steps and the `block-nixl` NetworkPolicy | Composed | Experimental / untested (the executable forms are the failure-runner exercises below) | `bash -n`, shellcheck; the policy's labels compared with the Deployments KServe's controller generates in envtest | Never run; no policy has been applied; enforcement is a property of your cluster |
| `tests/kserve-v0.21.0/*_test.go` | Composed | Run on 2 December 2026, see its README | KServe v0.21.0's test suite, envtest Kubernetes 1.36.2 | Not in CI. Shows what KServe's code does with these files, not that they serve |
| `post-training/README.md`, OpenRL quickstart | Derived | Documentation-derived | `bash -n`, shellcheck; the v0.0.9 bundle's checksum checked against the release's `checksums.sha256` | Never run; needs a DRA-enabled cluster |
| `post-training/adapter-handoff-design.md` | Derived | Experimental / untested | markdownlint, links | A design; step 3 has no documented procedure |

## Operate-closure artifacts (Parts 9 to 15)

Statuses use the vocabulary above. Counts are from each package's test script, run on 15 December 2026 on macOS with no cluster.

| Artifact | Status | Checked by | Not checked |
| --- | --- | --- | --- |
| `compositions/registry.yaml`, `compositions/*.lock.yaml` | source-derived (pins read at their tags), static-validated (yamllint; read by the runner and the release gate in their tests) | yamllint; runner and release-gate unit tests | B1 is proposed, not qualified; B2 does not exist; B3 is a candidate |
| `schemas/*.schema.json` | static-validated | JSON parse; each package's tests validate their records against them | Nothing beyond the records the tests produce |
| `docs/operate-closure/baseline.md`, `traceability.yaml` | source-derived | yamllint (traceability) | — |
| `operations/failure-contract.yaml` | static-validated (schema and cross-reference checks); the `picker-unavailable` row also integration-validated (`cpu-gateway`), observed once, verdict FAIL | `scripts/test-failure-runner.sh` | Every other row is not observed |
| `operations/failure-runner/` | static-validated: 201 offline tests, including reproductions of the defects of the harness published in Part 11; executed once against the CPU lab | `scripts/test-failure-runner.sh` (pytest, uv-locked) | Only one exercise has run on a cluster |
| `operations/exercises/picker_unavailable.py` | integration-validated (`cpu-gateway`): runs `20261214T230157Z-e07cd2` and `20261214T231926Z-17fd28`, verdict FAIL both times | Lifecycle tests; the recorded runs | The GPU tier; the owner decision on its draining phase is pending |
| `operations/exercises/` (the other four adapters) | static-validated | Lifecycle tests against a fake cluster in simulated time | Never run on a cluster |
| `operations/gpu-qualification/` | design | markdownlint, links, shell blocks | Never executed; needs owner approval and a budget |
| `operations/cpu-lab/` | integration-validated: bootstrap, readiness and the `picker-unavailable` exercise ran end to end on kind on 14 December 2026 | The recorded runs and their environment captures; a clean rebuild from the scripts alone on the same day passed all five readiness checks before run `20261214T231926Z-17fd28` | Runs on a desktop VM only; the CI job has not run |
| `.github/workflows/failure-runner.yml` | static-validated | actionlint 1.7.12 | Never run on GitHub |
| `security/tenant-salt/` | static-validated (77 unit tests and subtests); integration-validated (`cpu-gateway`), 15 December 2026 | `scripts/test-security.sh` (go vet, go test -race); the security run below | Not run under GPU load |
| `security/request-recorder/` | static-validated (4 unit tests); integration-validated (`cpu-gateway`), 15 December 2026 | `scripts/test-security.sh`; the security run below | Test-only |
| `security/artifact-verifier/` | static-validated (24 tests); integration-validated (`cpu-gateway`): init container on kind, 15 December 2026 | `scripts/test-security.sh` (pytest); the security run below | `gs://` tested only against a local fake; what a GPU engine loads is unobservable |
| `security/gateway-config/` | integration-validated (`cpu-gateway`): merged into the lab's Envoy Gateway, 15 December 2026 | `tests/security/lab/setup.sh`; the quota case | The store outage (`rate-limiter-unavailable`) has not run |
| `tests/security/` | static-validated (37 offline tests); integration-validated (`cpu-gateway`): the 9 CPU-lab cases pass with `45-endpoint-picker-per-route.yaml` and the corrected credentials case | `scripts/test-security.sh`; `tests/security/lab/run.sh` | The dependency exercises have not run |
| `manifests/09-security/` | static-validated; 00 to 80 integration-validated (`cpu-gateway`), 15 December 2026 | kubeconform, pinned schemas; `tests/security/lab/` | 90 needs GPUs; the lab uses an inline key set and lower quotas |
| `manifests/12-gitops/` | static-validated (Argo CD v3.6.6 CRDs) | kubeconform; `operations/release-gate/tests/test_gitops.py` | The custom Lua health check has not executed; never applied |
| `operations/release-gate/`, `operations/change-classes.yaml`, `operations/release-policy.yaml` | static-validated (42 tests) | `scripts/test-release.sh` | No real release decided |
| `operations/rollback-and-break-glass.md`, `operations/incident-response.md` | design | markdownlint, links | No step has run |
| `benchmarks/finops/` | static-validated (78 tests; promtool rule tests) | `scripts/test-finops.sh` | Never read a real billing export; every example is synthetic |
| `benchmarks/queries/` (corrected rules and tests) | static-validated | promtool 3.16.0 `check rules`, `test rules` | Never ran against a live Prometheus |
| `governance/` | static-validated (71 tests) | `scripts/test-governance.sh` | Never read a running cluster, project or bucket |
| `manifests/14-governance/`, `manifests/15-quality/` | design (kubeconform-valid) | kubeconform, pinned schemas | CEL expressions not evaluated by an API server; never applied |
| `quality/` | static-validated (203 tests) | `scripts/test-quality.sh` | No evaluation has run; every score is a synthetic input |

## Recorded runs

| Run | Exercise | Composition and tier | Scope | Verdict | Evidence |
| --- | --- | --- | --- | --- | --- |
| `20261214T230157Z-e07cd2` | `picker-unavailable` | B1, CPU (kind, llm-d-inference-sim v1.1.0) | integration-validated, `cpu-gateway` | FAIL (A2, A3, A4); A1, A5, A6, A7 PASS; cleanup verified; recovery 92.9 s against a 120 s target | [evidence](operate-closure/evidence/20261214T230157Z-e07cd2/B1/picker-unavailable/) |
| `20261214T231926Z-17fd28` | `picker-unavailable`, on a lab rebuilt from the scripts alone | B1, CPU (kind, llm-d-inference-sim v1.1.0) | integration-validated, `cpu-gateway` | FAIL (A2, A4); A1, A3, A5, A6, A7 PASS; cleanup verified; recovery 98.1 s against a 120 s target | [evidence](operate-closure/evidence/20261214T231926Z-17fd28/B1/picker-unavailable/) |
| `20261215T100226Z-65bf29` | Part 9 security cases, on the manifests as first written | B1, CPU (kind, Envoy Gateway v1.8.1, simulator) | integration-validated, `cpu-gateway` | 7 PASS, 2 FAIL (route allowlist, credentials); bodies of 32 KiB and more refused | [evidence](operate-closure/evidence/security-20261215T100226Z-65bf29/) |
| `20261215T101307Z-05468d` | Part 9 security cases, with `connection.bufferLimit: 4Mi` | B1, CPU (kind, Envoy Gateway v1.8.1, simulator) | integration-validated, `cpu-gateway` | 7 PASS, 2 FAIL (route allowlist, credentials) | [evidence](operate-closure/evidence/security-20261215T101307Z-05468d/) |
| `20261215T115122Z-25c8a2` | Part 9 security cases, with `45-endpoint-picker-per-route.yaml` | B1, CPU (kind, Envoy Gateway v1.8.1, simulator) | integration-validated, `cpu-gateway` | 8 PASS, 1 FAIL (credentials) | [evidence](operate-closure/evidence/security-20261215T115122Z-25c8a2/) |
| `20261215T143243Z-cbe651` | Part 9 security cases on a lab rebuilt by the scripts, with the picker patch and the corrected credentials case | B1, CPU (kind, Envoy Gateway v1.8.1, simulator) | integration-validated, `cpu-gateway` | 9 PASS | [evidence](operate-closure/evidence/security-20261215T143243Z-cbe651/) |

What the runs showed: for about 30 s after the scale to zero, the terminating picker kept serving requests (router v0.10.0's `--drain-timeout` default); after that, every request failed with HTTP 500 until the picker returned, after a median of 8.7 s in the first run and 10.5 s in the second, and up to 20 s in both. The first run's HTTP-error assertion failed because one stream was cut when the old picker stopped; the second run had no cut stream. Fail-closed is confirmed on the CPU tier once the picker process is gone; the slow rejections fail the 5 s bound. Whether to split the exercise into a draining and an absent phase is an owner decision recorded in the failure contract, and the verdict stays FAIL until then. The first run was recorded against contract 1.0.0, so the aggregator now reports it as stale; the second ran against 1.1.0, the current contract. The contract's `observed_behavior` names the first run only, because adding a run there changes the contract's hash and would make the second run stale too.

What the security runs showed: authentication, entitlements, malformed and oversized bodies, the rewritten body at the backend, per-tenant quotas, the NetworkPolicies and the artifact verifier behave as Part 9 says. Two cases fail on the manifests as first written. A `POST` to a path that matches no route reaches the Endpoint Picker before any authentication, because Envoy AI Gateway v1.1.0 enables the picker's filter on the whole listener (F57). `manifests/09-security/45-endpoint-picker-per-route.yaml` fixes it: with it, such requests get 404 without reaching the picker, and the route-allowlist case passes ([measurements](operate-closure/evidence/security-experiments-picker-patch-20261215/)). The credentials case's forged token had no audience, so Envoy answered 403 rather than 401 (F59); with the owner's approval the case now sends it with the right audience and checks another audience separately. With the patch and the corrected case, all nine pass. The lab also found Envoy's 32 KiB default buffer refusing request bodies far below the processor's 4 MiB limit (F58, fixed); [security-experiments-20261215](operate-closure/evidence/security-experiments-20261215/) has the measurements.

[provenance.md](provenance.md) gives the source of every file. [compatibility-matrix.md](compatibility-matrix.md) gives every pinned version.

## Checks and tools

| Check | Tool and version | What it proves | What it does not |
| --- | --- | --- | --- |
| YAML lint and parse | yamllint 1.37.1 | Every YAML file parses; consistent indentation; no duplicate keys | Semantics |
| Shell scripts | shellcheck 0.11.0, `bash -n` | Syntax and common shell mistakes in `scripts/*.sh` | Behaviour |
| Shell blocks in Markdown | `scripts/check_markdown_shell.py` with shellcheck 0.11.0, `bash -n` | Every `bash` block in the docs parses and lints | That the commands work |
| Markdown lint | markdownlint-cli2 0.24.2 (markdownlint 0.42.2) | Consistent Markdown | Prose quality |
| Relative links and anchors | `scripts/check_links.py` | Every relative link resolves; every `#anchor` matches a heading | Links that only exist on github.com after publication (reported as deferred) |
| External links | lychee 0.24.2 | Every external URL answers | Content behind the URL |
| Kubernetes manifests | kubeconform 0.8.0, `-strict`, schemas generated by `scripts/fetch-schemas.sh` from the pinned CRDs with kubeconform's `openapi2jsonschema.py` v0.8.0 | Every resource matches its CRD's OpenAPI schema; unknown fields are rejected; a missing schema is an error, never skipped | CEL rules (`x-kubernetes-validations`), admission webhooks, controller behaviour, free-form fields |
| Negative fixtures | kubeconform, as above | Six deliberately wrong resources in `tests/fixtures/invalid/` are rejected, so the schema check is not vacuous | |
| Known gaps | kubeconform, as above | `tests/fixtures/known-gaps/` still passes, keeping the documented gap visible | |
| Derived experimental file | `diff` against llm-d-router v1.0.0 `deploy/config/pd-epp-config.yaml`, downloaded with a recorded SHA-256 | The file equals upstream except `nonCachedTokens` | That the configuration works |
| Benchmark configs | inference-perf 0.7.1 `read_config` (strict pydantic models) | Every configuration loads exactly as the CLI would load it; a misspelled key is rejected (probe) | Load generation, the server |
| PromQL | promtool 3.16.0 `check rules` | Every query in `benchmarks/queries/` and every KEDA trigger query parses | Metric names, results |
| Content | `scripts/check_static_content.py` | Result templates hold no numbers; embedded `--kv-transfer-config` JSON parses; each P/D role carries exactly one such flag and no `kvCacheOffloading`; no manifest sets the HPA behavior block KServe v0.21.0 rejects; every load sweep states `num_requests`; every JSON file parses | vLLM's interpretation of the JSON |
| KServe render and envtest (maintainer only) | [tests/kserve-v0.21.0](../tests/kserve-v0.21.0/README.md): KServe v0.21.0, go 1.26.8, envtest Kubernetes 1.36.2 | The connector flag each role's launch script passes to vLLM; admission of the Part 7 manifest, CEL and webhooks included; what the controller does when Part 7 replaces Part 6 | Pods, vLLM, NIXL, KEDA, the gateway; not in CI |
| Unit tests | Python `unittest` | `compute_effects.py` arithmetic and input checks | |
| Workflows | actionlint 1.7.12 | The CI workflow is valid | |
| Secret scan | gitleaks 8.30.1, git history and working tree | No known secret patterns | Secrets in unusual formats |
| Series match (maintainer only) | `scripts/check_against_series.py` | Every "as published" file matches its article block at the series revision | Needs the blog's private source; not in CI |

## Schemas used

| CRD | Version | Source |
| --- | --- | --- |
| `llminferenceservices.serving.kserve.io` | v1alpha2 (and v1alpha1) | KServe v0.21.0 release asset `helm-chart-kserve-llmisvc-crd-v0.21.0.tgz` |
| `gateways.gateway.networking.k8s.io` | v1 | Gateway API v1.5.1 `standard-install.yaml` |
| `inferenceobjectives.llm-d.ai` | v1alpha2 | llm-d router v0.10.0 `manifests.yaml` |
| `servicemonitors.monitoring.coreos.com` | v1 | kube-prometheus-stack 94.2.2 `crd-servicemonitors.yaml` (Prometheus Operator v0.95.2) |

Each download is checked against a SHA-256 recorded in `scripts/fetch-schemas.sh`.

## Missing validations

- **CEL rules and webhooks, in CI.** kubeconform does not evaluate `x-kubernetes-validations`, and CI runs no KServe controller or webhook. The Part 6 cell D and Part 7 manifests were admitted by KServe v0.21.0's CRDs and webhooks in envtest on 2 December 2026; the other manifests were not. That run found that the API server rejects the v0.1.0 Part 7 manifest, although CI had passed it. The known-gap fixture `llmisvc-hpa-behavior-cel.yaml` keeps that gap visible.
- **Endpoint Picker configurations.** llm-d publishes no schema for `EndpointPickerConfig`, so the inline policy in the scheduler variant and the experimental router v1.0.0 file are only parsed.
- **Inference Extension.** No file here defines an `InferencePool`; KServe creates it. No Inference Extension schema is used.
- **KEDA.** No file here defines a `ScaledObject`; KServe creates them. KEDA fields are checked only where KServe's CRD embeds their schema (`advanced`, `fallback`), and no manifest here sets either. Trigger `metadata` is a free-form string map; its PromQL is parsed by promtool, nothing else.
- **vLLM flags.** `VLLM_ADDITIONAL_ARGS` is a string. Only the embedded JSON is parsed; vLLM's argument parser has not run.
- **Commands.** No gcloud, Helm, kubectl or OpenRL command has been executed.

## Last local run

The corrections of 2 December 2026 were checked again with `scripts/validate.sh` and the same tool versions, except that lychee and promtool ran only in CI. `scripts/check_against_series.py` compared the 11 "as published" files with blog commit `848834a5bf3a842c0bdafd1e832c8b617b780085`: 0 mismatches. The full run below is the one for v0.1.0.

Run on 1 December 2026 on macOS (Apple silicon), on the tree released as v0.1.0, with no cloud account and no cluster. Tool versions: yamllint 1.37.1, shellcheck 0.11.0, markdownlint-cli2 0.24.2 (through `npx`), kubeconform 0.8.0, inference-perf 0.7.1 in a Python 3.12 virtual environment, promtool 3.16.0, actionlint 1.7.12, gitleaks 8.30.1.

Commands:

```bash
rm -rf .schemas .schemas-src
PROMTOOL=/path/to/promtool \
INFERENCE_PERF_PYTHON=/path/to/venv-with-inference-perf/bin/python \
  scripts/validate.sh
python3 scripts/check_against_series.py /path/to/blog-checkout 6807b4c1aa64bcced71316c5fad2194e5b67ac38
```

Results:

| Check | Result |
| --- | --- |
| YAML lint and parse | Pass |
| Shell scripts | Pass |
| Shell blocks in Markdown | Pass: 51 blocks, 0 problems |
| Markdown lint | Pass: 21 files, 0 issues |
| Relative links and anchors | Pass: 154 links, 0 problems. The issue-form links became absolute URLs at publication; lychee checks them in CI. |
| External links | **Not run with lychee locally**: running the downloaded lychee binary was blocked by the local agent's permission policy. A standard-library script fetched all 45 external URLs instead: 44 returned 200. The 45th, a Red Hat Developer article, returns 403 to automated clients; it loads in a browser (checked on 1 December 2026) and is excluded in `lychee.toml` with that reason. CI runs lychee 0.24.2. |
| Kubernetes manifests | Pass: 12 resources in 10 files valid, 0 invalid, 0 errors, 0 skipped. All 5 schema downloads matched their recorded SHA-256. The experimental `EndpointPickerConfig` file was excluded by kind, as listed above. |
| Negative fixtures | Pass: all 6 rejected |
| Known gaps | Pass: the inline policy typo is still accepted, as documented |
| Derived experimental file | Pass: equal to upstream except `nonCachedTokens` |
| Benchmark configs | Pass: 4 configs, 0 failures; the strictness probe rejected a misspelled key |
| PromQL | Pass: 5 queries (3 in `benchmarks/queries/`, 2 KEDA triggers) |
| Content | Pass: templates empty, 2 embedded `--kv-transfer-config` values parse, 0 problems |
| Unit tests | Pass: 4 tests |
| Workflows | Pass |
| Secret scan | Pass: no leaks in the git history or the working tree |
| Series match | Pass: 11 files compared, 0 mismatches |

CI repeats every check on GitHub's `ubuntu-24.04` runner once the repository is published, including lychee.
