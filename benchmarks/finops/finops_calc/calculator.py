# Provenance: composed for DI-OPERATE-01 (M7, Part 13). Form: new artifact.
# Validation status: static-validated (benchmarks/finops/tests). Not run against a
# real billing export; every example input is synthetic.
"""Cost worksheet calculator for the support assistant.

Implements the corrected Part 13 cost model:

* one accounting window and one currency for every line, the request counts and
  any counterfactual (mismatches are rejected, not converted);
* the billed total is the sum of billed lines; Kubernetes GPU capacity is an
  operational estimate that is reconciled against billed GPU-hours, never used
  as the bill;
* interruption overhead is the billed total minus a comparable counterfactual
  billed total. Replacement GPU-hours are already inside the billed total and are
  reported, not added again. Lost work is a separately labeled opportunity
  approximation, never cash and never added to any total;
* jointly good requests (completed, met every latency SLO and passed quality, on
  the same request) come from paired records, a paired sample, or the
  conditional estimator P(L) x P(Q|L). Independently measured marginal rates only
  give Frechet bounds; their product is reported as an assumption, not a value;
* cost per good request is undefined (null) when the denominator is zero or
  evidence is missing;
* the tenant ledger conserves fleet_total = sum(tenant allocated) +
  shared_unallocated exactly at the currency's minor unit (largest-remainder
  rounding; see README).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_FLOOR, ROUND_HALF_EVEN, Context, Decimal, localcontext
from pathlib import Path
from typing import Any

import jsonschema

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_DIR = REPO_ROOT / "schemas"
INPUT_SCHEMA = SCHEMA_DIR / "cost-input.schema.json"
REPORT_SCHEMA = SCHEMA_DIR / "cost-report.schema.json"

Z_BY_CONFIDENCE = {
    Decimal("0.9"): 1.6448536269514722,
    Decimal("0.95"): 1.959963984540054,
    Decimal("0.99"): 2.5758293035489004,
}
RATIO_PLACES = Decimal("0.000001")
HOURS_PLACES = Decimal("0.0001")


class InputError(ValueError):
    """The input cannot be used; the report is INVALID."""


def _reject_constant(name: str) -> Any:
    raise InputError(f"non-finite number {name} is not allowed")


def load_input_text(text: str) -> tuple[dict, dict]:
    """Parse twice: floats for schema validation, Decimals for arithmetic."""
    try:
        as_float = json.loads(text, parse_constant=_reject_constant)
        as_decimal = json.loads(text, parse_float=Decimal, parse_int=Decimal, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise InputError(f"malformed JSON: {exc}") from exc
    return as_float, as_decimal


def _schema(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def schema_errors(instance: dict, schema_path: Path) -> list[str]:
    validator = jsonschema.Draft202012Validator(
        _schema(schema_path), format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
    )
    return sorted(
        f"{'/'.join(str(p) for p in error.absolute_path) or '<root>'}: {error.message}"
        for error in validator.iter_errors(instance)
    )


def fmt(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if value == 0:
        value = abs(value)
    return format(value, "f")


def value_block(status: str, value=None, lower=None, upper=None, method: str = "", notes=None) -> dict:
    if status in ("undefined", "bounds"):
        value = None
    return {
        "status": status,
        "value": fmt(value),
        "lower": fmt(lower),
        "upper": fmt(upper),
        "method": method,
        "notes": list(notes or []),
    }


def undefined(method: str, reason: str) -> dict:
    return value_block("undefined", method=method, notes=[reason])


def _parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _window_key(window: dict) -> tuple[datetime, datetime]:
    start, end = _parse_time(window["start"]), _parse_time(window["end"])
    if end <= start:
        raise InputError(f"window end {window['end']} is not after start {window['start']}")
    return start, end


def wilson(k: int, n: int, z: float) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion (n > 0)."""
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def _dec(x: float) -> Decimal:
    return Decimal(repr(x))


