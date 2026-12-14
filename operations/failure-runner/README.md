# failure-runner

> **Provenance.** Form: composed for DI-OPERATE-01 (work packages M4 and M5). It replaces the `run-exercise.sh` harness and `stream_outcomes.py` client published in Part 11, whose defects are reproduced in [tests/test_legacy.py](tests/test_legacy.py). Validation status: **static-validated**: 200 offline unit, fixture and lifecycle tests pass (`scripts/test-failure-runner.sh`). Nothing has run against a cluster yet, so no exercise result exists and nothing here is integration-validated.

The runner turns each row of [operations/failure-contract.yaml](../failure-contract.yaml) into an executable exercise. It drives load, injects one fault, proves the fault from independent evidence, observes, restores, measures recovery and cleans up. Every attempt writes a result record that validates against [schemas/evidence-result.schema.json](../../schemas/evidence-result.schema.json), whether it passed, failed, errored or was interrupted.

## Entry point

From the repository root:

```bash
fr() { uv run --project operations/failure-runner --locked failure-runner "$@"; }
fr plan --composition B1 --tier cpu
fr run --composition B1 --tier cpu \
  --environment di-operate-cpu --env-file "${LAB_DIR}/lab.env" \
  --allowlist "${LAB_DIR}/sandbox-allowlist.yaml" --exercise picker-unavailable
fr summarize --run-dir "results/${RUN_ID}"
fr aggregate --composition B1 --tier cpu --run-dir "results/${RUN_ID}"
```

`run` prints the run ID and writes under `--results-dir` (default `results/`, git-ignored). `scripts/test-failure-runner.sh` runs every offline test.

| Command | Touches a cluster | What it does |
| --- | --- | --- |
| `plan` | No | Lists the exercises a composition and tier require, with their status. Exercises without an adapter are marked to produce `NOT_RUN` (required) or `SKIPPED` (optional). |
| `run` | Yes, after authorization | Runs exercises one after another and writes `results/<run-id>/<composition>/<exercise>/`. |
| `summarize` | No | Writes `summary.csv` into the run directory, once. |
| `aggregate` | No | Gate decision: exactly one valid, fresh PASS per required exercise. |
| `restore` | Yes, after authorization | Replays compensations that an interrupted run registered but never verified. |
| `validate-contract` | No | Checks the contract against its schema and cross-references. |

`run` refuses the `gpu` tier. GPU exercises are owner-approved procedures in [operations/gpu-qualification/](../gpu-qualification/README.md). It also refuses B2, which has no lock file.

## Verdicts and exit codes

| Verdict | Meaning | `run` exit |
| --- | --- | ---: |
| PASS | Every declared assertion passed and cleanup was verified | 0 |
| FAIL | Valid evidence violates the contract | 1 |
| ERROR | Environment, authorization, query, proof or cleanup error | 2 |
| INCONCLUSIVE | Baseline not qualified, fault not proven or not held, too few samples | 3 |
| SKIPPED | Optional exercise not run, with a reason | 4 |
| NOT_RUN | Required exercise without an adapter or with an absent prerequisite | 5 |

With several exercises, `run` exits with the worst code in the order ERROR, FAIL, NOT_RUN, INCONCLUSIVE. A failed cleanup makes the result ERROR even when every assertion passed, and the reason keeps the original assertion failure. An exercise that evaluates no assertion cannot pass.

`aggregate` exits 0 (PASS), 1 (a required FAIL), 2 (invalid, duplicate, mismatched or errored records, or an empty plan) or 3 (hold: missing, stale, NOT_RUN, INCONCLUSIVE or SKIPPED). A record is stale when it is older than `--max-age-hours`, or when its composition lock hash or contract hash differs from the current files.

## The lab interface

The runner never trusts the kubeconfig context name on its own. Before the first action, and again before every mutation, it reads two values from the live cluster: the ConfigMap `di-operate-sandbox` in `kube-system` (`disposable: "true"` and a `cluster-id`) and the UID of the `kube-system` Namespace. It compares both with an allowlist kept outside the repository. A missing, invalid or expired allowlist, a different cluster, or a namespace not listed means the run is refused before any mutation. The allowlist format is [schemas/sandbox-allowlist.schema.json](../../schemas/sandbox-allowlist.schema.json):

