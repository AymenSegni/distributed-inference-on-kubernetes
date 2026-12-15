"""Aggregate exercise results into a gate decision.

Part 11's CI rule was "the job fails if any row says differs". A missing row,
a duplicated row, a row from another stack or an empty file all pass that
rule. Here the aggregator requires exactly one valid, fresh terminal record
per planned required exercise and composition:

    missing                      hold (NOT_RUN)
    more than one                error (duplicate)
    fails the result schema      error (invalid)
    other composition            error (mismatched)
    lock hash differs            hold (stale composition)
    contract hash differs        hold (stale contract)
    older than --max-age-hours   hold (stale)
    other source commit          hold (when --source-commit is given)
    status other than PASS       its status (FAIL, ERROR, INCONCLUSIVE, NOT_RUN, SKIPPED)

An empty plan is an error: nothing planned cannot pass. Optional exercises
are reported but never gate. Exit codes: 0 every required exercise passed,
1 a required exercise failed, 2 an error, 3 a hold.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import jsonschema

from .contract import Contract
from .environment import composition_lock, lock_sha256

ERROR_ISSUES = {"duplicate", "invalid", "mismatched-composition", "status-ERROR", "unreadable", "plan-mismatch"}
FAIL_ISSUES = {"status-FAIL"}


def _parse_time(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    try:
        return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def collect_records(run_dirs: list[Path], schema: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    records, problems = [], []
    for run_dir in run_dirs:
        for path in sorted(run_dir.rglob("result.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                problems.append({"path": str(path), "issue": "unreadable", "detail": str(exc)})
                continue
            try:
                jsonschema.validate(record, schema)
                valid, detail = True, ""
            except jsonschema.ValidationError as exc:
                valid, detail = False, exc.message
            records.append({"path": str(path), "record": record, "valid": valid, "detail": detail})
    return records, problems


def aggregate(*, contract: Contract, composition_id: str, tier: str, run_dirs: list[Path], now: dt.datetime,
              max_age_hours: float, plan: dict[str, Any] | None = None, source_commit: str | None = None) -> tuple[dict[str, Any], int]:
    root = contract.root
    schema = json.loads((root / "schemas/evidence-result.schema.json").read_text(encoding="utf-8"))
    lock_path, _ = composition_lock(root, composition_id)
    current_lock = lock_sha256(lock_path)
    issues: list[dict[str, Any]] = []

    if plan is not None:
        if plan.get("composition_id") != composition_id or plan.get("tier") != tier:
            issues.append({"exercise_id": None, "issue": "plan-mismatch", "detail": "plan is for another composition or tier"})
        if plan.get("contract_sha256") != contract.sha256:
            issues.append({"exercise_id": None, "issue": "plan-mismatch", "detail": "plan was made from another contract version"})
        planned = plan.get("exercises", [])
    else:
        planned = contract.planned(composition_id, tier)
    required = [p for p in planned if p.get("required")]
    optional = [p for p in planned if not p.get("required")]

    records, unreadable = collect_records(run_dirs, schema)
    issues += [{"exercise_id": None, **u} for u in unreadable]
    rows = []
    planned_ids = {p["exercise_id"] for p in planned}
    for entry in records:
        rec = entry["record"]
        if rec.get("composition_id") != composition_id and rec.get("check_id") in planned_ids:
            issues.append({"exercise_id": rec.get("check_id"), "issue": "mismatched-composition",
                           "detail": f"{entry['path']} is for {rec.get('composition_id')}, not {composition_id}"})

    def evaluate(item: dict[str, Any], gate: bool) -> dict[str, Any]:
        eid = item["exercise_id"]
        matches = [e for e in records if e["record"].get("check_id") == eid and e["record"].get("composition_id") == composition_id
                   and e["record"].get("check_kind") == "failure"]
        row: dict[str, Any] = {"exercise_id": eid, "required": gate, "status": None, "issues": [], "path": None}
        if not matches:
            row["issues"].append("missing")
            row["status"] = "NOT_RUN"
            return row
        if len(matches) > 1:
            row["issues"].append("duplicate")
            row["paths"] = [m["path"] for m in matches]
            return row
        entry = matches[0]
        rec = entry["record"]
        row["path"] = entry["path"]
        row["status"] = rec.get("status")
        if not entry["valid"]:
            row["issues"].append("invalid")
            row["detail"] = entry["detail"]
            return row
        if rec.get("composition_sha256") is not None and rec.get("composition_sha256") != current_lock:
            row["issues"].append("stale-composition")
        recorded_contract = ((rec.get("environment") or {}).get("tool_versions") or {}).get("failure_contract_sha256")
        if rec.get("status") != "NOT_RUN" and recorded_contract != contract.sha256:
            row["issues"].append("stale-contract")
        finished = _parse_time(rec.get("finished_at"))
        if finished is None or now - finished > dt.timedelta(hours=max_age_hours) or finished > now + dt.timedelta(minutes=5):
            row["issues"].append("stale")
        if source_commit and rec.get("source_commit") != source_commit:
            row["issues"].append("other-source-commit")
        if rec.get("status") != "PASS":
            row["issues"].append(f"status-{rec.get('status')}")
        return row

    for item in required:
        rows.append(evaluate(item, True))
    optional_rows = [evaluate(item, False) for item in optional]

    found = {i for r in rows for i in r["issues"]} | {i["issue"] for i in issues}
    if not required:
        decision, code, reason = "ERROR", 2, "no required exercise is planned: an empty plan cannot pass"
    elif found & ERROR_ISSUES:
        decision, code, reason = "ERROR", 2, "invalid, duplicate, mismatched or errored results"
    elif found & FAIL_ISSUES:
        decision, code, reason = "FAIL", 1, "a required exercise violated its contract"
    elif any(r["issues"] for r in rows):
        decision, code, reason = "HOLD", 3, "required results are missing, stale or not passing"
    else:
        decision, code, reason = "PASS", 0, "exactly one valid, fresh PASS per required exercise"
    report = {
        "schema_version": 1,
        "decision": decision,
        "reason": reason,
        "composition_id": composition_id,
        "composition_sha256": current_lock,
        "contract_sha256": contract.sha256,
        "tier": tier,
        "evaluated_at": now.isoformat(),
        "max_age_hours": max_age_hours,
        "run_dirs": [str(p) for p in run_dirs],
        "required": rows,
        "optional": optional_rows,
        "issues": issues,
        "note": "A CPU-tier PASS is simulator integration evidence for the declared scope only; it never qualifies B2 or GPU behavior.",
    }
    return report, code