@dataclass
class Report:
    status: str = "COMPLETE"
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    incomplete_reasons: list[str] = field(default_factory=list)

    def incomplete(self, reason: str) -> None:
        self.incomplete_reasons.append(reason)


def _good_requests(counts: dict, label: str, rep: Report) -> dict:
    """Jointly good requests for one population, with its epistemic status."""
    submitted = int(counts["submitted"])
    evidence = counts.get("success_evidence")
    if evidence is None:
        rep.incomplete(f"{label}: no success evidence")
        return undefined("none", "no paired latency-and-quality evidence; good requests unknown")
    method = evidence["method"]
    if submitted == 0:
        rep.incomplete(f"{label}: zero submitted requests")
        return undefined(method, "zero submitted requests")
    if method == "paired-census":
        if int(evidence["records"]) != submitted:
            raise InputError(f"{label}: paired-census records ({evidence['records']}) must equal submitted ({submitted})")
        good = int(evidence["jointly_good"])
        if good > int(counts["completed"]):
            raise InputError(f"{label}: jointly_good exceeds completed")
        return value_block("exact", Decimal(good), Decimal(good), Decimal(good), method,
                           ["every submitted request has a paired latency and quality outcome"])
    if method == "paired-sample":
        n, k = int(evidence["sampled"]), int(evidence["jointly_good"])
        if k > n:
            raise InputError(f"{label}: jointly_good exceeds sampled")
        if n == 0:
            rep.incomplete(f"{label}: empty paired sample")
            return undefined(method, "paired sample is empty")
        z = Z_BY_CONFIDENCE[evidence["confidence_level"]]
        lo, hi = wilson(k, n, z)
        scale = Decimal(submitted)
        point = (scale * Decimal(k) / Decimal(n)).quantize(HOURS_PLACES)
        return value_block("estimate", point, (scale * _dec(lo)).quantize(HOURS_PLACES),
                           (scale * _dec(hi)).quantize(HOURS_PLACES), method,
                           [f"simple random sample of {n} submitted requests; Wilson interval at {evidence['confidence_level']}",
                            "failed and unfinished requests count as not good"])
    if method == "conditional":
        lg = int(evidence["latency_good"])
        n = int(evidence["quality_graded_of_latency_good"])
        k = int(evidence["quality_passed_of_latency_good"])
        if lg > int(counts["completed"]):
            raise InputError(f"{label}: latency_good exceeds completed")
        if k > n or n > lg:
            raise InputError(f"{label}: conditional counts inconsistent (passed <= graded <= latency_good required)")
        if lg == 0:
            return value_block("exact", Decimal(0), Decimal(0), Decimal(0), method,
                               ["no request met the latency SLO, so none is jointly good"])
        if n == 0:
            rep.incomplete(f"{label}: no quality grades among latency-good requests")
            return undefined(method, "P(Q|L) has no graded requests")
        z = Z_BY_CONFIDENCE[evidence["confidence_level"]]
        lo, hi = wilson(k, n, z)
        scale = Decimal(lg)
        point = (scale * Decimal(k) / Decimal(n)).quantize(HOURS_PLACES)
        return value_block("estimate", point, (scale * _dec(lo)).quantize(HOURS_PLACES),
                           (scale * _dec(hi)).quantize(HOURS_PLACES), method,
                           ["P(L and Q) = P(L) x P(Q|L): latency census times quality graded on latency-good requests",
                            f"Wilson interval on P(Q|L) at {evidence['confidence_level']}"])
    if method == "marginal-only":
        a, b = Decimal(evidence["latency_good_rate"]), Decimal(evidence["quality_pass_rate"])
        lower = max(Decimal(0), a + b - 1) * submitted
        upper = min(a, b) * submitted
        rep.incomplete(f"{label}: only marginal rates; joint success is bounded, not measured")
        return value_block("bounds", None, lower.quantize(HOURS_PLACES), upper.quantize(HOURS_PLACES), method,
                           ["Frechet bounds max(0, a + b - 1) <= P(L and Q) <= min(a, b) from independently measured rates",
                            f"the independence product a x b = {fmt((a * b).quantize(RATIO_PLACES))} assumes independence and is not reported as the value"])
    raise InputError(f"{label}: unknown success evidence method {method}")


