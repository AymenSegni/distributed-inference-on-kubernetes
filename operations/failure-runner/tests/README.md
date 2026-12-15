# failure-runner tests

> **Provenance.** Form: composed for DI-OPERATE-01 (M4, M5). Validation status: 200 tests, all passing offline with `scripts/test-failure-runner.sh` on 14 December 2026. These tests are static validation only; they are not cluster evidence.

Entry point: `scripts/test-failure-runner.sh` from the repository root, or `uv run --locked pytest` in `operations/failure-runner/`. Dependencies: the locked uv environment, plus `bash` and `jq` for the legacy reproductions. Cost: none. Cleanup: nothing to clean; pytest writes only to its temporary directories.

Every test runs offline. An autouse fixture fails any test that opens a connection to anything but the loopback address. `fakes.py` provides a time-driven fake cluster, a fake load generator and a fake Prometheus transport. Whole exercise lifecycles run in simulated time against them.

| File | Covers |
| --- | --- |
| `test_lifecycle.py` | Event order, evidence layout, verdicts and exit codes, and the 7.5 regression fixtures: failed assertion, failed baseline, masked proof, failure during observation, early load exit, failed restoration, bounded timeout, mismatched sandbox, interrupted run, repeated cleanup |
| `test_adapters.py` | Normal and failing paths of the leader-loss, Prometheus, stream and drain adapters; no request on the victim |
| `test_sse.py`, `test_prometheus.py` | Stream classification (abort with `[DONE]`, error then malformed data, empty output, partial frames) and typed metric readings (valid zero against missing data) |
| `test_analysis.py`, `test_units.py`, `test_load.py` | Populations, baseline, recovery, budget; sandbox guard, typed operations, env file, evidence, compensations, composition capture; the real HTTP client against a loopback server |
| `test_aggregate.py` | Missing, duplicate, stale and mismatched results; empty plan; summary CSV; contract checks; CLI |
| `test_legacy.py` | Runs Part 11's published `run-exercise.sh` and `stream_outcomes.py` against stubs and asserts their defects, next to the runner's behavior |

`legacy/` holds the two published Part 11 blocks byte for byte under a provenance header. Their extensions (`.sh.published`, `.py.published`) keep linters and pytest from treating them as live code. Never run them against a cluster.