```yaml
schema_version: 1
sandboxes:
  - name: di-operate-cpu                 # the --environment argument
    cluster_id: 00000000-0000-4000-8000-000000000000   # data.cluster-id of the ConfigMap
    kube_system_uid: 00000000-0000-4000-8000-000000000000
    context: kind-di-operate-cpu
    environment_kind: kind-cpu           # or gpu-lab; production is not accepted
    permitted_namespaces: [support, monitoring]
    expires_at: "2026-12-31T00:00:00Z"   # optional
```

`monitoring` is needed only by `prometheus-unavailable`, which patches the Prometheus resource. `kube-system` can never be listed.

The lab's environment file is plain `KEY=VALUE` lines. The runner parses it and never sources it. For `kind-cpu` the URLs must point at a loopback address.

| Key | Example |
| --- | --- |
| `KUBE_CONTEXT` | `kind-di-operate-cpu` (must equal the allowlist entry) |
| `NAMESPACE`, `LLMISVC_NAME`, `MODEL_NAME` | `support`, `support-assistant`, `support-assistant` |
| `GATEWAY_URL`, `INFERENCE_PATH` | `http://127.0.0.1:18080`, `/support/support-assistant/v1/chat/completions` |
| `PROMETHEUS_URL` (optional) | `http://127.0.0.1:19090`; it must survive the Prometheus Pod being replaced |
| `PICKER_SERVICE` (optional) | must equal the InferencePool's `spec.endpointPickerRef.name` |
| `CAPTURE_NAMESPACES` (optional) | namespaces whose Pod images are recorded |
| `AUTH_TOKEN_FILE` (optional) | a file holding a synthetic test tenant's bearer token, read at run time, never stored |

Two adapters need the simulator container to set `POD_NAME` from the downward API, so responses carry `x-inference-pod`. KServe v0.21.0's own fixtures do not set it.

## What a run records

Each exercise writes into `results/<run-id>/<composition-id>/<exercise-id>/`. The directory must not exist yet: a second write is an error, files are created exclusively, and the files become read-only at the end. `MANIFEST.sha256` and the record's `artifacts` list every file with its hash.

| File | Content |
| --- | --- |
| `result.json` | The record, validated against the result schema before it is written |
| `events.jsonl` | Lifecycle events with UTC and monotonic times, appended live |
| `environment.json` | Effective images and image IDs, node and zone placement, Kubernetes version, tool versions, contract, lock, adapter and runner hashes, digest conformance against the lock |
| `original-state.json`, `load-config.json` | What the fault will change, and the load profile |
| `baseline.json` | Baseline statistics and qualification |
| `injection-proof.json`, `restoration-proof.json` | Independent proof that the fault held and that it was cleared |
| `observations.jsonl` | Samples taken during the fault and the recovery |
| `requests.jsonl` | One row per request: submission, headers, first data and finish times, HTTP status, serving pod, terminal class. No prompt or generated text. |
| `populations.json` | Requests grouped by actual time: before, crossing the injection, unconfirmed, during the fault, during restoration, after |
| `timings.json`, `budget.json` | Measured durations kept apart from the RTO target; the latency-inclusive lab error budget |
| `compensations.jsonl`, `cleanup.json` | Each compensation as registered (before the mutation) and its outcome |

Event order: `environment_verified`, `state_captured`, `load_ready`, `baseline_qualified`, `injection_started`, `fault_confirmed`, `observation_started`, `observation_finished`, `restore_started`, `fault_cleared`, `service_recovered`, `load_finished`, then `cleanup_verified` or `cleanup_failed`. Any error adds an `error` event. The first error stays the primary one.

## Rules the analysis applies