def _check_counts(counts: dict, label: str) -> None:
    s, c, e, a = (int(counts[k]) for k in ("submitted", "completed", "errored", "aborted"))
    if c + e + a > s:
        raise InputError(f"{label}: completed + errored + aborted ({c + e + a}) exceeds submitted ({s})")


def _cost_per_good(cost: Decimal | None, good: dict, places: Decimal, method: str) -> dict:
    if cost is None:
        return undefined(method, "cost is undefined")
    status = good["status"]
    if status == "undefined":
        return undefined(method, "good requests are undefined: " + "; ".join(good["notes"]))
    lower_good = Decimal(good["lower"]) if good["lower"] is not None else None
    upper_good = Decimal(good["upper"]) if good["upper"] is not None else None
    if status == "exact":
        g = Decimal(good["value"])
        if g == 0:
            return undefined(method, "zero good requests: cost per good request is undefined, not zero")
        return value_block("exact", (cost / g).quantize(places), (cost / g).quantize(places), (cost / g).quantize(places), method)
    # estimate or bounds: an interval of cost / good
    lo = (cost / upper_good).quantize(places) if upper_good else None
    hi = (cost / lower_good).quantize(places) if lower_good else None
    notes = list(good["notes"])
    if hi is None:
        notes.append("the lower bound of good requests is zero, so the upper bound of cost per good request is unbounded")
    if status == "estimate":
        g = Decimal(good["value"])
        if g == 0:
            return value_block("bounds", None, lo, hi, method, notes + ["point estimate of good requests is zero"])
        return value_block("estimate", (cost / g).quantize(places), lo, hi, method, notes)
    return value_block("bounds", None, lo, hi, method, notes)


def _largest_remainder(total: Decimal, weights: dict[str, Decimal], quantum: Decimal) -> dict[str, Decimal]:
    """Split total (a multiple of quantum) by weights so the parts sum to total exactly."""
    weight_sum = sum(weights.values())
    units_total = int((total / quantum).to_integral_value())
    exact = {t: Decimal(units_total) * w / weight_sum for t, w in weights.items()}
    floors = {t: int(v.to_integral_value(rounding=ROUND_FLOOR)) for t, v in exact.items()}
    leftover = units_total - sum(floors.values())
    order = sorted(weights, key=lambda t: (-(exact[t] - floors[t]), t))
    for t in order[:leftover]:
        floors[t] += 1
    return {t: Decimal(units) * quantum for t, units in floors.items()}


