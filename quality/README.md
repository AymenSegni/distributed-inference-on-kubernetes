# Evaluation and the fail-closed promotion gate (Part 15)

Schemas for datasets, evaluation records, judge calibration and adapter provenance; paired non-inferiority statistics; and the promotion gate that replaces Part 15's `quality/gate.py`. Findings F06, F20 (gate side), F25 to F28, and the evaluation side of F02, F03 and F24.

Provenance: composed for DI-OPERATE-01 (M9). Validation status: static-validated by the unit tests in [tests/](tests/). No evaluation has been run: every score, rate, latency and cost in the examples and fixtures is a synthetic test input, not a measurement.

## Entry point

```bash
scripts/test-quality.sh                           # every offline test (from the repository root)
uv run --directory quality --frozen --python 3.12 python -m qgate gate tests/fixtures/gate/base.passing-candidate.json
uv run --directory quality --frozen --python 3.12 python tests/gate_fixtures.py /tmp/gate-inputs   # every regression case as a full input
```

`qgate gate` reads one JSON input ([schema](../schemas/quality-gate-input.schema.json)) and writes a decision ([schema](../schemas/quality-gate-decision.schema.json)):

| Decision | Exit | Evidence status | Meaning |
| --- | --- | --- | --- |
| PROMOTE_ELIGIBLE | 0 | PASS | Every required check passed. Nothing is promoted: the decision lists the roles that must approve |
| REJECT | 1 | FAIL | A confirmed failure, reported even when other evidence is missing |
| HOLD | 2 | INCONCLUSIVE | Evidence missing, insufficient, stale, for another composition, or inconclusive |
| HOLD | 3 | ERROR | The input is malformed, non-finite, inconsistent or of an unknown schema version, or the runner failed |

Part 15's script exited 1 on any crash, which it defined as "roll back". Here a crash is caught and exits 3. Argo's Job provider treats every nonzero exit as failure, so read the decision file to tell a hold from a reject. `--registry compositions/registry.yaml` also checks each arm's `composition_sha256` against its lock file, and B2 can never be claimed.

## What the gate checks

| Group | Checks |
| --- | --- |
| Quality | Release-test split with no selection reuse; no new canary failure and enough canary cases; judge calibration (approved location for the data, Wilson lower bound of agreement overall and per critical slice); missing pairs under the policy limit and never imputed; paired non-inferiority overall and on every critical slice, each with its own margin and minimum task count |
| Latency | Same percentile method; minimum requests; per metric, the absolute SLO and the relative limit; optional metrics only with a predeclared reason; a zero baseline holds |
| Goodput | Positive baseline request goodput; candidate at least the baseline times the policy ratio; submitted attainment; replay at production rate or above; quality-adjusted goodput reported separately |
| Errors | Absolute error-rate limit and an absolute increase limit (defined for a zero baseline); length and abort finish-reason shares; preemptions per 1,000 requests; unfinished requests; SSE terminal semantics |
| Cost | Both [cost reports](../schemas/cost-report.schema.json) COMPLETE; same currency and window length; defined cost per good request; candidate within the cost margin, using intervals |
| Prerequisites | For each required check, a PASS evidence record for the candidate's exact lock hash, at or above the required scope, no older than the limit |

## Statistics

[qgate/stats.py](qgate/stats.py) holds two predeclared methods. For one binary outcome per task, the interval for the difference of paired proportions inverts Tango's score test (Tango 1998; the form in R `PropCIs::scoreci.mp`). It stays inside [-1, 1] and never collapses on identical samples: with no discordant pair among n its bounds are plus or minus z^2 / (n + z^2). Part 15's Wald interval has zero width there and promotes five identical pairs. For rubric scores or repeated attempts, a task-level cluster bootstrap with a recorded seed; tasks, not attempts, are the independent units, and zero observed variance holds. The tests check the closed form, the restricted maximum likelihood against an independent numerical maximisation, symmetry and a seeded coverage simulation.

## Datasets, records, judges and adapters

- [examples/datasets/](examples/datasets/): a synthetic golden set and its manifest. Each item names its evaluation type (`exact_match`, `rubric`, `structured_output`, `tool_execution`, `refusal`); nothing is inferred from a string target. `qgate dataset` rejects task or session leakage between splits, a changed items file, slices without an owner, non-synthetic items in this repository, and a release-test split used for checkpoint, prompt, threshold or stopping decisions.
- [examples/eval-record.yaml](examples/eval-record.yaml): the corrected run record with a nested `paired_comparison`. Part 15's block is kept in [tests/regression/](tests/regression/) because it is not valid YAML.
- [examples/judge-calibration.example.yaml](examples/judge-calibration.example.yaml): agreement by slice, grader errors, inconclusive handling and the judge's location. A different model family is recorded, not treated as independence.
- [examples/adapter-provenance.example.yaml](examples/adapter-provenance.example.yaml): binds file digests to the base revision, tokenizer, training and reward configuration, datasets, signer, evaluation and promotion. `qgate provenance` detects files changed, added or removed after the record, a base revision that differs from the composition lock, and promotion without the gate decision, both verification runs, an approver, approved datasets, a paired evaluation on the served precision, or qualification evidence for an `InferenceModelRewrite` rollout. Signature verification belongs to the artifact verifier in `security/`.

The isolated evaluation environment is in [manifests/15-quality/](../manifests/15-quality/).

## Dependencies and pins

Python 3.12 through uv: `jsonschema==4.25.1`, `PyYAML==6.0.2`, `pytest==8.4.2`; transitive pins in [uv.lock](uv.lock).

## Cost and cleanup

None offline. `uv` creates `.venv/` here (gitignored).
