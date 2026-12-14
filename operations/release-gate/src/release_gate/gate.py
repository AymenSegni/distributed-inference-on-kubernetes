"""Decide PROMOTE_ELIGIBLE, REJECT or HOLD for one change from evidence records.

Spec 9.4: the gate consumes schema-validated evidence (schemas/
evidence-result.schema.json), not CI status. It checks lock identity, scope,
environment kind, status, freshness, artifact digests and the complete required
set from operations/release-policy.yaml for the change's classes
(operations/change-classes.yaml). Missing or invalid evidence holds. A CPU pass
never satisfies a GPU requirement. The gate starts nothing.

Provenance: composed for DI-OPERATE-01 (F05, F15, F51). Validation status:
static-validated (tests/).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jsonschema
import yaml

SCOPES = ["source-derived", "design", "static-validated", "integration-validated", "gpu-validated", "production-observed"]
# Which environment kinds can produce a record of a given scope at all.
SCOPE_ENV_KINDS = {
    "integration-validated": {"kind-cpu", "gpu-lab", "production"},
    "gpu-validated": {"gpu-lab", "production"},
    "production-observed": {"production"},
}
FUTURE_SKEW = timedelta(minutes=5)


class InputError(Exception):
    """The gate cannot evaluate: bad policy, unknown class or composition, unreadable lock."""


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise InputError(f"{path}: {exc}") from exc


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp without time zone")
    return dt.astimezone(UTC)


def _validator(schema_path: Path) -> jsonschema.Draft202012Validator:
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    return jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())


@dataclass
class Policy:
    raw: dict[str, Any]
    sha256: str
    catalog: dict[str, dict[str, Any]]
    classes: dict[str, dict[str, Any]]

    @property
    def id(self) -> str:
        return self.raw["policy_id"]


def load_policy(policy_path: Path, classes_path: Path, schemas_dir: Path) -> Policy:
    raw = load_yaml(policy_path)
    classes_doc = load_yaml(classes_path)
    for doc, schema in ((raw, "release-policy.schema.json"), (classes_doc, "change-classes.schema.json")):
        errors = sorted(_validator(schemas_dir / schema).iter_errors(doc), key=lambda e: list(e.path))
        if errors:
            e = errors[0]
            raise InputError(f"{schema}: {'/'.join(map(str, e.path)) or '<root>'}: {e.message}")
    catalog: dict[str, dict[str, Any]] = {}
    for check in raw["checks"]:
        if check["id"] in catalog:
            raise InputError(f"policy: check {check['id']} listed twice")
        catalog[check["id"]] = check
    classes = {c["id"]: c for c in classes_doc["classes"]}
    if len(classes) != len(classes_doc["classes"]):
        raise InputError("change classes: duplicate id")
    for comp, by_class in raw["requirements"].items():
        for cls, by_env in by_class.items():
            if cls != "always" and cls not in classes:
                raise InputError(f"policy: requirements.{comp}.{cls} names an unknown change class")
            for env, ids in by_env.items():
                if env not in raw["environments"]:
                    raise InputError(f"policy: requirements.{comp}.{cls}.{env}: unknown environment")
                for cid in ids:
                    if cid not in catalog:
                        raise InputError(f"policy: requirements.{comp}.{cls}.{env}: unknown check {cid}")
        for env, comps in raw["promotable"].items():
            if comp in comps:
                for cls in ["always", *classes]:
                    if env not in by_class.get(cls, {}):
                        raise InputError(f"policy: {comp} is promotable to {env} but requirements.{comp}.{cls}.{env} is missing")
    for comps in raw["promotable"].values():
        for comp in comps:
            if comp not in raw["requirements"]:
                raise InputError(f"policy: {comp} is promotable but has no requirements")
    for opt in raw["optional"]:
        if opt["id"] not in catalog:
            raise InputError(f"policy: optional check {opt['id']} is unknown")
    for check in catalog.values():
        if check["min_scope"] == "gpu-validated" and set(check["environment_kinds"]) - {"gpu-lab", "production"}:
            raise InputError(f"policy: GPU check {check['id']} admits a non-GPU environment kind")
    return Policy(raw, sha256_file(policy_path), catalog, classes)


@dataclass
class Evidence:
    path: str
    record: dict[str, Any] | None
    problems: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return self.record is not None and not self.problems

    def key(self) -> tuple[str, str] | None:
        if isinstance(self.record, dict):
            return (str(self.record.get("check_kind")), str(self.record.get("check_id")))
        return None

    def finished(self) -> datetime:
        try:
            return parse_time(self.record.get("finished_at")) or parse_time(self.record.get("started_at")) or datetime.min.replace(tzinfo=UTC)
        except (ValueError, AttributeError):
            return datetime.min.replace(tzinfo=UTC)


def load_evidence(dirs: list[Path], schema_path: Path, now: datetime) -> tuple[list[Evidence], list[dict[str, str]]]:
    validator = _validator(schema_path)
    items: list[Evidence] = []
    issues: list[dict[str, str]] = []
    for d in dirs:
        for path in sorted(Path(d).rglob("*.json")):
            try:
                rec = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                items.append(Evidence(str(path), None, [f"unreadable: {type(exc).__name__}"]))
                issues.append({"code": "invalid-record", "detail": f"{path}: unreadable JSON"})
                continue
            ev = Evidence(str(path), rec)
            for err in validator.iter_errors(rec):
                ev.problems.append(f"schema: {'/'.join(map(str, err.path)) or '<root>'}: {err.message[:200]}")
            if isinstance(rec, dict) and not ev.problems:
                ev.problems += consistency(rec, now)
            if ev.problems:
                issues.append({"code": "invalid-record", "detail": f"{path}: {ev.problems[0]}"})
            items.append(ev)
    by_run: dict[str, list[Evidence]] = {}
    for ev in items:
        if isinstance(ev.record, dict) and "run_id" in ev.record:
            by_run.setdefault(str(ev.record["run_id"]), []).append(ev)
    for run_id, group in by_run.items():
        if len(group) > 1:
            for ev in group:
                ev.problems.append(f"duplicate run_id {run_id}")
            issues.append({"code": "duplicate-run-id", "detail": f"{run_id}: {len(group)} records; all disregarded"})
    return items, issues


def consistency(rec: dict[str, Any], now: datetime) -> list[str]:
    problems = []
    if rec["composition_id"] == "B2":
        problems.append("claims B2, which is not instantiated")
    kinds = SCOPE_ENV_KINDS.get(rec["validation_scope"])
    if kinds and rec["environment"]["kind"] not in kinds:
        problems.append(f"scope {rec['validation_scope']} cannot come from environment kind {rec['environment']['kind']}")
    try:
        started, finished = parse_time(rec["started_at"]), parse_time(rec["finished_at"])
    except ValueError as exc:
        return [*problems, f"bad timestamp: {exc}"]
    if finished and finished > now + FUTURE_SKEW:
        problems.append("finished_at is in the future")
    if started and finished and finished < started:
        problems.append("finished_at precedes started_at")
    return problems


@dataclass
class Context:
    policy: Policy
    composition_id: str
    composition_sha256: str
    environment: str
    now: datetime
    repo_root: Path


def _ineligible(ev: Evidence, check: dict[str, Any], ctx: Context) -> str | None:
    rec = ev.record
    if rec["composition_id"] != ctx.composition_id:
        return "other-composition"
    if rec["status"] == "NOT_RUN":
        return None  # eligible as a hold: the latest-status rule holds it
    if rec["composition_sha256"] != ctx.composition_sha256:
        return "composition-hash-mismatch"
    if SCOPES.index(rec["validation_scope"]) < SCOPES.index(check["min_scope"]):
        return "insufficient-scope"
    if rec["environment"]["kind"] not in check["environment_kinds"]:
        return "environment-kind-not-allowed"
    max_age = check.get("max_age_hours") or ctx.policy.raw["freshness_hours"].get(check["min_scope"])
    if max_age and ctx.now - ev.finished() > timedelta(hours=max_age):
        return "stale"
    listed = {a["path"]: a["sha256"] for a in rec["artifacts"]}
    for path, digest in listed.items():
        target = ctx.repo_root / path
        if target.is_file() and sha256_file(target) != digest:
            return "artifact-digest-mismatch"
    for path in check.get("artifacts", []):
        target = ctx.repo_root / path
        if path not in listed or not target.is_file() or sha256_file(target) != listed[path]:
            return "artifact-unbound"
    return None


def required_ids(ctx: Context, change_classes: list[str]) -> list[str]:
    reqs = ctx.policy.raw["requirements"][ctx.composition_id]
    ids: list[str] = []
    for cls in ["always", *change_classes]:
        for cid in reqs.get(cls, {}).get(ctx.environment, []):
            if cid not in ids:
                ids.append(cid)
    return ids


def evaluate(
    policy: Policy,
    *,
    composition_id: str,
    lock_path: Path,
    registry_path: Path,
    environment: str,
    change_classes: list[str],
    evidence: list[Evidence],
    evidence_issues: list[dict[str, str]],
    now: datetime,
    repo_root: Path,
) -> dict[str, Any]:
    if environment not in policy.raw["environments"]:
        raise InputError(f"unknown environment {environment}")
    if not change_classes:
        raise InputError("at least one change class is required")
    for cls in change_classes:
        if cls not in policy.classes:
            raise InputError(f"unknown change class {cls}")
    registry = load_yaml(registry_path)
    entry = next((c for c in registry.get("compositions", []) if c.get("id") == composition_id), None)
    if entry is None:
        raise InputError(f"composition {composition_id} is not in the registry")
    issues = list(evidence_issues)
    blocking_reject = False
    if not entry.get("lock"):
        raise InputError(f"composition {composition_id} has no lock file (status {entry.get('status')})")
    if Path(entry["lock"]).name != Path(lock_path).name:
        raise InputError(f"lock {lock_path} is not the registered lock {entry['lock']} of {composition_id}")
    try:
        lock_sha = sha256_file(lock_path)
    except OSError as exc:
        raise InputError(f"lock unreadable: {exc}") from exc

    if composition_id not in policy.raw["promotable"].get(environment, []):
        issues.append({"code": "composition-not-promotable", "detail": f"{composition_id} ({entry.get('status')}) may not be promoted to {environment}"})
        blocking_reject = True
    for cls in change_classes:
        if policy.classes[cls].get("promotable") is False:
            issues.append({"code": "class-not-promotable", "detail": f"change class {cls}: {policy.classes[cls]['what_happens']}"})
            blocking_reject = True

    ctx = Context(policy, composition_id, lock_sha, environment, now, repo_root)
    results = []
    if not blocking_reject:
        optional = {o["id"] for o in policy.raw["optional"] if environment in o["environments"]}
        for cid in required_ids(ctx, change_classes):
            check = policy.catalog[cid]
            key = (check["kind"], check.get("match_id", cid))
            matching = [ev for ev in evidence if ev.key() == key]
            eligible, reasons = [], []
            for ev in matching:
                if not ev.valid:
                    reasons.append("duplicate-run-id" if any("duplicate" in p for p in ev.problems) else "invalid-record")
                    continue
                why = _ineligible(ev, check, ctx)
                if why:
                    reasons.append(why)
                else:
                    eligible.append(ev)
            run_ids = [ev.record["run_id"] for ev in eligible]
            label = f"{check['kind']}:{cid}"
            if any(ev.record["status"] == "FAIL" for ev in eligible):
                outcome, reason = "FAILED", "an eligible record failed"
            elif eligible:
                latest = max(eligible, key=lambda ev: ev.finished())
                status = latest.record["status"]
                outcome, reason = ("SATISFIED", "latest eligible record passed") if status == "PASS" else ("HELD", f"latest eligible record is {status}")
            elif not matching and cid in optional:
                outcome, reason = "OPTIONAL_ABSENT", "optional: " + next(o["reason"] for o in policy.raw["optional"] if o["id"] == cid)
            elif not matching:
                outcome, reason = "HELD", "missing"
            else:
                outcome, reason = "HELD", "no eligible record: " + ", ".join(sorted(set(reasons)))
            results.append({"check": label, "outcome": outcome, "reason": reason, "run_ids": run_ids})

    unreadable = [ev.path for ev in evidence if not isinstance(ev.record, dict)]
    if unreadable and not blocking_reject:
        results.append({
            "check": "evidence:unreadable",
            "outcome": "HELD",
            "reason": f"{len(unreadable)} unreadable record file(s) may hide required evidence",
            "run_ids": [],
        })

    if blocking_reject or any(r["outcome"] == "FAILED" for r in results):
        decision = "REJECT"
    elif any(r["outcome"] == "HELD" for r in results):
        decision = "HOLD"
    else:
        decision = "PROMOTE_ELIGIBLE"
    approvers = sorted({a for cls in change_classes for a in policy.classes[cls]["approval"]})
    return {
        "schema_version": 1,
        "decision": decision,
        "composition_id": composition_id,
        "composition_sha256": lock_sha,
        "environment": environment,
        "change_classes": change_classes,
        "policy": {"id": policy.id, "version": policy.raw["policy_version"], "sha256": policy.sha256},
        "evaluated_at": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "requirements": results,
        "issues": issues,
        "requires_human_approval": bool(policy.raw["environments"][environment]["human_approval"]),
        "approvers": approvers,
    }