def calculate(data: dict) -> dict:
    """Compute the cost report from Decimal-parsed, schema-valid input."""
    rep = Report()
    if data["composition_id"] == "B2":
        raise InputError("composition B2 is not instantiated (compositions/registry.yaml); no record may claim it")
    acct = data["accounting"]
    currency = acct["currency"]
    window = acct["window"]
    wkey = _window_key(window)
    minor = int(acct["policy"]["rounding"]["minor_units"])
    quantum = Decimal(1).scaleb(-minor)

    def mq(x: Decimal) -> Decimal:
        # Every input amount has at most `minor` decimals (checked below), so this
        # only normalises the representation; it never rounds a money value.
        return x.quantize(quantum)
    per_request_places = Decimal(1).scaleb(-(minor + 4))
    scope = set(acct["policy"]["scope"])

    # Billed lines: one currency, one window, declared scope, sign and precision.
    billed_total = Decimal(0)
    by_category: dict[str, Decimal] = {}
    gpu_amount, gpu_hours = Decimal(0), Decimal(0)
    tenant_shared_lines, shared_lines = Decimal(0), Decimal(0)
    direct: dict[str, Decimal] = {}
    seen_ids = set()
    for line in data["billed_lines"]:
        lid = line["id"]
        if lid in seen_ids:
            raise InputError(f"duplicate billed line id {lid}")
        seen_ids.add(lid)
        if line["currency"] != currency:
            raise InputError(f"line {lid}: currency {line['currency']} differs from accounting currency {currency}")
        if _window_key(line["window"]) != wkey:
            raise InputError(f"line {lid}: window differs from the accounting window")
        if line["category"] not in scope:
            raise InputError(f"line {lid}: category {line['category']} is outside the declared accounting scope")
        amount = line["amount"]
        if amount < 0 and line["category"] != "commitments_credits":
            raise InputError(f"line {lid}: negative amount is only allowed for commitments_credits")
        if amount.as_tuple().exponent < -minor:
            raise InputError(f"line {lid}: amount has more decimals than the currency's {minor} minor units")
        if data["data_origin"] == "synthetic" and line["source"] != "synthetic":
            raise InputError(f"line {lid}: a synthetic worksheet may only hold synthetic lines")
        billed_total += amount
        by_category[line["category"]] = by_category.get(line["category"], Decimal(0)) + amount
        if line["category"] == "gpu_compute" and line.get("unit") == "gpu-hour" and "quantity" in line:
            gpu_amount += amount
            gpu_hours += line["quantity"]
        if line["allocation"] == "tenant-shared":
            tenant_shared_lines += amount
        elif line["allocation"] == "shared-unallocated":
            shared_lines += amount
        else:
            direct[line["tenant_id"]] = direct.get(line["tenant_id"], Decimal(0)) + amount

    # Requests: same window, consistent counts.
    req = data["requests"]
    if _window_key(req["window"]) != wkey:
        raise InputError("request counts use a different window than the accounting window")
    _check_counts(req["fleet"], "fleet")
    for tenant, counts in req["tenants"].items():
        _check_counts(counts, f"tenant {tenant}")
    if req["tenants"]:
        for key in ("submitted", "completed", "errored", "aborted"):
            total = sum(int(c[key]) for c in req["tenants"].values())
            if total > int(req["fleet"][key]):
                raise InputError(f"tenant {key} counts sum to more than the fleet's")

    alloc = data["allocation"]
    tenant_ids = [t["tenant_id"] for t in alloc["tenants"]]
    if len(set(tenant_ids)) != len(tenant_ids):
        raise InputError("duplicate tenant_id in allocation")
    for t in list(req["tenants"]) + list(direct):
        if t not in tenant_ids:
            raise InputError(f"tenant {t} has requests or direct lines but no allocation entry")
    if alloc["weights"]["cached_input"] == 0:
        rep.warnings.append("cached_input weight is 0: this asserts cached input costs nothing, which Part 13 does not establish")

    # Reconciliation: operational capacity estimate against billed GPU-hours.
    cap = data.get("capacity_estimate")
    tolerance = (data.get("reconciliation") or {}).get("gpu_hours_tolerance_ratio")
    recon = {"status": "UNKNOWN", "billed_gpu_hours": fmt(gpu_hours) if gpu_hours else None,
             "estimated_gpu_hours": None, "difference_ratio": None, "note": ""}
    if cap is None:
        recon["note"] = "no capacity estimate supplied"
    elif cap["telemetry_state"] != "ok" or cap["gpu_hours_capacity"] is None:
        recon["note"] = "telemetry state unknown: the estimate cannot be compared"
    elif gpu_hours == 0:
        recon["note"] = "no billed line carries GPU-hour quantities"
    elif tolerance is None:
        recon["note"] = "no reconciliation tolerance declared"
    else:
        est = cap["gpu_hours_capacity"]
        diff = (abs(est - gpu_hours) / gpu_hours).quantize(RATIO_PLACES)
        recon.update(estimated_gpu_hours=fmt(est), difference_ratio=fmt(diff))
        if diff <= tolerance:
            recon.update(status="RECONCILED", note="capacity estimate within tolerance of billed GPU-hours")
        else:
            recon.update(status="NOT_RECONCILED",
                         note="capacity estimate differs from billed GPU-hours beyond tolerance; check unregistered nodes, window alignment and pool filters")
    if recon["status"] != "RECONCILED":
        rep.incomplete(f"reconciliation {recon['status']}: {recon['note']}")

    # Idle line: estimated idle GPU-hours at the effective billed GPU-hour rate.
    idle_amount = Decimal(0)
    if cap is not None and cap["telemetry_state"] == "ok" and cap["gpu_hours_idle"] is not None and gpu_hours > 0:
        idle_hours = cap["gpu_hours_idle"]
        if idle_hours > gpu_hours:
            raise InputError("idle GPU-hours exceed billed GPU-hours")
        with localcontext(Context(prec=34)):
            idle_amount = (gpu_amount * idle_hours / gpu_hours).quantize(quantum, rounding=ROUND_HALF_EVEN)
        idle_line = value_block("estimate", idle_amount, None, None,
                                "idle GPU-hours (telemetry estimate) x effective billed GPU-hour rate",
                                ["allocated to shared_unallocated, owned by whoever set the minReplicas floors"])
    else:
        idle_line = undefined("idle GPU-hours x effective billed GPU-hour rate",
                              "idle GPU-hours unknown or no billed GPU-hour quantities; idle is not separated")
        rep.incomplete("idle line undefined")
    if idle_amount > tenant_shared_lines:
        raise InputError("idle amount exceeds the tenant-shared lines it is carved from")

    # Ledger.
    allocatable = tenant_shared_lines - idle_amount
    weights = {}
    w = alloc["weights"]
    for t in alloc["tenants"]:
        tok = t["tokens"]
        weights[t["tenant_id"]] = (tok["uncached_input"] * w["uncached_input"]
                                   + tok["cached_input"] * w["cached_input"]
                                   + tok["output"] * w["output"])
    weight_sum = sum(weights.values(), Decimal(0))
    unattributed = Decimal(0)
    if weight_sum > 0:
        shares = _largest_remainder(allocatable, weights, quantum)
    else:
        shares = {t: Decimal(0) for t in weights}
        unattributed = allocatable
        if allocatable:
            rep.incomplete("no weighted usage to allocate by; tenant-shared cost reported as unattributed")
    provisional = any(not t["attribution_verified"] for t in alloc["tenants"])
    if provisional:
        rep.incomplete("tenant attribution unverified: allocation is provisional")
    tenants_out = []
    for t in alloc["tenants"]:
        tid = t["tenant_id"]
        share = (weights[tid] / weight_sum).quantize(RATIO_PLACES) if weight_sum > 0 else None
        d = direct.get(tid, Decimal(0))
        tenants_out.append({"tenant_id": tid, "weighted_share": fmt(share), "allocated_shared": fmt(mq(shares[tid])),
                            "direct": fmt(mq(d)), "allocated_total": fmt(mq(shares[tid] + d)),
                            "attribution_verified": bool(t["attribution_verified"])})
    shared_total = idle_amount + shared_lines + unattributed
    tenant_sum = sum((shares[t] + direct.get(t, Decimal(0)) for t in weights), Decimal(0))
    residual = billed_total - (tenant_sum + shared_total)
    ledger = {"status": "CONSERVED" if residual == 0 else "NOT_CONSERVED", "provisional": provisional,
              "fleet_total": fmt(mq(billed_total)), "tenants": tenants_out,
              "shared_unallocated": {"total": fmt(mq(shared_total)), "idle": fmt(mq(idle_amount)),
                                     "shared_lines": fmt(mq(shared_lines)), "unattributed_usage": fmt(mq(unattributed))},
              "conservation_residual": fmt(mq(residual))}

    # Success and cost per good request.
    fleet_good = _good_requests(req["fleet"], "fleet", rep)
    success = {"fleet": _success_block(req["fleet"], fleet_good), "tenants": {}}
    cpg_tenants = {}
    for t in tenants_out:
        tid = t["tenant_id"]
        counts = req["tenants"].get(tid)
        if counts is None:
            rep.incomplete(f"tenant {tid}: no request counts")
            cpg_tenants[tid] = undefined("active allocated cost / jointly good requests", "no request counts for tenant")
            continue
        good = _good_requests(counts, f"tenant {tid}", rep)
        success["tenants"][tid] = _success_block(counts, good)
        cpg_tenants[tid] = _cost_per_good(Decimal(t["allocated_total"]), good, per_request_places,
                                          "active allocated cost / jointly good requests (excludes idle and shared lines)")
    cpg_fleet = _cost_per_good(billed_total, fleet_good, per_request_places,
                               "fully loaded billed total / jointly good requests")
    for name, block in [("fleet", cpg_fleet)] + list(cpg_tenants.items()):
        if block["status"] == "undefined":
            rep.incomplete(f"cost per good request undefined for {name}")

    # Interruption economics.
    interruption = None
    intr = data.get("interruption")
    if intr is not None:
        interruption = _interruption(intr, currency, wkey, billed_total, cpg_fleet, quantum, rep)

    report = {
        "schema_version": 1, "worksheet_version": data["worksheet_version"],
        "composition_id": data["composition_id"], "data_origin": data["data_origin"],
        "status": "COMPLETE", "currency": currency, "window": dict(window),
        "errors": [], "warnings": rep.warnings,
        "billed_total": fmt(mq(billed_total)),
        "billed_by_category": {k: fmt(mq(v)) for k, v in sorted(by_category.items())},
        "reconciliation": recon, "idle_line": idle_line, "ledger": ledger,
        "interruption": interruption, "success": success,
        "cost_per_good_request": {"fleet_fully_loaded": cpg_fleet, "tenants_active_allocated": cpg_tenants},
    }
    if ledger["status"] != "CONSERVED":
        report["status"] = "INVALID"
        report["errors"].append(f"ledger not conserved: residual {ledger['conservation_residual']}")
    elif rep.incomplete_reasons:
        report["status"] = "INCOMPLETE"
        report["warnings"] = rep.warnings + [f"incomplete: {r}" for r in rep.incomplete_reasons]
    return report


