"""Write evidence records in the common result schema (schemas/evidence-result.schema.json).

Provenance: composed for DI-OPERATE-01 (F50, F51). Validation status:
static-validated (test_evidence.py validates every status this module writes).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = ROOT / "schemas" / "evidence-result.schema.json"
LOCKS = {
    "B0": ROOT / "compositions" / "b0-build-baseline.lock.yaml",
    "B1": ROOT / "compositions" / "b1-operating-target.lock.yaml",
    "B3": ROOT / "compositions" / "b3-upgrade-candidate.lock.yaml",
}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_commit() -> str | None:
    env = os.environ.get("DI_SOURCE_COMMIT")
    if env:
        return env
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
        return out.stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


@dataclass
class Assertion:
    id: str
    requirement: str
    status: str
    expected: Any
    observed: Any

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "requirement": self.requirement, "status": self.status, "expected": self.expected, "observed": self.observed}


@dataclass
class Record:
    check_id: str
    composition_id: str = "B1"
    validation_scope: str = "integration-validated"
    integration_subtype: str | None = "cpu-gateway"
    environment_kind: str = "kind-cpu"
    environment_name: str = "cpu-lab"
    started_at: str = field(default_factory=now)
    assertions: list[Assertion] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    artifacts: list[Path] = field(default_factory=list)

    def check(self, aid: str, requirement: str, expected: Any, observed: Any, ok: bool) -> bool:
        self.assertions.append(Assertion(aid, requirement, "PASS" if ok else "FAIL", expected, observed))
        return ok

    def finish(self, status: str | None = None, reason: str | None = None) -> dict[str, Any]:
        if status is None:
            status = "PASS" if self.assertions and all(a.status == "PASS" for a in self.assertions) else "FAIL"
        not_run = status == "NOT_RUN"
        rec: dict[str, Any] = {
            "schema_version": 1,
            "run_id": f"{self.check_id[:40]}-{uuid.uuid4().hex[:12]}",
            "check_kind": "security",
            "check_id": self.check_id,
            "composition_id": self.composition_id,
            "composition_sha256": None if not_run else sha256_file(LOCKS[self.composition_id]),
            "source_commit": source_commit(),
            "validation_scope": self.validation_scope,
            "status": status,
            "started_at": None if not_run else self.started_at,
            "finished_at": None if not_run else now(),
            "environment": {"name": self.environment_name, "kind": self.environment_kind},
            "events": [],
            "assertions": [] if not_run else [a.to_json() for a in self.assertions],
            "cleanup": {"status": "NOT_NEEDED"},
            "artifacts": [{"path": str(p.relative_to(ROOT)), "sha256": sha256_file(p)} for p in self.artifacts],
            "limitations": self.limitations
            or ["CPU gateway integration with synthetic identities and payloads; proves no GPU cache isolation."],
        }
        if self.validation_scope == "integration-validated":
            rec["integration_subtype"] = self.integration_subtype
        if reason:
            rec["status_reason"] = reason
        return rec


def write(record: dict[str, Any], directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", record["run_id"])
    path = directory / f"{safe}.json"
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    return path
