# release-gate: evidence-driven release qualification

Part 12 makes Part 11's tests a release gate. This tool is that gate, per spec 9.4: it reads evidence records in the common schema ([schemas/evidence-result.schema.json](../../schemas/evidence-result.schema.json)), the composition's lock file, the [release policy](../release-policy.yaml) and the [change classes](../change-classes.yaml), and answers PROMOTE_ELIGIBLE, REJECT or HOLD for one change. It deploys nothing, edits no route and approves nothing. In production a PROMOTE_ELIGIBLE answer still needs the approvers the change classes list.

```bash
# shellcheck disable=SC2164 # '|| exit' would close an interactive shell
cd operations/release-gate
uv sync --frozen
uv run release-gate check-policy
uv run release-gate evaluate --composition B1 \
  --lock ../../compositions/b1-operating-target.lock.yaml \
  --environment production --change-class in-place --change-class route-only \
  --evidence ../../results --output decision.json --record gate-record.json
```

## How it decides

For every check the policy requires (the union of `always` and each change class, for the composition and environment), a record counts only if it:

- parses and validates against the schema, and is consistent: a `gpu-validated` record must come from a `gpu-lab` or `production` environment, an `integration-validated` one from `kind-cpu` or better; no record may claim B2; `finished_at` is not in the future or before `started_at`;
- has a `run_id` no other file has (duplicates are all disregarded);
- names the composition and carries the SHA-256 of the exact lock file given;
- meets the check's minimum scope and allowed environment kinds, so a CPU simulator pass never satisfies a GPU requirement;
- is within the freshness window (by scope, or the check's own);
- lists current digests for the files it tested, and for every file the check binds (for example the route manifest for the route allowlist case).

Then: any eligible FAIL rejects (a later PASS does not hide it). Otherwise the latest eligible record decides: PASS satisfies, and SKIPPED, NOT_RUN, ERROR or INCONCLUSIVE hold. No eligible record holds, with the reasons (missing, composition-hash-mismatch, stale, insufficient-scope, invalid-record, duplicate-run-id, artifact-digest-mismatch, artifact-unbound). An unreadable file in the evidence holds, because it may be a required record. A composition the policy does not allow in the environment (B3 to production) and a non-promotable class (`webhook-rejected`) reject. An unknown class, composition or check, a lock that is not the composition's registered lock, or a policy that fails its schema is an error.

| Decision | Exit | `--record` status |
| --- | --- | --- |
| PROMOTE_ELIGIBLE | 0 | PASS |
| REJECT | 1 | FAIL |
| HOLD | 2 | INCONCLUSIVE |
| error | 3 | ERROR (never promotes) |

The decision document follows [schemas/release-decision.schema.json](../../schemas/release-decision.schema.json). The gate's own record (`check_kind: release`, `check_id: release-gate`, scope static-validated) is not a check the policy can require.

## Tests

`uv run pytest -q` (or `scripts/test-release.sh`): 42 tests. The scenarios in [tests/fixtures/scenarios](tests/fixtures/scenarios/) start from one synthetic passing record per required check, generated from the real policy and lock hash, then mutate them: qualified staging and production (multi-class), missing GPU evidence, a CPU pass for a GPU requirement, a GPU claim from the CPU lab, a mismatched lock hash, stale, duplicate, failed, a failure followed by a pass, latest SKIPPED, NOT_RUN, B3 to production, the webhook-rejected class, changed and unbound artifacts, an unreadable file, a B2 claim, a future timestamp, the candidate qualified in staging, and no evidence at all. One more test offers a CPU pass for every GPU check in the policy. Policy tests cover unknown checks and classes, GPU checks that admit a CPU lab, missing environments and duplicates; [tests/test_gitops.py](tests/test_gitops.py) checks `manifests/12-gitops`. Fixture records are synthetic and never evidence.

On 14 December 2026 no required evidence exists, so `evaluate` for B1 answers HOLD in every environment; `scripts/test-release.sh` asserts that.

Pins: Python 3.12, PyYAML 6.0.4, jsonschema 4.26.0, pytest 9.2.0, hatchling 1.33.0, the rest in `uv.lock`. Validation status: static-validated. Cost: none. Cleanup: delete `.venv`.

Check IDs: each check has one owner. The gateway-dependency faults (`tenant-processor-unavailable`, `tenant-processor-timeout`, `tenant-processor-malformed`, `rate-limiter-unavailable`) are failure exercises owned by [operations/failure-contract.yaml](../failure-contract.yaml); the security cases do not duplicate them.