def _success_block(counts: dict, good: dict) -> dict:
    s, c, e, a = (int(counts[k]) for k in ("submitted", "completed", "errored", "aborted"))
    return {"submitted": s, "completed": c, "errored": e, "aborted": a, "unfinished": s - c - e - a, "good": good}


def _interruption(intr: dict, currency: str, wkey, billed_total: Decimal, cpg_fleet: dict,
                  quantum: Decimal, rep: Report) -> dict:
    events = intr["events"]
    ids = [e["id"] for e in events]
    if len(set(ids)) != len(ids):
        raise InputError("duplicate interruption event id")
    unserved = Decimal(0)
    notes = ["already inside the billed total; reported, not added again",
             "provisioning before the replacement node exists is not billable VM time and is not counted"]
    failed = 0
    for e in events:
        created = _parse_time(e["replacement_created_at"])
        ready = _parse_time(e["replacement_ready_at"])
        end = _parse_time(e["first_good_request_at"]) if e.get("first_good_request_at") else ready
        if not e.get("first_good_request_at"):
            notes.append(f"event {e['id']}: ends at Ready, which can precede the first good request")
        if _parse_time(e["reclaimed_at"]) > created or created > ready or ready > end:
            raise InputError(f"interruption event {e['id']}: timestamps out of order")
        if not (wkey[0] <= created and end <= wkey[1]):
            raise InputError(f"interruption event {e['id']}: outside the accounting window")
        hours = Decimal((end - created).total_seconds()) / Decimal(3600)
        unserved += hours * int(e.get("gpus", 1))
        failed += int(e["failed_requests"])
    unserved_block = value_block("estimate", unserved.quantize(HOURS_PLACES), None, None,
                                 "sum over events of (first good request, else Ready) - replacement node created, x GPUs",
                                 notes)
    cf = intr.get("counterfactual")
    if cf is None:
        overhead = undefined("billed total - comparable counterfactual billed total",
                             "no counterfactual: incremental interruption overhead cannot be estimated")
        rep.incomplete("interruption overhead undefined (no counterfactual)")
    else:
        if cf["currency"] != currency:
            raise InputError("counterfactual currency differs from the accounting currency")
        cstart, cend = _window_key(cf["window"])
        if (cend - cstart) != (wkey[1] - wkey[0]):
            raise InputError("counterfactual window length differs from the accounting window length")
        value = billed_total - cf["billed_total"]
        onotes = [f"counterfactual ({cf['method']}): {cf['description']}",
                  "replacement GPU time is inside both totals' compute lines; it is not added again"]
        retry = intr["retry_cost"]
        if not retry["already_in_billed_total"]:
            value += retry["amount"]
            onotes.append("retry cost added because it was billed outside this fleet's lines")
        else:
            onotes.append("retries ran on GPUs already billed; no separate retry cost")
        if value < 0:
            onotes.append("negative: the counterfactual cost more than the interrupted window")
        overhead = value_block("estimate", value.quantize(quantum), None, None,
                               "billed total - comparable counterfactual billed total", onotes)
    lw_notes = ["opportunity approximation, not cash, not added to any total",
                "assumes each failed request would have been a good request at the fleet's fully loaded cost per good request"]
    if cpg_fleet["status"] == "undefined":
        lost = undefined("failed requests x fleet cost per good request", "fleet cost per good request is undefined")
    elif cpg_fleet["status"] in ("estimate", "bounds"):
        lo = Decimal(cpg_fleet["lower"]) * failed if cpg_fleet["lower"] else None
        hi = Decimal(cpg_fleet["upper"]) * failed if cpg_fleet["upper"] else None
        val = Decimal(cpg_fleet["value"]) * failed if cpg_fleet["value"] else None
        lost = value_block("bounds" if val is None else "estimate", val, lo, hi,
                           "failed requests x fleet cost per good request", lw_notes)
    else:
        val = Decimal(cpg_fleet["value"]) * failed
        lost = value_block("estimate", val, val, val, "failed requests x fleet cost per good request", lw_notes)
    return {"events": len(events), "overhead": overhead, "replacement_unserved_gpu_hours": unserved_block,
            "lost_work_approximation": lost}


