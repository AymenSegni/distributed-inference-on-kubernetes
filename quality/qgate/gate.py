# Provenance: composed for DI-OPERATE-01 (M9, F06, F20, F25, F26). Form: derived
# from the quality/gate.py snippet in Part 15, "Quality-aware promotion criteria",
# rewritten: every condition of the five-group matrix plus the cross-cutting
# release prerequisites is implemented, inputs are schema-validated, and missing
# or invalid evidence holds the gate. See quality/README.md for what changed.
# Validation status: static-validated (quality/tests/test_gate.py and the
# regression fixtures in quality/tests/fixtures/gate). Never run on measured data.
"""Fail-closed promotion gate.

Decisions: PROMOTE_ELIGIBLE (every required check passed; a person still
approves, nothing is promoted automatically), REJECT (a confirmed failure,
reported even when other evidence is missing), HOLD (evidence missing,
insufficient, stale, inconclusive or invalid). Input that fails validation is a
HOLD with status ERROR. No path leads from missing or malformed evidence to
PROMOTE_ELIGIBLE.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime

from qgate import schemas, stats

SCOPE_RANK = {"source-derived": 0, "design": 0, "static-validated": 1, "integration-validated": 2,
              "gpu-validated": 3, "production-observed": 4}
EXIT = {"PROMOTE_ELIGIBLE": 0, "REJECT": 1, "HOLD": 2, "ERROR": 3}


class InputError(ValueError):
    pass


def _t(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


class Group:
    def __init__(self, name: str):
        self.name = name
        self.checks: list[dict] = []

    def add(self, cid: str, status: str, detail: str) -> str:
        self.checks.append({"id": cid, "status": status, "detail": detail})
        return status

    def hold(self, cid, detail):
        return self.add(cid, "HOLD", detail)

    def fail(self, cid, detail):
        return self.add(cid, "FAIL", detail)

    def ok(self, cid, detail):
        return self.add(cid, "PASS", detail)

    @property
    def status(self) -> str:
        states = {c["status"] for c in self.checks}
        if "FAIL" in states:
            return "FAIL"
        if "HOLD" in states or not self.checks:
            return "HOLD"
        return "PASS"

    def as_dict(self) -> dict:
        return {"status": self.status, "checks": self.checks}


# ---------- validation ----------

def _finite(x, where):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        raise InputError(f"{where}: not a finite number")


def _walk_numbers(obj, where="$"):
    if isinstance(obj, dict):
        for k, v in obj.items():
            _walk_numbers(v, f"{where}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _walk_numbers(v, f"{where}[{i}]")
    elif isinstance(obj, float) and not math.isfinite(obj):
        raise InputError(f"{where}: non-finite number")


def validate(doc: dict) -> None:
    if not isinstance(doc, dict):
        raise InputError("input is not a JSON object")
    if doc.get("schema_version") != 1:
        raise InputError(f"unknown schema_version {doc.get('schema_version')!r}")
    _walk_numbers(doc)
    errs = schemas.errors(doc, "quality-gate-input.schema.json")
    if errs:
        raise InputError("schema: " + "; ".join(errs[:20]))
    pol = doc["policy"]
    q = pol["quality"]
    if not q["margin"] > 0:
        raise InputError("policy.quality.margin must be positive")
    if not 0 <= q["max_missing_pair_fraction"] < 1:
        raise InputError("policy.quality.max_missing_pair_fraction must be in [0, 1)")
    lo, hi = q["score_range"]
    if not lo < hi:
        raise InputError("policy.quality.score_range must be increasing")
    if q["method"] == "task-cluster-bootstrap" and "bootstrap" not in q:
        raise InputError("policy.quality.bootstrap is required for task-cluster-bootstrap")
    if q["method"] == "tango-paired-binary" and (lo, hi) != (0, 1):
        raise InputError("tango-paired-binary needs score_range [0, 1]")
    for s in q["critical_slices"]:
        if not s["margin"] > 0:
            raise InputError(f"critical slice {s['slice']}: margin must be positive")
    if not 0 <= q["judge"]["min_agreement_lower_bound"] <= 1:
        raise InputError("policy.quality.judge.min_agreement_lower_bound must be in [0, 1]")
    for m in pol["latency"]["metrics"]:
        if not (m["slo_s"] > 0 and m["max_ratio"] > 0):
            raise InputError(f"latency metric {m['name']}: slo_s and max_ratio must be positive")
    g = pol["goodput"]
    if not (g["min_ratio_vs_baseline"] > 0 and 0 <= g["min_submitted_attainment"] <= 1 and g["min_replay_rate_ratio"] > 0):
        raise InputError("policy.goodput limits out of range")
    e = pol["errors"]
    for k in ("max_error_rate", "max_error_rate_increase", "max_length_share_increase", "max_abort_share_increase"):
        if not 0 <= e[k] <= 1:
            raise InputError(f"policy.errors.{k} must be in [0, 1]")
    if e["max_preemptions_per_1k_increase"] < 0:
        raise InputError("policy.errors.max_preemptions_per_1k_increase must be nonnegative")
    if not pol["cost"]["max_ratio_vs_baseline"] > 0:
        raise InputError("policy.cost.max_ratio_vs_baseline must be positive")
    for p in pol["prerequisites"]:
        if not p["max_age_hours"] > 0:
            raise InputError(f"prerequisite {p['check_id']}: max_age_hours must be positive")

    cand, base = doc["candidate"], doc["baseline"]
    for arm_name, arm in (("candidate", cand), ("baseline", base)):
        if arm["composition_sha256"] == "0" * 64:
            raise InputError(f"{arm_name}: composition_sha256 is a placeholder (all zeros); the lock hash is unknown")
        if arm["composition_id"] == "B2":
            raise InputError(f"{arm_name}: composition B2 is not instantiated; no record may claim it")
    if cand["composition_id"] != pol["composition_id"]:
        raise InputError(f"candidate composition {cand['composition_id']} differs from the policy's {pol['composition_id']}")
    if cand["workload_id"] != base["workload_id"]:
        raise InputError("candidate and baseline were measured on different workloads")

    if "quality" in doc:
        pairs = doc["quality"]["pairs"]
        ids = [p["pair_id"] for p in pairs]
        if len(ids) != len(set(ids)):
            raise InputError("duplicate pair_id")
        keys = [(p["task_id"], p.get("attempt", 0)) for p in pairs]
        if len(keys) != len(set(keys)):
            raise InputError("duplicate (task_id, attempt): the same item was paired twice")
        tasks_slice = {}
        for p in pairs:
            if tasks_slice.setdefault(p["task_id"], p["slice"]) != p["slice"]:
                raise InputError(f"task {p['task_id']} appears in two slices")
            for arm in ("candidate", "baseline"):
                v = p[arm]
                if v is not None and not (lo <= v <= hi):
                    raise InputError(f"pair {p['pair_id']}: {arm} score {v} outside {q['score_range']}")
                if v is not None and q["method"] == "tango-paired-binary" and v not in (0, 1):
                    raise InputError(f"pair {p['pair_id']}: tango-paired-binary needs scores 0 or 1")
        if q["method"] == "tango-paired-binary" and any(p.get("attempt", 0) != 0 for p in pairs):
            raise InputError("tango-paired-binary takes one pair per task; repeated attempts need task-cluster-bootstrap")
    if "latency" in doc:
        for arm in ("candidate", "baseline"):
            for name, v in doc["latency"][arm]["metrics_s"].items():
                if v is not None and v < 0:
                    raise InputError(f"latency {arm}.{name} is negative")
    if "goodput" in doc:
        for arm in ("candidate", "baseline"):
            a = doc["goodput"][arm]
            for k in ("request_goodput", "submitted_attainment", "replay_rate_ratio"):
                if a[k] is not None and a[k] < 0:
                    raise InputError(f"goodput {arm}.{k} is negative")
            if a["submitted_attainment"] is not None and a["submitted_attainment"] > 1:
                raise InputError(f"goodput {arm}.submitted_attainment above 1")
    if "errors" in doc:
        for arm in ("candidate", "baseline"):
            a = doc["errors"][arm]
            for k, v in a.items():
                if isinstance(v, int) and not isinstance(v, bool) and v < 0:
                    raise InputError(f"errors {arm}.{k} is negative")
            s = a["submitted"]
            if s is not None:
                for k in ("completed", "errored", "finish_abort", "unfinished"):
                    if a[k] is not None and a[k] > s:
                        raise InputError(f"errors {arm}.{k} exceeds submitted")
            if a["finish_length"] is not None and a["completed"] is not None and a["finish_length"] > a["completed"]:
                raise InputError(f"errors {arm}.finish_length exceeds completed")
    if "cost" in doc:
        for arm_name in ("candidate", "baseline"):
            rep = doc["cost"][arm_name]
            arm = doc[arm_name]
            if rep.get("composition_id") is not None and rep["composition_id"] != arm["composition_id"]:
                raise InputError(f"cost report for {arm_name} is for composition {rep['composition_id']}, not {arm['composition_id']}")
            for label, val in _money_values(rep):
                if val is not None and float(val) < 0:
                    raise InputError(f"cost {arm_name}.{label} is negative")


def _money_values(rep: dict):
    yield "billed_total", rep.get("billed_total")
    cpg = (rep.get("cost_per_good_request") or {}).get("fleet_fully_loaded") or {}
    for k in ("value", "lower", "upper"):
        yield f"cost_per_good_request.fleet_fully_loaded.{k}", cpg.get(k)
    ledger = rep.get("ledger") or {}
    yield "ledger.fleet_total", ledger.get("fleet_total")


# ---------- groups ----------

def _quality(doc, pol, stats_out) -> Group:
    g = Group("quality")
    q = doc.get("quality")
    qp = pol["quality"]
    if q is None:
        g.hold("evidence", "no quality evidence")
        return g
    ds = q["dataset"]
    if ds["split"] != qp["required_split"]:
        g.hold("dataset-split", f"pairs come from split {ds['split']}, policy requires {qp['required_split']}")
    elif ds["selection_reuse_count"] > 0:
        g.hold("dataset-split", f"release-test split was used for {ds['selection_reuse_count']} selection decision(s); it is now development validation (F26)")
    else:
        g.ok("dataset-split", "independent release-test split, no selection reuse recorded")

    can = q["canary"]
    new = sorted(set(can["candidate_failures"]) - set(can["baseline_failures"]))
    if new:
        g.fail("canary", f"new canary failures: {new}")
    elif can["cases_run"] < qp["min_canary_cases"]:
        g.hold("canary", f"{can['cases_run']} canary cases run, policy requires {qp['min_canary_cases']}")
    else:
        g.ok("canary", f"{can['cases_run']} cases, no new failure")

    if qp["judge"]["required"]:
        _judge(g, q.get("judge_calibration"), qp, pol["confidence_level"])

    pairs = q["pairs"]
    total = len(pairs)
    valid = [p for p in pairs if p["candidate"] is not None and p["baseline"] is not None]
    missing = total - len(valid)
    if total == 0:
        g.hold("pairs", "no paired observations")
        return g
    if missing / total > qp["max_missing_pair_fraction"]:
        g.hold("missing-pairs", f"{missing} of {total} pairs missing or ungraded, above the policy's {qp['max_missing_pair_fraction']}")
    else:
        g.ok("missing-pairs", f"{missing} of {total} pairs missing; excluded, never imputed")

    def interval_for(subset):
        if qp["method"] == "tango-paired-binary":
            b = sum(1 for p in subset if p["candidate"] == 1 and p["baseline"] == 0)
            c = sum(1 for p in subset if p["candidate"] == 0 and p["baseline"] == 1)
            return stats.tango_interval(b, c, len(subset), pol["confidence_level"]) if subset else None
        by_task = defaultdict(list)
        for p in subset:
            by_task[p["task_id"]].append(p)
        diffs = [sum(x["candidate"] for x in v) / len(v) - sum(x["baseline"] for x in v) / len(v) for v in by_task.values()]
        bs = qp["bootstrap"]
        return stats.cluster_bootstrap(diffs, pol["confidence_level"], bs["resamples"], bs["seed"]) if diffs else None

    scopes = [("overall", valid, qp["margin"], qp["min_independent_tasks"])]
    present = {p["slice"] for p in valid}
    for s in qp["critical_slices"]:
        if s["slice"] not in present:
            g.hold(f"slice:{s['slice']}", "critical slice absent from the evaluated pairs")
            continue
        scopes.append((f"slice:{s['slice']}", [p for p in valid if p["slice"] == s["slice"]], s["margin"], s["min_independent_tasks"]))
    for name, subset, margin, min_units in scopes:
        iv = interval_for(subset)
        if iv is None:
            g.hold(name, "no valid pairs")
            continue
        status, why = stats.non_inferiority(iv, margin, min_units)
        g.add(name, status, f"{iv.method}: estimate {iv.estimate:.6f}; {why}")
        stats_out[name] = {"method": iv.method, "units": iv.n_units, "estimate": iv.estimate, "lower": iv.lower,
                           "upper": iv.upper, "confidence": iv.confidence, "margin": margin, "detail": iv.detail,
                           "status": status}
    return g


def _judge(g: Group, cal, qp, confidence):
    jp = qp["judge"]
    if cal is None:
        g.hold("judge", "judge calibration required by policy and absent")
        return
    loc = cal["judge"]["location"]
    if loc["kind"] == "unapproved-external":
        g.hold("judge", "grader runs at an unapproved external provider; no evaluation data may go there (F24)")
        return
    if cal["data_sensitivity"] not in loc["approved_for_data"]:
        g.hold("judge", f"grader location not approved for {cal['data_sensitivity']} data")
        return
    def agreement(rows):
        agree = sum(r["agree"] for r in rows)
        denom = sum(r["agree"] + r["disagree"] for r in rows)
        if cal["inconclusive_handling"] == "counted-as-disagreement":
            denom += sum(r["inconclusive"] + r["grader_errors"] for r in rows)
        return agree, denom
    agree, denom = agreement(cal["by_slice"].values())
    if denom < jp["min_items"]:
        g.hold("judge", f"{denom} calibration items, policy requires {jp['min_items']}")
        return
    lb = stats.wilson_lower(agree, denom, confidence)
    if lb < jp["min_agreement_lower_bound"]:
        g.hold("judge", f"agreement lower bound {lb:.4f} below {jp['min_agreement_lower_bound']}")
        return
    for s in qp["critical_slices"]:
        row = cal["by_slice"].get(s["slice"])
        if row is None:
            g.hold("judge", f"no calibration for critical slice {s['slice']}")
            return
        a, d = agreement([row])
        if d == 0 or stats.wilson_lower(a, d, confidence) < jp["min_agreement_lower_bound"]:
            g.hold("judge", f"calibration for critical slice {s['slice']} is insufficient")
            return
    g.ok("judge", f"agreement {agree}/{denom}, lower bound {lb:.4f}; judge {cal['judge']['model']} {cal['judge']['version']}")


def _latency(doc, pol) -> Group:
    g = Group("latency")
    lat = doc.get("latency")
    lp = pol["latency"]
    if lat is None:
        g.hold("evidence", "no latency evidence")
        return g
    if lat["percentile_method"] != lp["percentile_method"]:
        g.hold("percentile-method", f"method {lat['percentile_method']!r} differs from the policy's {lp['percentile_method']!r}")
    for arm in ("candidate", "baseline"):
        if lat[arm]["requests"] < lp["min_requests"]:
            g.hold(f"population:{arm}", f"{lat[arm]['requests']} requests, policy requires {lp['min_requests']}")
    for m in lp["metrics"]:
        name = m["name"]
        cv = lat["candidate"]["metrics_s"].get(name)
        bv = lat["baseline"]["metrics_s"].get(name)
        if cv is None or bv is None:
            if m["required"]:
                g.hold(name, "required metric missing")
            else:
                g.add(name, "SKIPPED", f"optional, predeclared: {m['optional_reason']}")
            continue
        need = m.get("min_requests", lp["min_requests"])
        if min(lat["candidate"]["requests"], lat["baseline"]["requests"]) < need:
            if m["required"]:
                g.hold(name, f"too few requests for this percentile (needs {need})")
            else:
                g.add(name, "SKIPPED", f"optional and fewer than {need} requests: {m['optional_reason']}")
            continue
        if cv > m["slo_s"]:
            g.fail(name, f"candidate {cv}s exceeds the absolute SLO {m['slo_s']}s")
        elif bv <= 0:
            g.hold(name, "baseline value is zero: relative limit undefined")
        elif cv > bv * m["max_ratio"]:
            g.fail(name, f"candidate {cv}s exceeds baseline {bv}s x {m['max_ratio']}")
        else:
            g.ok(name, f"candidate {cv}s within SLO {m['slo_s']}s and baseline ratio {m['max_ratio']}")
    return g


def _goodput(doc, pol) -> Group:
    g = Group("goodput")
    gp = doc.get("goodput")
    pp = pol["goodput"]
    if gp is None:
        g.hold("evidence", "no goodput evidence")
        return g
    c, b = gp["candidate"], gp["baseline"]
    for arm, a in (("candidate", c), ("baseline", b)):
        r = a["replay_rate_ratio"]
        if r is None:
            g.hold(f"replay:{arm}", "replay rate relative to production not recorded")
        elif r < pp["min_replay_rate_ratio"]:
            g.hold(f"replay:{arm}", f"replay at {r} x production, policy requires {pp['min_replay_rate_ratio']}")
    cg, bg = c["request_goodput"], b["request_goodput"]
    if cg is None or bg is None:
        g.hold("request-goodput", "request goodput missing")
    elif bg <= 0:
        g.hold("request-goodput", "baseline request goodput is not positive: no valid baseline")
    elif cg < bg * pp["min_ratio_vs_baseline"]:
        g.fail("request-goodput", f"candidate {cg} below baseline {bg} x {pp['min_ratio_vs_baseline']}")
    else:
        g.ok("request-goodput", f"candidate {cg} >= baseline {bg} x {pp['min_ratio_vs_baseline']}")
    ca = c["submitted_attainment"]
    if ca is None or b["submitted_attainment"] is None:
        g.hold("submitted-attainment", "submitted attainment missing")
    elif ca < pp["min_submitted_attainment"]:
        g.fail("submitted-attainment", f"candidate {ca} below {pp['min_submitted_attainment']}")
    else:
        g.ok("submitted-attainment", f"candidate {ca} >= {pp['min_submitted_attainment']}")
    qa = c.get("quality_adjusted_goodput")
    g.add("quality-adjusted-goodput", "INFO",
          "reported separately, not a substitute for request goodput" if qa else "not reported")
    return g


def _errors(doc, pol) -> Group:
    g = Group("errors")
    ev = doc.get("errors")
    ep = pol["errors"]
    if ev is None:
        g.hold("evidence", "no error and execution evidence")
        return g
    c, b = ev["candidate"], ev["baseline"]
    missing = sorted({k for arm in (c, b) for k, v in arm.items() if v is None})
    if missing:
        g.hold("fields", f"missing: {missing}")
    if c["submitted"] in (None, 0) or b["submitted"] in (None, 0):
        g.hold("population", "no submitted requests in one arm")
        return g

    def rate(a, k, denom_key="submitted"):
        if a[k] is None or a[denom_key] in (None, 0):
            return None
        return a[k] / a[denom_key]

    cr, br = rate(c, "errored"), rate(b, "errored")
    if cr is not None and br is not None:
        if cr > ep["max_error_rate"]:
            g.fail("error-rate", f"candidate {cr:.6f} above the absolute limit {ep['max_error_rate']}")
        elif cr - br > ep["max_error_rate_increase"]:
            g.fail("error-rate", f"increase {cr - br:.6f} above {ep['max_error_rate_increase']} (absolute; defined for a zero baseline)")
        else:
            g.ok("error-rate", f"candidate {cr:.6f}, baseline {br:.6f}")
    for key, limit, denom in (("finish_length", "max_length_share_increase", "completed"),
                              ("finish_abort", "max_abort_share_increase", "submitted")):
        cs, bs = rate(c, key, denom), rate(b, key, denom)
        if cs is None or bs is None:
            g.hold(key, f"{key} share undefined")
        elif cs - bs > ep[limit]:
            g.fail(key, f"share increase {cs - bs:.6f} above {ep[limit]}")
        else:
            g.ok(key, f"candidate {cs:.6f}, baseline {bs:.6f}")
    cp, bp = rate(c, "preemptions"), rate(b, "preemptions")
    if cp is not None and bp is not None:
        inc = (cp - bp) * 1000
        if inc > ep["max_preemptions_per_1k_increase"]:
            g.fail("preemptions", f"increase {inc:.3f} per 1k requests above {ep['max_preemptions_per_1k_increase']}")
        else:
            g.ok("preemptions", f"change {inc:.3f} per 1k requests")
    if c["unfinished"] is not None:
        if c["unfinished"] > ep["max_unfinished"]:
            g.fail("unfinished", f"{c['unfinished']} unfinished requests, limit {ep['max_unfinished']}")
        else:
            g.ok("unfinished", f"{c['unfinished']} unfinished")
    if ep["require_sse_terminal"]:
        if c["sse_terminal_ok"] is False:
            g.fail("sse-terminal", "a completed stream ended without finish_reason and [DONE]")
        elif c["sse_terminal_ok"] is True:
            g.ok("sse-terminal", "every completed stream terminated correctly")
    return g


def _cost(doc, pol) -> Group:
    g = Group("cost")
    cost = doc.get("cost")
    if cost is None:
        g.hold("evidence", "no cost report")
        return g
    c, b = cost["candidate"], cost["baseline"]
    for arm, r in (("candidate", c), ("baseline", b)):
        if r["status"] != "COMPLETE":
            g.hold(f"report:{arm}", f"cost report status {r['status']}: unreconciled, provisional, undefined or invalid")
    if g.checks:
        return g
    if c["currency"] != b["currency"]:
        g.hold("scope", "different currencies; no conversion is done")
        return g
    cw = _t(c["window"]["end"]) - _t(c["window"]["start"])
    bw = _t(b["window"]["end"]) - _t(b["window"]["start"])
    if cw != bw:
        g.hold("scope", "accounting windows of different length")
        return g
    cc = c["cost_per_good_request"]["fleet_fully_loaded"]
    bc = b["cost_per_good_request"]["fleet_fully_loaded"]
    if cc["status"] not in ("exact", "estimate") or bc["status"] not in ("exact", "estimate"):
        g.hold("cost-per-good-request", "cost per good request undefined or only bounded in one arm")
        return g
    c_hi = float(cc["upper"] if cc["upper"] is not None else cc["value"])
    c_lo = float(cc["lower"] if cc["lower"] is not None else cc["value"])
    b_hi = float(bc["upper"] if bc["upper"] is not None else bc["value"])
    b_lo = float(bc["lower"] if bc["lower"] is not None else bc["value"])
    if b_lo <= 0:
        g.hold("cost-per-good-request", "baseline cost per good request is zero: ratio undefined")
        return g
    ratio = pol["cost"]["max_ratio_vs_baseline"]
    if c_hi <= b_lo * ratio:
        g.ok("cost-per-good-request", f"candidate <= {c_hi} within baseline {b_lo} x {ratio}")
    elif c_lo > b_hi * ratio:
        g.fail("cost-per-good-request", f"candidate >= {c_lo} above baseline {b_hi} x {ratio}")
    else:
        g.hold("cost-per-good-request", "intervals overlap the cost margin")
    return g


def _prerequisites(doc, pol) -> Group:
    g = Group("prerequisites")
    records = doc.get("prerequisites") or []
    cand = doc["candidate"]
    now = _t(doc["evaluated_at"])
    if not pol["prerequisites"]:
        g.hold("policy", "the policy lists no release prerequisites; promotion needs security, failure, governance, isolation and artifact evidence")
        return g
    for req in pol["prerequisites"]:
        cid = f"{req['check_kind']}:{req['check_id']}"
        found = [r for r in records if r["check_id"] == req["check_id"] and r["check_kind"] == req["check_kind"]]
        if not found:
            g.hold(cid, "no evidence record")
            continue
        matching = [r for r in found if r["composition_id"] == cand["composition_id"]
                    and r["composition_sha256"] == cand["composition_sha256"]]
        if not matching:
            g.hold(cid, "evidence is for a different composition or lock hash")
            continue
        latest = max(matching, key=lambda r: r["finished_at"] or "")
        if SCOPE_RANK[latest["validation_scope"]] < SCOPE_RANK[req["min_scope"]]:
            g.hold(cid, f"scope {latest['validation_scope']} below required {req['min_scope']}")
            continue
        if latest["finished_at"] is None:
            g.hold(cid, f"status {latest['status']}: {latest.get('status_reason', '')}")
            continue
        age_h = (now - _t(latest["finished_at"])).total_seconds() / 3600
        if age_h > req["max_age_hours"] or age_h < 0:
            g.hold(cid, f"evidence is {age_h:.1f} h old; limit {req['max_age_hours']} h")
            continue
        status = latest["status"]
        if status == "PASS":
            g.ok(cid, f"run {latest['run_id']}")
        elif status == "FAIL":
            g.fail(cid, f"run {latest['run_id']} failed")
        else:
            g.hold(cid, f"run {latest['run_id']} is {status}: {latest.get('status_reason', '')}")
    return g


def evaluate(doc: object) -> dict:
    try:
        validate(doc)
    except InputError as exc:
        return _decision(doc, "ERROR", {}, {}, [str(exc)])
    pol = doc["policy"]
    statistics: dict = {}
    groups = {"quality": _quality(doc, pol, statistics), "latency": _latency(doc, pol), "goodput": _goodput(doc, pol),
              "errors": _errors(doc, pol), "cost": _cost(doc, pol), "prerequisites": _prerequisites(doc, pol)}
    states = {gr.status for gr in groups.values()}
    decision = "REJECT" if "FAIL" in states else "HOLD" if "HOLD" in states else "PROMOTE_ELIGIBLE"
    return _decision(doc, decision, {k: v.as_dict() for k, v in groups.items()}, statistics, [])


def _decision(doc, decision, groups, statistics, input_errors) -> dict:
    d = doc if isinstance(doc, dict) else {}
    pol = d.get("policy") if isinstance(d.get("policy"), dict) else {}
    status = {"PROMOTE_ELIGIBLE": "PASS", "REJECT": "FAIL", "HOLD": "INCONCLUSIVE", "ERROR": "ERROR"}[decision]
    out = {
        "schema_version": 1,
        "decision": "HOLD" if decision == "ERROR" else decision,
        "status": status,
        "exit_code": EXIT[decision],
        "policy": {"id": pol.get("policy_id"), "version": pol.get("policy_version")},
        "candidate": d.get("candidate") if isinstance(d.get("candidate"), dict) else None,
        "baseline": d.get("baseline") if isinstance(d.get("baseline"), dict) else None,
        "evaluated_at": d.get("evaluated_at") if isinstance(d.get("evaluated_at"), str) else None,
        "groups": groups,
        "statistics": statistics,
        "input_errors": input_errors,
        "automatic_action": "none",
        "requires_approval": ((pol.get("approval") or {}).get("required_roles") or []) if decision == "PROMOTE_ELIGIBLE" else [],
    }
    return out
