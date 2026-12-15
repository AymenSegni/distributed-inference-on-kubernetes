# Cost worksheet calculator (Part 13)

A versioned cost worksheet and the calculator that applies it: the billed total for one accounting window and currency, the idle line, a tenant ledger that conserves the fleet total, interruption overhead against a counterfactual, and cost per good request. It corrects Part 13's worksheet and Spot formula (findings F17, F18, F20, F21 and the cost side of F36).

Provenance: composed for DI-OPERATE-01 (M7). Validation status: static-validated by the unit tests in [tests/](tests/). It has never read a real billing export. Every example is synthetic, in `XTS`, the ISO 4217 code reserved for testing; none is a price or a measurement.

## Entry point

```bash
uv run --directory benchmarks/finops --frozen --python 3.12 python -m finops_calc calculate examples/synthetic-complete.input.json
uv run --directory benchmarks/finops --frozen --python 3.12 python -m finops_calc capacity \
  --capacity examples/prometheus/capacity.json --idle examples/prometheus/idle.json \
  --not-serving examples/prometheus/not-serving.json --coverage examples/prometheus/coverage.json \
  --disclosures examples/prometheus/disclosures.json
```

`calculate` exits 0 when the report is COMPLETE, 3 when it is INCOMPLETE (some value is undefined, unreconciled or provisional) and 1 when the input is rejected or the ledger does not conserve. `--evidence-out` also writes a record in the common format of [schemas/evidence-result.schema.json](../../schemas/evidence-result.schema.json). `capacity` turns saved Prometheus instant-query responses into the worksheet's `capacity_estimate` block: an empty vector, an API error, a non-finite sample or several series make it `unknown`, never zero.

All offline tests, including the promtool rule tests in [../queries/](../queries/), run with `scripts/test-finops.sh` from the repository root.

## Files

| Path | What it is |
| --- | --- |
| [worksheet/cost-worksheet.v1.yaml](worksheet/cost-worksheet.v1.yaml) | The worksheet for people: every input, with the formulas the calculator applies |
| [finops_calc/calculator.py](finops_calc/calculator.py) | The calculator |
| [finops_calc/prom_result.py](finops_calc/prom_result.py) | Typed reading of Prometheus responses: value, missing, error, invalid |
| [../../schemas/cost-input.schema.json](../../schemas/cost-input.schema.json), [../../schemas/cost-report.schema.json](../../schemas/cost-report.schema.json) | Input and output schemas; the promotion gate in `quality/` reads the report |
| [examples/](examples/) | Synthetic worked examples with their committed reports |

## What the model does differently from Part 13

- **Billed total, not capacity.** The total is the sum of billing lines. `support:gpu_billed` is an operational estimate that is reconciled against billed GPU-hours within a declared tolerance; an unknown or unreconciled estimate makes the report INCOMPLETE.
- **No double counting of Spot replacement.** Part 13 adds `P_gpu x T_replace` to a GPU-hour total that already contains the replacement node's billed time. Here interruption overhead is the billed total minus a comparable counterfactual's, with retries added only when they were billed elsewhere. Replacement GPU-hours are reported as already included. Lost work (`failed requests x cost per good request`) is a labeled opportunity approximation and never enters a total.
- **Joint success from paired evidence.** Good requests come from a paired census, a paired random sample (Wilson interval), or `P(L) x P(Q|L)` with quality graded on latency-good requests. Independently measured rates give only the Frechet bounds `max(0, a + b - 1)` to `min(a, b)`; their product is shown as an assumption, never as the value.
- **Undefined is null.** Zero good requests, zero submitted requests or missing evidence leave cost per good request undefined, never zero and never a division error.
- **A conserved ledger.** `fleet_total = sum(tenant allocated) + shared_unallocated` holds exactly at the currency's minor unit. Lines must carry no more decimals than the minor unit; the weighted split uses largest-remainder rounding, so no cent is created or lost. Idle cost (idle GPU-hours at the effective billed GPU-hour rate) and shared lines stay in `shared_unallocated`. Unverified tenant attribution marks the ledger provisional.
- **Active and fully loaded cost are separate.** Tenants get active allocated cost per good request; the fleet gets fully loaded cost per good request. Cached input may be weighted low, not free: a zero weight raises a warning.

## Dependencies and pins

Python 3.12 through uv, with `jsonschema==4.25.1`, `PyYAML==6.0.2` and, for tests, `pytest==8.4.2`. Transitive pins are in [uv.lock](uv.lock).

## Cost and cleanup

None: the calculator and its tests run locally and create nothing. `uv` creates `.venv/` here (gitignored); delete it to clean up.