- **Membership.** A request belongs to the window it was submitted in. Streams that cross a boundary keep their submission window and list the boundaries they crossed.
- **In bound.** A stream that ended successfully, with time to first data and total time within the profile's functional bounds. Those bounds fit the simulator. They are not Part 5's TTFT and TPOT SLO, which only a GPU run can test.
- **Baseline.** A minimum number of finished requests, an in-bound ratio and goodput above zero. A failed baseline stops the exercise before injection and yields INCONCLUSIVE.
- **Recovery.** Consecutive windows starting at `fault_cleared`, each with enough samples, the in-bound ratio and a share of baseline goodput, starting before the deadline. A window with censored requests or too few samples is insufficient, never passing.
- **Percentiles.** p99 is nearest-rank and reported with its sample count.
- **Metrics.** The Prometheus client returns a typed status (OK, EMPTY, HTTP_ERROR, API_ERROR, TRANSPORT_ERROR, TIMEOUT, MALFORMED, NONFINITE, STALE, UNEXPECTED_CARDINALITY, WRONG_RESULT_TYPE). A value exists only for OK. Callers state what an absent series means; it never becomes zero.
- **Streams.** Success requires exactly one `[DONE]`, a `finish_reason` of `stop`, `length` or (if the workload allows it) `tool_calls` for every expected choice, and non-empty output. Aborted, error, incomplete, truncated, empty and malformed streams are separate classes, and the first error is kept when malformed data follows it.

## Summary CSV and migration

`summary.csv` is version 2 of the failure record. It is derived from the result records, never edited by hand, and lives inside the uploaded run directory.

| Earlier column | Version 2 |
| --- | --- |
| `failure` (v1, `benchmarks/results-template/failure-exercises.csv`), `exercise` (Part 11) | `exercise_id`, a contract ID |
| `date_run`, `date`, `injected_at` | `started_at`, `injection_started_at`, `fault_confirmed_at` |
| `environment`, `tier`, `configuration`, `stack` | `environment_kind`, `validation_scope`, `composition_id`, `composition_sha256`, `effective_images` (read at run time, not typed in) |
| `client_errors`, `failures_during`, `failures_after` | `requests_total`, `requests_failed`; per-population counts are in `populations.json` |
| `recovery_time_s`, `recovery_s`, `rto_s` | `restoration_s`, `recovery_from_reference_s`, `recovery_reference`, `rto_target_s` |
| `matches_documented_behaviour`, `matches_contract` | `status` (PASS, FAIL, ERROR, INCONCLUSIVE, SKIPPED, NOT_RUN), `assertions_failed` |
| `what_happened` | `status_reason` and the evidence directory |
| `budget_spent` | `budget_spent` (latency-inclusive) |

The version 1 template has no recorded rows, so nothing needs converting.

## Safety and residual risk

Adapters cannot run commands. They mutate only through typed operations (scale, merge patch, delete, create from a snapshot) on a fixed set of resource types. Each mutation must follow a registered compensation, or the runner refuses it. SIGINT and SIGTERM stop the run at the next wait. The compensations still run within their bounded timeouts, and the record is written. A second signal shortens the waits but does not skip the attempts.

SIGKILL or the loss of the runner's host leaves the fault in place: the picker at zero replicas, or Prometheus at zero. The compensation ledger is written before each mutation, so `failure-runner restore --evidence-dir ...` can replay it. Deleting the disposable cluster also removes the fault. No CPU adapter uses a fault that outlives the runner by itself, such as a stopped process.

## Dependencies, cost and cleanup

Python 3.12 and uv 0.9.16. Runtime: PyYAML 6.0.4, jsonschema 4.26.0 and its pinned dependencies. Tests: pytest 9.2.0. The full transitive set with hashes is in `uv.lock`. A run also needs `kubectl` on the PATH. The legacy reproductions need `bash` and `jq`.

Running the tests costs nothing and needs no network once uv has the packages cached. A CPU run uses only the disposable kind cluster. To clean up, delete `.venv/` and any `results/` directory you created (both are git-ignored), and delete the lab cluster with its own cleanup script.
