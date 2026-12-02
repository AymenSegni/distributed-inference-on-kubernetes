# Validation status

What has been checked for each artifact, by which tool, against which version, and what has not been checked. Nothing in this repository has run on a Kubernetes cluster or a GPU, so no artifact is runtime-validated. A passing CI run means the files are well formed for the pinned versions. It does not mean they serve a request.

Two manifests have been run through KServe v0.21.0's admission and controller in envtest, which is an API server without nodes. That is marked where it applies, and it is not runtime validation.

## Statuses

| Status | Meaning |
| --- | --- |
| Documentation-derived | Extracted or adapted from an article or an upstream source; not machine-checked beyond parsing |
| Static-validated | Parsed and checked by the named tooling against the pinned versions and schemas |
| Runtime-validated | Executed in a documented environment, with evidence. **No artifact has this status.** |
| Experimental / untested | Proposed or incomplete; not claimed to work end to end |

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
| `operations/failure-modes.md`, exercise steps and the `block-nixl` NetworkPolicy | Composed | Experimental / untested | `bash -n`, shellcheck; the policy's labels compared with the Deployments KServe's controller generates in envtest | Never run; no policy has been applied; enforcement is a property of your cluster |
| `tests/kserve-v0.21.0/*_test.go` | Composed | Run on 2 December 2026, see its README | KServe v0.21.0's test suite, envtest Kubernetes 1.36.2 | Not in CI. Shows what KServe's code does with these files, not that they serve |
| `post-training/README.md`, OpenRL quickstart | Derived | Documentation-derived | `bash -n`, shellcheck; the v0.0.9 bundle's checksum checked against the release's `checksums.sha256` | Never run; needs a DRA-enabled cluster |
| `post-training/adapter-handoff-design.md` | Derived | Experimental / untested | markdownlint, links | A design; step 3 has no documented procedure |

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