def invalid_report(errors: list[str], data: dict | None = None) -> dict:
    data = data if isinstance(data, dict) else {}
    acct = data.get("accounting") if isinstance(data.get("accounting"), dict) else {}
    currency = acct.get("currency") if isinstance(acct.get("currency"), str) and len(acct.get("currency")) == 3 and acct.get("currency").isupper() else None
    comp = data.get("composition_id") if data.get("composition_id") in ("B0", "B1", "B2", "B3") else None
    origin = data.get("data_origin") if data.get("data_origin") in ("synthetic", "hypothetical", "billing-export") else None
    return {"schema_version": 1, "worksheet_version": "1.0.0", "composition_id": comp, "data_origin": origin,
            "status": "INVALID", "currency": currency, "window": None, "errors": errors, "warnings": []}


def run(text: str) -> dict:
    """Parse, validate and calculate. Never raises for bad input: returns an INVALID report."""
    try:
        as_float, as_decimal = load_input_text(text)
    except InputError as exc:
        return invalid_report([str(exc)])
    if not isinstance(as_float, dict):
        return invalid_report(["input must be a JSON object"])
    errors = schema_errors(as_float, INPUT_SCHEMA)
    if errors:
        return invalid_report(errors, as_float)
    try:
        return calculate(as_decimal)
    except InputError as exc:
        return invalid_report([str(exc)], as_float)
