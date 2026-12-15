"""Typed vocabulary shared by the runner, the adapters and the aggregator.

The verdicts and exit codes are the mission specification's section 7.2. The
event names are the `event.type` enum of schemas/evidence-result.schema.json.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any


class Verdict(str, enum.Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    ERROR = "ERROR"
    INCONCLUSIVE = "INCONCLUSIVE"
    SKIPPED = "SKIPPED"
    NOT_RUN = "NOT_RUN"


# Exit codes of `failure-runner run`. NOT_RUN is not in the specification's
# per-run table (it has no successful execution); it gets its own nonzero code
# so a caller can never read it as success.
EXIT_CODES: dict[Verdict, int] = {
    Verdict.PASS: 0,
    Verdict.FAIL: 1,
    Verdict.ERROR: 2,
    Verdict.INCONCLUSIVE: 3,
    Verdict.SKIPPED: 4,
    Verdict.NOT_RUN: 5,
}


class AssertionStatus(str, enum.Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    ERROR = "ERROR"
    INCONCLUSIVE = "INCONCLUSIVE"


class CleanupStatus(str, enum.Enum):
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    NOT_NEEDED = "NOT_NEEDED"
    NOT_ATTEMPTED = "NOT_ATTEMPTED"


EVENT_TYPES = (
    "environment_verified",
    "state_captured",
    "load_ready",
    "baseline_qualified",
    "injection_started",
    "fault_confirmed",
    "observation_started",
    "observation_finished",
    "restore_started",
    "fault_cleared",
    "service_recovered",
    "load_finished",
    "cleanup_verified",
    "cleanup_failed",
    "error",
)


@dataclass
class AssertionResult:
    """One executable check of one contract requirement.

    `requirement` must point at an assertion declared in the failure contract,
    as failure-contract.yaml#<exercise>/assertions/<id>. The lifecycle checks
    the mapping one-to-one (F43).
    """

    id: str
    requirement: str
    status: AssertionStatus
    expected: Any
    observed: Any
    evidence_ref: str | None = None

    def to_record(self) -> dict[str, Any]:
        record: dict[str, Any] = {
            "id": self.id,
            "requirement": self.requirement,
            "status": self.status.value,
            "expected": self.expected,
            "observed": self.observed,
        }
        if self.evidence_ref:
            record["evidence_ref"] = self.evidence_ref
        return record


class RunnerError(Exception):
    """An error of the runner, the environment, a query or a proof (ERROR)."""


class AuthorizationError(RunnerError):
    """The sandbox guard refused the target. Nothing may be mutated."""


class PreconditionUnmet(Exception):
    """An exercise prerequisite is absent in this environment.

    `required` decides the verdict: a required exercise whose prerequisite is
    missing is NOT_RUN and holds promotion; an optional one is SKIPPED.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Inconclusive(Exception):
    """The evidence is insufficient or ambiguous (INCONCLUSIVE)."""


@dataclass
class Proof:
    """Independent evidence that a fault is in place, or that it is cleared."""

    confirmed: bool
    detail: str
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class Preflight:
    ok: bool
    reason: str = ""
    checks: list[dict[str, Any]] = field(default_factory=list)
