"""Materialize release-gate scenarios into evidence directories.

A scenario (tests/fixtures/scenarios/*.yaml) starts from either no records or
one passing record per required check, generated from the real policy and the
real lock hash, then applies mutations. Generating the records keeps the
fixtures valid when the policy or a lock changes; the mutations are the cases.
All records are synthetic and say so in `limitations`; none is evidence.
"""

from __future__ import annotations

import copy
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from release_gate.gate import load_policy, required_ids, sha256_file, Context

ROOT = Path(__file__).resolve().parents[3]
POLICY = ROOT / "operations" / "release-policy.yaml"
CLASSES = ROOT / "operations" / "change-classes.yaml"
SCHEMAS = ROOT / "schemas"
LOCKS = {"B1": ROOT / "compositions/b1-operating-target.lock.yaml", "B3": ROOT / "compositions/b3-upgrade-candidate.lock.yaml"}
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
SUBTYPE = {"security": "cpu-gateway", "failure": "cpu-simulator", "governance": "cpu-gateway"}


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def passing_record(check: dict[str, Any], composition: str, finished: datetime) -> dict[str, Any]:
    scope = check["min_scope"]
    rec = {
        "schema_version": 1,
        "run_id": f"fixture-{check['id']}-{uuid.uuid4().hex[:8]}",
        "check_kind": check["kind"],
        "check_id": check.get("match_id", check["id"]),
        "composition_id": composition,
        "composition_sha256": sha256_file(LOCKS[composition]),
        "source_commit": None,
        "validation_scope": scope,
        "status": "PASS",
        "started_at": iso(finished - timedelta(minutes=10)),
        "finished_at": iso(finished),
        "environment": {"name": "fixture", "kind": check["environment_kinds"][0]},
        "events": [],
        "assertions": [{"id": "A1", "requirement": "fixture", "status": "PASS", "expected": True, "observed": True}],
        "cleanup": {"status": "NOT_NEEDED"},
        "artifacts": [{"path": p, "sha256": sha256_file(ROOT / p)} for p in check.get("artifacts", [])],
        "limitations": ["synthetic release-gate fixture; not evidence of anything"],
    }
    if scope == "integration-validated":
        rec["integration_subtype"] = SUBTYPE.get(check["kind"], "cpu-gateway")
    return rec


def set_path(obj: dict, dotted: str, value: Any) -> None:
    keys = dotted.split(".")
    for k in keys[:-1]:
        obj = obj[k]
    obj[keys[-1]] = value


def materialize(scenario: dict[str, Any], out: Path) -> None:
    policy = load_policy(POLICY, CLASSES, SCHEMAS)
    comp, env = scenario["composition"], scenario["environment"]
    ctx = Context(policy, comp, sha256_file(LOCKS[comp]), env, NOW, ROOT)
    records: dict[str, list[dict]] = {}
    if scenario.get("start", "all-pass") == "all-pass" and comp in policy.raw["requirements"]:
        for cid in required_ids(ctx, scenario["classes"]):
            records[cid] = [passing_record(policy.catalog[cid], comp, NOW - timedelta(hours=1))]
    files: list[tuple[str, str]] = []
    for m in scenario.get("mutations", []):
        op, cid = m["op"], m.get("check")
        if op == "drop":
            records.pop(cid)
        elif op == "set":
            for r in records[cid]:
                set_path(r, m["field"], m["value"])
        elif op == "age":
            for r in records[cid]:
                r["finished_at"] = iso(NOW - timedelta(hours=m["hours"]))
                r["started_at"] = iso(NOW - timedelta(hours=m["hours"], minutes=10))
        elif op == "add":
            extra = passing_record(policy.catalog[cid], comp, NOW - timedelta(hours=m.get("age_hours", 1)))
            for field, value in m.get("fields", {}).items():
                set_path(extra, field, value)
            records.setdefault(cid, []).append(extra)
        elif op == "duplicate":
            records[cid].append(copy.deepcopy(records[cid][0]))
        elif op == "write-raw":
            files.append((m["name"], m["content"]))
        else:
            raise ValueError(f"unknown mutation {op}")
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    for recs in records.values():
        for r in recs:
            n += 1
            (out / f"{n:03d}-{r['check_id']}.json").write_text(json.dumps(r, indent=2))
    for name, content in files:
        (out / name).write_text(content)


def scenarios() -> list[tuple[str, dict]]:
    base = Path(__file__).parent / "fixtures" / "scenarios"
    return [(p.stem, yaml.safe_load(p.read_text())) for p in sorted(base.glob("*.yaml"))]
