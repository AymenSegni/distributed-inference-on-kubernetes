"""The adapter contract every exercise implements, and the context it gets.

An adapter is one Python module under operations/exercises/, named in the
failure contract. The runner loads only modules the contract names, from
inside the repository, and records each module's SHA-256 in the evidence.

Phases, in the order the runner calls them (mission specification 7.1):

    preflight        read-only prerequisites; raise PreconditionUnmet
    capture_state    read-only snapshot of everything the fault will modify
    inject           register a compensation, then mutate through ctx.kube.operate
    prove            one independent check that the fault is in effect (polled)
    observe          called every poll during the fault window; record samples;
                     raise FaultNotHeld if the fault stopped on its own
    prove_cleared    one check that the original state is back (polled)
    evaluate         return one AssertionResult per declared contract assertion
                     that is not a runner assertion

Adapters never sleep on their own and never call kubectl directly.
"""

from __future__ import annotations

import importlib.util
import re
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

from .clock import Clock, iso
from .compensation import CompensationRegistry
from .envfile import LabEnvironment
from .evidence import EvidenceDir, sha256_file
from .kube import Kube
from .load import LoadGenerator, LoadProfile, RequestRecord
from .model import AssertionResult, AssertionStatus, Proof, RunnerError
from .prometheus import PrometheusClient


class FaultNotHeld(Exception):
    """The injected fault ended before the declared window did."""


@dataclass
class ExerciseContext:
    exercise: dict[str, Any]
    tier: str
    tier_spec: dict[str, Any]
    timing: dict[str, Any]
    env: LabEnvironment
    kube: Kube
    prom: PrometheusClient | None
    clock: Clock
    compensations: CompensationRegistry
    evidence: EvidenceDir
    load: LoadGenerator
    profile: LoadProfile
    marks: dict[str, float] = field(default_factory=dict)
    state: dict[str, Any] = field(default_factory=dict)
    compound_faults: list[str] = field(default_factory=list)
    requirement_ref: Callable[[str], str] = lambda aid: aid

    @property
    def exercise_id(self) -> str:
        return self.exercise["id"]

    def observe(self, kind: str, data: dict[str, Any]) -> None:
        """Record one observation sample with UTC and monotonic time."""
        self.evidence.append("observations", {
            "kind": kind, "utc": iso(self.clock.utc_now()), "monotonic_s": round(self.clock.monotonic(), 3), **data,
        })

    def flag_compound_fault(self, description: str) -> None:
        if description not in self.compound_faults:
            self.compound_faults.append(description)
            self.observe("compound_fault", {"description": description})

    def assertion(self, aid: str, status: AssertionStatus, expected: Any, observed: Any,
                  evidence_ref: str | None = None) -> AssertionResult:
        return AssertionResult(id=aid, requirement=self.requirement_ref(aid), status=status,
                               expected=expected, observed=observed, evidence_ref=evidence_ref)

    def requests(self) -> list[RequestRecord]:
        return self.load.snapshot()


class Adapter:
    """Base class. Subclasses set exercise_id and implement the phases."""

    exercise_id: str = ""
    needs_prometheus: bool = False
    rto_reference: str = "restore_started"   # or injection_started for self-healing faults

    def preflight(self, ctx: ExerciseContext) -> None:
        return None

    def capture_state(self, ctx: ExerciseContext) -> dict[str, Any]:
        return {}

    def inject(self, ctx: ExerciseContext) -> None:
        raise NotImplementedError

    def prove(self, ctx: ExerciseContext) -> Proof:
        raise NotImplementedError

    def observe(self, ctx: ExerciseContext) -> None:
        return None

    def prove_cleared(self, ctx: ExerciseContext) -> Proof:
        raise NotImplementedError

    def evaluate(self, ctx: ExerciseContext) -> list[AssertionResult]:
        raise NotImplementedError


ADAPTER_FILE = re.compile(r"^operations/exercises/[a-z][a-z0-9_]*\.py$")


@dataclass
class LoadedAdapter:
    adapter: Adapter
    path: Path
    sha256: str
    module: ModuleType


def load_adapter(root: Path, relative: str, exercise_id: str) -> LoadedAdapter:
    if not ADAPTER_FILE.match(relative):
        raise RunnerError(f"adapter path {relative!r} is not under operations/exercises/")
    path = (root / relative).resolve()
    if root.resolve() not in path.parents or not path.is_file():
        raise RunnerError(f"adapter {relative!r} is not a file inside the repository")
    name = f"di_exercise_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RunnerError(f"cannot load adapter {relative}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    factory = getattr(module, "ADAPTER", None)
    if factory is None:
        raise RunnerError(f"adapter {relative} defines no ADAPTER")
    adapter = factory() if isinstance(factory, type) else factory
    if not isinstance(adapter, Adapter) or adapter.exercise_id != exercise_id:
        raise RunnerError(f"adapter {relative} does not implement exercise {exercise_id!r}")
    return LoadedAdapter(adapter=adapter, path=path, sha256=sha256_file(path), module=module)


# Helpers shared by adapters -------------------------------------------------


def condition(obj: dict[str, Any] | None, cond_type: str) -> str | None:
    for item in ((obj or {}).get("status") or {}).get("conditions") or []:
        if item.get("type") == cond_type:
            return item.get("status")
    return None


def pod_ready(pod: dict[str, Any]) -> bool:
    return condition(pod, "Ready") == "True" and not (pod.get("metadata") or {}).get("deletionTimestamp")


def label_selector(labels: dict[str, str]) -> str:
    return ",".join(f"{k}={v}" for k, v in sorted(labels.items()))
