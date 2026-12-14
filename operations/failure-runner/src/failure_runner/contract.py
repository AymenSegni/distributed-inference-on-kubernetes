"""Load and query operations/failure-contract.yaml, validated by its JSON Schema.

Beyond the schema, `check_contract` enforces the cross-references a JSON
Schema cannot express: unique exercise and assertion IDs, existing profiles,
adapter and procedure paths inside the repository, required exercises that
are not implemented carrying a reason, and every implemented tier declaring
the runner's recovery assertions.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema
import yaml

CONTRACT_PATH = Path("operations/failure-contract.yaml")
CONTRACT_SCHEMA = Path("schemas/failure-contract.schema.json")
RESULT_SCHEMA = Path("schemas/evidence-result.schema.json")
ALLOWLIST_SCHEMA = Path("schemas/sandbox-allowlist.schema.json")
PLAN_SCHEMA = Path("schemas/failure-run-plan.schema.json")
REGISTRY = Path("compositions/registry.yaml")
ADAPTER_PATH = re.compile(r"^operations/exercises/[a-z][a-z0-9_]*\.py$")
RUNNER_ASSERTION_KINDS = {"runner-recovery", "runner-rto"}


class ContractError(Exception):
    pass


def find_repo_root(start: Path) -> Path:
    for candidate in [start, *start.parents]:
        if (candidate / CONTRACT_SCHEMA).is_file() and (candidate / REGISTRY).is_file():
            return candidate
    raise ContractError(f"no repository root (with {CONTRACT_SCHEMA} and {REGISTRY}) above {start}")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Contract:
    root: Path
    data: dict[str, Any]
    sha256: str

    @property
    def version(self) -> str:
        return str(self.data["contract_version"])

    def exercises(self) -> list[dict[str, Any]]:
        return list(self.data["exercises"])

    def exercise(self, exercise_id: str) -> dict[str, Any]:
        for item in self.data["exercises"]:
            if item["id"] == exercise_id:
                return item
        raise ContractError(f"exercise {exercise_id!r} is not in the failure contract")

    def profile(self, profile_id: str) -> dict[str, Any]:
        for item in self.data["profiles"]:
            if item["id"] == profile_id:
                return item
        raise ContractError(f"profile {profile_id!r} is not in the failure contract")

    def tier(self, exercise_id: str, tier: str) -> dict[str, Any] | None:
        return self.exercise(exercise_id)["tiers"].get(tier)

    def timing(self, exercise_id: str, tier: str) -> dict[str, Any]:
        base = json.loads(json.dumps(self.data["timing_defaults"][tier]))
        spec = self.tier(exercise_id, tier) or {}
        for key, value in (spec.get("timing") or {}).items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                base[key].update(value)
            else:
                base[key] = value
        return base

    def applicability(self, exercise_id: str, composition: str) -> str:
        return self.exercise(exercise_id)["compositions"].get(composition, "not-declared")

    def planned(self, composition: str, tier: str, only: list[str] | None = None) -> list[dict[str, Any]]:
        """Exercises in scope for a composition and tier, with their required flag and status."""
        rows = []
        for item in self.data["exercises"]:
            if only and item["id"] not in only:
                continue
            spec = item["tiers"].get(tier)
            if spec is None:
                continue
            applicability = item["compositions"].get(composition, "not-declared")
            required = bool(spec["required"]) and applicability == "applicable"
            rows.append({
                "exercise_id": item["id"],
                "category": item["category"],
                "required": required,
                "applicability": applicability,
                "status": spec["status"],
                "adapter": spec.get("adapter"),
                "procedure": spec.get("procedure"),
                "profile": spec.get("profile"),
                "reason": spec.get("reason"),
                "assertions": [a["id"] for a in spec.get("assertions", [])],
            })
        if only:
            missing = set(only) - {r["exercise_id"] for r in rows}
            if missing:
                raise ContractError(f"exercises not in the contract for tier {tier}: {sorted(missing)}")
        return rows

    def requirement_ref(self, exercise_id: str, tier: str, assertion_id: str) -> str:
        return f"{CONTRACT_PATH}#{exercise_id}/tiers/{tier}/assertions/{assertion_id}"


def load_contract(root: Path) -> Contract:
    path = root / CONTRACT_PATH
    raw = path.read_bytes()
    data = yaml.safe_load(raw)
    schema = json.loads((root / CONTRACT_SCHEMA).read_text(encoding="utf-8"))
    try:
        jsonschema.validate(data, schema)
    except jsonschema.ValidationError as exc:
        where = "/".join(str(p) for p in exc.absolute_path)
        raise ContractError(f"{CONTRACT_PATH} does not match its schema at {where}: {exc.message}") from exc
    contract = Contract(root=root, data=data, sha256=sha256_bytes(raw))
    problems = check_contract(contract)
    if problems:
        raise ContractError("; ".join(problems))
    return contract


def check_contract(contract: Contract) -> list[str]:
    problems: list[str] = []
    data = contract.data
    ids = [e["id"] for e in data["exercises"]]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        problems.append(f"duplicate exercise id {dup}")
    profiles = {p["id"] for p in data["profiles"]}
    deps = {d["id"] for d in data["dependencies"]}
    for exercise in data["exercises"]:
        eid = exercise["id"]
        if exercise["dependency"] not in deps:
            problems.append(f"{eid}: unknown dependency {exercise['dependency']}")
        for tier, spec in exercise["tiers"].items():
            if tier not in data["timing_defaults"] and spec["status"] == "implemented":
                problems.append(f"{eid}/{tier}: no timing defaults for tier")
            aids = [a["id"] for a in spec.get("assertions", [])]
            for dup in sorted({a for a in aids if aids.count(a) > 1}):
                problems.append(f"{eid}/{tier}: duplicate assertion id {dup}")
            if spec["status"] == "implemented":
                adapter = spec.get("adapter")
                if not adapter or not ADAPTER_PATH.match(adapter) or not (contract.root / adapter).is_file():
                    problems.append(f"{eid}/{tier}: implemented but adapter {adapter!r} is not a file under operations/exercises/")
                if spec.get("profile") not in profiles:
                    problems.append(f"{eid}/{tier}: unknown profile {spec.get('profile')!r}")
                kinds = {a["kind"] for a in spec.get("assertions", [])}
                if not RUNNER_ASSERTION_KINDS <= kinds:
                    problems.append(f"{eid}/{tier}: implemented tiers must declare runner-recovery and runner-rto assertions")
                if not any(k not in RUNNER_ASSERTION_KINDS for k in kinds):
                    problems.append(f"{eid}/{tier}: no exercise-specific assertion")
            elif not spec.get("reason"):
                problems.append(f"{eid}/{tier}: status {spec['status']} needs a reason")
            procedure = spec.get("procedure")
            if procedure:
                file_part = procedure.split("#", 1)[0]
                if not (contract.root / file_part).is_file():
                    problems.append(f"{eid}/{tier}: procedure {procedure} does not exist")
    return problems
