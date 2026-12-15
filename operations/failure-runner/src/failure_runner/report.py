"""The summary CSV: a derived, human-readable view of one run's records.

The result records are the evidence; this file is a view of them, written
inside the run directory so that it travels with the uploaded artifact. Its
columns are versioned (SUMMARY_SCHEMA_VERSION). README.md maps the earlier
formats onto it: benchmarks/results-template/failure-exercises.csv (version 1,
the Part 8 table) and the columns Part 11 proposed.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

import jsonschema

SUMMARY_SCHEMA_VERSION = 2
COLUMNS = (
    "summary_schema_version", "run_id", "composition_id", "composition_sha256", "exercise_id", "environment_kind",
    "validation_scope", "status", "status_reason", "started_at", "finished_at",
    "injection_started_at", "fault_confirmed_at", "restore_started_at", "fault_cleared_at", "service_recovered_at",
    "injection_to_confirmation_s", "restoration_s", "recovery_from_reference_s", "recovery_reference", "rto_target_s",
    "requests_total", "requests_failed", "budget_spent", "cleanup_status", "assertions_failed",
    "effective_images", "evidence_dir",
)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def summary_rows(run_dir: Path, schema: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    rows, problems = [], []
    for path in sorted(run_dir.rglob("result.json")):
        record = _read_json(path)
        if record is None:
            problems.append(f"{path}: unreadable")
            continue
        try:
            jsonschema.validate(record, schema)
        except jsonschema.ValidationError as exc:
            problems.append(f"{path}: invalid record: {exc.message}")
            continue
        folder = path.parent
        timings = _read_json(folder / "timings.json") or {}
        budget = _read_json(folder / "budget.json") or {}
        events = {}
        for event in record["events"]:
            events.setdefault(event["type"], event["utc"])
        requests = 0
        failed = 0
        req_path = folder / "requests.jsonl"
        if req_path.is_file():
            for line in req_path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                requests += 1
                failed += row.get("category") not in (None, "success")
        images = sorted({f"{i['container']}={i.get('image_id') or i['reference']}" for i in record["environment"].get("effective_images", [])})
        rows.append({
            "summary_schema_version": SUMMARY_SCHEMA_VERSION,
            "run_id": record["run_id"],
            "composition_id": record["composition_id"],
            "composition_sha256": record["composition_sha256"],
            "exercise_id": record["check_id"],
            "environment_kind": record["environment"]["kind"],
            "validation_scope": record["validation_scope"],
            "status": record["status"],
            "status_reason": record.get("status_reason", ""),
            "started_at": record["started_at"],
            "finished_at": record["finished_at"],
            "injection_started_at": events.get("injection_started", ""),
            "fault_confirmed_at": events.get("fault_confirmed", ""),
            "restore_started_at": events.get("restore_started", ""),
            "fault_cleared_at": events.get("fault_cleared", ""),
            "service_recovered_at": events.get("service_recovered", ""),
            "injection_to_confirmation_s": timings.get("injection_to_confirmation_s"),
            "restoration_s": timings.get("restoration_s"),
            "recovery_from_reference_s": timings.get("recovery_from_reference_s"),
            "recovery_reference": timings.get("recovery_reference", ""),
            "rto_target_s": timings.get("rto_target_s"),
            "requests_total": requests,
            "requests_failed": failed,
            "budget_spent": budget.get("budget_spent"),
            "cleanup_status": record["cleanup"]["status"],
            "assertions_failed": ";".join(a["id"] for a in record["assertions"] if a["status"] != "PASS"),
            "effective_images": ";".join(images),
            "evidence_dir": record.get("evidence_uri") or "",
        })
    return rows, problems


def render_csv(rows: list[dict[str, Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: "" if row.get(k) is None else row.get(k) for k in COLUMNS})
    return buffer.getvalue()


def write_summary(run_dir: Path, schema: dict[str, Any]) -> tuple[Path, list[str], int]:
    """Write run_dir/summary.csv once. A different existing summary is never overwritten."""
    rows, problems = summary_rows(run_dir, schema)
    text = render_csv(rows)
    target = run_dir / "summary.csv"
    if target.exists():
        if target.read_text(encoding="utf-8") != text:
            problems.append(f"{target} exists with different content; evidence is immutable, not overwritten")
        return target, problems, len(rows)
    with target.open("x", encoding="utf-8") as handle:
        handle.write(text)
    return target, problems, len(rows)
