"""Run one exercise: authorize, load, qualify, inject, prove, observe, restore,
recover, clean up, and always emit a result.

Event sequence (mission specification 7.1), with UTC and monotonic times:

    environment_verified   sandbox identity checked against the allowlist
    state_captured         effective composition and original state recorded
    load_ready             requests actually issued and answered
    baseline_qualified     minimum samples, in-bound ratio, positive goodput
    injection_started      the adapter's mutation was accepted
    fault_confirmed        independent proof that the fault is in effect
    observation_started / observation_finished   the declared fault window
    restore_started        compensations begin
    fault_cleared          restoration verified by an independent check
    service_recovered      service-level recovery criteria met (analysis.py)
    load_finished          load stopped, in-flight requests drained or censored
    cleanup_verified / cleanup_failed   final, idempotent compensation pass
    error                  any runner, environment, query or proof error

Every phase has a bounded timeout from the contract. A missing proof stops
the evaluation of fault survival. A failed baseline stops the exercise before
injection. Errors are kept in order: the first is the primary error, later
ones are secondary and never replace it. Whatever happens, the load is
stopped, the compensations run, and a result record is written.
"""

from __future__ import annotations

import json
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import jsonschema

from .adapter import Adapter, ExerciseContext, FaultNotHeld
from .analysis import (
    BaselineCriteria,
    RecoveryCriteria,
    assign_populations,
    crossed_boundaries,
    error_budget,
    find_recovery,
    population_summary,
    qualify_baseline,
)
from .clock import Cancelled, Clock, iso
from .compensation import CompensationRegistry
from .contract import RUNNER_ASSERTION_KINDS, Contract
from .envfile import LabEnvironment
from .evidence import EvidenceDir
from .kube import Kube
from .load import LoadGenerator, LoadProfile
from .model import (
    AssertionResult,
    AssertionStatus,
    AuthorizationError,
    CleanupStatus,
    Inconclusive,
    PreconditionUnmet,
    Proof,
    RunnerError,
    Verdict,
)
from .prometheus import PrometheusClient
from .sandbox import SandboxGuard


@dataclass
class RunInputs:
    root: Path
    contract: Contract
    composition_id: str
    composition_sha256: str               # SHA-256 of the lock file; a composition without a lock cannot run
    source_commit: str | None
    source_dirty: bool
    tier: str
    run_id: str
    environment_name: str
    environment_kind: str
    env: LabEnvironment
    kube: Kube
    guard: SandboxGuard | None
    prom: PrometheusClient | None
    clock: Clock
    load_factory: Callable[[LoadProfile], LoadGenerator]
    results_root: Path
    capture: Callable[[], dict[str, Any]] | None = None   # effective composition capture
    allow_composition_drift: bool = False


class GuardedKube:
    """The cluster view adapters get: reads pass through; each mutation needs a compensation registered first."""

    def __init__(self, kube: Kube, compensations: CompensationRegistry) -> None:
        self._kube = kube
        self._compensations = compensations
        self.context = getattr(kube, "context", "")
        self.mutations = 0

    def get(self, resource: str, name: str, namespace: str | None) -> dict[str, Any] | None:
        return self._kube.get(resource, name, namespace)

    def list(self, resource: str, namespace: str | None, selector: str | None = None) -> list[dict[str, Any]]:
        return self._kube.list(resource, namespace, selector)

    def server_version(self) -> dict[str, Any]:
        return self._kube.server_version()

    def operate(self, op: dict[str, Any]) -> None:
        if len(self._compensations.items) <= self.mutations:
            raise RunnerError(f"adapter attempted {op.get('op')} before registering its compensation")
        self.mutations += 1
        self._kube.operate(op)


@dataclass
class Outcome:
    verdict: Verdict
    reason: str
    result_path: Path | None
    record: dict[str, Any]


def decide_verdict(*, not_run: str | None, skipped: str | None, errors: list[str], inconclusive: list[str],
                   assertions: list[AssertionResult], cleanup: CleanupStatus) -> tuple[Verdict, str]:
    """The verdict rules of mission specification 7.2, in one pure function."""
    failed = [a.id for a in assertions if a.status is AssertionStatus.FAIL]
    if not_run:
        return Verdict.NOT_RUN, not_run
    if skipped:
        return Verdict.SKIPPED, skipped
    if cleanup is CleanupStatus.FAILED:
        extra = f"; contract assertions also failed: {', '.join(failed)}" if failed else ""
        first = f"; primary error: {errors[0]}" if errors else ""
        return Verdict.ERROR, f"cleanup failed: the environment may still hold the fault{first}{extra}"
    if errors:
        extra = f"; contract assertions also failed: {', '.join(failed)}" if failed else ""
        return Verdict.ERROR, errors[0] + (f" (+{len(errors) - 1} secondary)" if len(errors) > 1 else "") + extra
    errored = [a.id for a in assertions if a.status is AssertionStatus.ERROR]
    if errored:
        return Verdict.ERROR, f"assertions could not be evaluated: {', '.join(errored)}"
    if failed:
        return Verdict.FAIL, f"contract violated: {', '.join(failed)}"
    undecided = [a.id for a in assertions if a.status is AssertionStatus.INCONCLUSIVE]
    if inconclusive or undecided:
        reasons = list(inconclusive) + ([f"inconclusive assertions: {', '.join(undecided)}"] if undecided else [])
        return Verdict.INCONCLUSIVE, "; ".join(reasons)
    if not assertions:
        return Verdict.ERROR, "no assertion was evaluated: an empty result cannot pass"
    if cleanup not in (CleanupStatus.VERIFIED, CleanupStatus.NOT_NEEDED):
        return Verdict.ERROR, f"cleanup status {cleanup.value}: cleanup was not verified"
    return Verdict.PASS, "every required assertion and the cleanup check passed"


class ExerciseRun:
    def __init__(self, inputs: RunInputs, exercise_id: str, adapter: Adapter | None, adapter_sha: str | None,
                 required: bool) -> None:
        self.i = inputs
        self.exercise = inputs.contract.exercise(exercise_id)
        self.exercise_id = exercise_id
        self.spec = inputs.contract.tier(exercise_id, inputs.tier) or {}
        self.adapter = adapter
        self.adapter_sha = adapter_sha
        self.required = required
        self.clock = inputs.clock
        self.events: list[dict[str, Any]] = []
        self.marks: dict[str, float] = {}
        self.errors: list[str] = []
        self.inconclusive: list[str] = []
        self.limitations: list[str] = []
        self.not_run: str | None = None
        self.skipped: str | None = None
        self.started_at: str | None = None
        self.evidence = EvidenceDir(inputs.results_root, inputs.run_id, inputs.composition_id, exercise_id)
        self.cleanup_status = CleanupStatus.NOT_ATTEMPTED
        self.cleanup_detail = ""
        self.assertions: list[AssertionResult] = []
        self.environment_record: dict[str, Any] = {"name": inputs.environment_name, "kind": inputs.environment_kind}
        self.load: LoadGenerator | None = None
        self.ctx: ExerciseContext | None = None
        self.compensations = CompensationRegistry(
            operate=inputs.kube.operate, clock=self.clock,
            ledger=lambda entry: self.evidence.append("compensations", entry),
            poll_s=float((inputs.contract.data["timing_defaults"].get(inputs.tier) or {}).get("poll_interval_s", 2.0)),
        )
        self.kube = GuardedKube(inputs.kube, self.compensations)

    # -- bookkeeping -------------------------------------------------------

    def event(self, kind: str, detail: str = "") -> None:
        record = {"type": kind, "utc": iso(self.clock.utc_now()), "monotonic_s": round(self.clock.monotonic(), 3)}
        if detail:
            record["detail"] = detail[:2000]
        self.events.append(record)
        self.marks.setdefault(kind, self.clock.monotonic())
        self.evidence.append("events", record)

    def error(self, message: str) -> None:
        self.errors.append(message)
        self.event("error", message)

    def poll(self, check: Callable[[], Proof], timeout_s: float, interval_s: float) -> Proof:
        deadline = self.clock.monotonic() + timeout_s
        while True:
            proof = check()
            if proof.confirmed or self.clock.monotonic() >= deadline:
                return proof
            self.clock.sleep(min(interval_s, max(0.0, deadline - self.clock.monotonic())))

    # -- main ----------------------------------------------------------------

    def execute(self) -> Outcome:
        try:
            self._execute()
        except Cancelled:
            self.error("interrupted by SIGINT or SIGTERM")
        except Inconclusive as exc:
            self.inconclusive.append(str(exc))
        except AuthorizationError as exc:
            self.error(f"sandbox authorization refused: {exc}")
        except RunnerError as exc:
            self.error(str(exc))
        except Exception as exc:  # a runner bug must still produce a record
            self.error(f"runner defect {type(exc).__name__}: {exc}")
            self.evidence.write_json("traceback.json", {"traceback": traceback.format_exc().splitlines()[-30:]})
        finally:
            self._teardown()
        return self._emit()

    def _execute(self) -> None:
        i = self.i
        status = self.spec.get("status")
        if status != "implemented" or self.adapter is None:
            reason = self.spec.get("reason") or f"tier {i.tier} status {status}"
            if self.required:
                self.not_run = f"required exercise has no executable adapter for tier {i.tier}: {reason}"
            else:
                self.skipped = f"optional exercise not run in tier {i.tier}: {reason}"
            return
        if i.guard is None:
            raise AuthorizationError("no sandbox guard configured")
        timing = i.contract.timing(self.exercise_id, i.tier)
        identity = i.guard.verify()
        self.environment_record["cluster_identity"] = f"cluster-id={identity.cluster_id}"
        self.started_at = iso(self.clock.utc_now())
        self.event("environment_verified", identity.describe())

        profile = LoadProfile.from_contract(i.contract.profile(self.spec["profile"]))
        self.load = i.load_factory(profile)
        ctx = ExerciseContext(
            exercise=self.exercise, tier=i.tier, tier_spec=self.spec, timing=timing, env=i.env, kube=self.kube,
            prom=i.prom, clock=self.clock, compensations=self.compensations, evidence=self.evidence,
            load=self.load, profile=profile, marks=self.marks,
            requirement_ref=lambda aid: i.contract.requirement_ref(self.exercise_id, i.tier, aid),
        )
        self.ctx = ctx
        adapter = self.adapter
        try:
            if adapter.needs_prometheus and i.prom is None:
                raise PreconditionUnmet("PROMETHEUS_URL is not set in the lab environment file")
            adapter.preflight(ctx)
        except PreconditionUnmet as exc:
            if self.required:
                self.not_run = f"prerequisite absent: {exc.reason}"
            else:
                self.skipped = f"prerequisite absent: {exc.reason}"
            self.event("error", f"precondition unmet: {exc.reason}")
            self.started_at = None
            return

        captured = i.capture() if i.capture else {}
        self.environment_record.update(captured.get("record", {}))
        self.evidence.write_json("environment.json", captured.get("full", {}))
        mismatches = (captured.get("conformance") or {}).get("mismatches") or []
        if mismatches:
            message = f"effective images differ from composition {i.composition_id}: {json.dumps(mismatches)[:600]}"
            if i.allow_composition_drift:
                self.limitations.append(message)
            else:
                raise RunnerError(message)
        for item in (captured.get("conformance") or {}).get("unverifiable") or []:
            self.limitations.append(f"image digest not verifiable against the lock: {json.dumps(item)[:300]}")
        original = adapter.capture_state(ctx)
        ctx.state["original"] = original
        self.evidence.write_json("original-state.json", original)
        self.event("state_captured", f"{len(original)} objects captured")

        # Load ------------------------------------------------------------
        self.load.start()
        self.evidence.write_json("load-config.json", self.load.describe())
        deadline = self.clock.monotonic() + float(timing["load_ready_timeout_s"])
        while True:
            records = self.load.snapshot()
            if any(r.finished for r in records):
                break
            if not self.load.alive():
                raise RunnerError("load generator stopped before any request finished")
            if self.clock.monotonic() >= deadline:
                raise RunnerError(f"no request finished within {timing['load_ready_timeout_s']}s of load start")
            self.clock.sleep(0.5)
        self.event("load_ready", f"{self.load.issued()} requests issued, first finished")

        # Baseline ----------------------------------------------------------
        baseline = BaselineCriteria.from_contract(timing["baseline"])
        base_start = self.marks["load_ready"]
        self.clock.sleep(baseline.duration_s)
        base_end = self.clock.monotonic()
        self._drain_window(base_end, profile)
        metric_failures = adapter_baseline_metrics(adapter, ctx)
        result = qualify_baseline(self.load.snapshot(), profile, baseline, base_start, base_end, metric_failures)
        self.evidence.write_json("baseline.json", result.to_json())
        ctx.state["baseline"] = result
        if not result.qualified:
            self.inconclusive.append("baseline not qualified: " + "; ".join(result.reasons))
            return
        self.event("baseline_qualified", f"{result.stats.finished} requests, goodput {result.stats.goodput_rps:.3f}/s")

        # Inject and prove -------------------------------------------------------
        self.event("injection_started", self.exercise.get("injection", {}).get("method", ""))
        adapter.inject(ctx)
        interval = float(timing["poll_interval_s"])
        proof = self.poll(lambda: adapter.prove(ctx), float(timing["prove_timeout_s"]), interval)
        self.evidence.write_json("injection-proof.json", {"confirmed": proof.confirmed, "detail": proof.detail, "evidence": proof.evidence})
        if not proof.confirmed:
            self.inconclusive.append(f"fault not proven within {timing['prove_timeout_s']}s: {proof.detail}")
            return
        self.event("fault_confirmed", proof.detail)

        # Observe -----------------------------------------------------------------
        self.event("observation_started", f"window {timing['fault_window_s']}s")
        window_end = self.clock.monotonic() + float(timing["fault_window_s"])
        last_issued = self.load.issued()
        stalls = 0
        try:
            while self.clock.monotonic() < window_end:
                adapter.observe(ctx)
                issued = self.load.issued()
                if not self.load.alive():
                    raise Inconclusive("load generator exited during the fault window")
                stalls = stalls + 1 if issued == last_issued else 0
                last_issued = issued
                if stalls * interval > max(5.0, 3.0 / profile.rate_rps):
                    raise Inconclusive("load generator stopped issuing requests during the fault window")
                self.clock.sleep(min(interval, max(0.0, window_end - self.clock.monotonic())))
        except FaultNotHeld as exc:
            self.inconclusive.append(f"fault did not hold for the declared window: {exc}")
        except Inconclusive as exc:
            self.inconclusive.append(str(exc))
        self.event("observation_finished")
        if ctx.compound_faults:
            self.inconclusive.append("unexpected compound fault: " + "; ".join(ctx.compound_faults))

        # Restore -------------------------------------------------------------------
        self.event("restore_started")
        self.compensations.run_all()
        if self.compensations.pending:
            failed = "; ".join(f"{c.id}: {c.detail}" for c in self.compensations.items if c.state != "verified")
            raise RunnerError(f"restoration not verified within {timing['restore_timeout_s']}s: {failed}")
        cleared = self.poll(lambda: adapter.prove_cleared(ctx), float(timing["restore_timeout_s"]), interval)
        self.evidence.write_json("restoration-proof.json", {"confirmed": cleared.confirmed, "detail": cleared.detail, "evidence": cleared.evidence})
        if not cleared.confirmed:
            raise RunnerError(f"restoration not verified within {timing['restore_timeout_s']}s: {cleared.detail}")
        self.event("fault_cleared", cleared.detail)

        # Recover -----------------------------------------------------------------
        criteria = RecoveryCriteria.from_contract(timing["recovery"])
        ctx.state["recovery_criteria"] = criteria
        cleared_at = self.marks["fault_cleared"]
        horizon = cleared_at + criteria.deadline_s + criteria.window_s * criteria.windows_required
        recovery = None
        while True:
            evaluable = self.clock.monotonic() - profile.request_timeout_s
            recovery = find_recovery(self.load.snapshot(), profile, criteria, result.stats.goodput_rps, cleared_at, evaluable)
            if recovery.status == "RECOVERED" or evaluable >= horizon:
                break
            if not self.load.alive():
                break
            observe_recovery = getattr(adapter, "observe_recovery", None)
            if observe_recovery is not None:
                observe_recovery(ctx)
            self.clock.sleep(interval)
        ctx.state["recovery"] = recovery
        if recovery.status == "RECOVERED":
            self.event("service_recovered", f"criteria met from monotonic {recovery.recovered_at_s:.3f}s")
            self.marks["service_recovered_at"] = recovery.recovered_at_s  # start of the qualifying windows

    def _drain_window(self, until_s: float, profile: LoadProfile) -> None:
        """Wait until every request submitted before until_s finished, bounded by the request timeout."""
        assert self.load is not None
        deadline = self.clock.monotonic() + profile.request_timeout_s + 1.0
        while self.clock.monotonic() < deadline:
            if all(r.finished for r in self.load.snapshot() if r.submitted_s < until_s):
                return
            self.clock.sleep(0.5)

    # -- teardown and record ---------------------------------------------------

    def _teardown(self) -> None:
        i = self.i
        timing = i.contract.timing(self.exercise_id, i.tier) if self.spec.get("status") == "implemented" else {}
        if self.load is not None:
            try:
                drained = self.load.stop(float(timing.get("load_stop_timeout_s", 30)))
                self.event("load_finished", "all requests finished" if drained else "stopped with requests still in flight (censored)")
                self.evidence.write_jsonl("requests.jsonl", [self._request_row(r) for r in self.load.snapshot()])
            except Exception as exc:  # noqa: BLE001 - keep the primary error
                self.error(f"stopping load failed: {exc}")
        if self.compensations.items:
            try:
                self.compensations.run_all()
                ok = not self.compensations.pending
            except Exception as exc:  # noqa: BLE001
                ok = False
                self.errors.append(f"cleanup raised {type(exc).__name__}: {exc}")
            self.cleanup_status = CleanupStatus.VERIFIED if ok else CleanupStatus.FAILED
            self.cleanup_detail = "; ".join(f"{c.id}: {c.state} ({c.detail})" for c in self.compensations.items)
            self.event("cleanup_verified" if ok else "cleanup_failed", self.cleanup_detail)
            self.evidence.write_json("cleanup.json", self.compensations.summary())
        elif self.kube.mutations:
            self.cleanup_status = CleanupStatus.FAILED
            self.cleanup_detail = "the cluster was mutated without a registered compensation"
            self.event("cleanup_failed", self.cleanup_detail)
        else:
            self.cleanup_status = CleanupStatus.NOT_NEEDED
            self.cleanup_detail = "no mutation was made"
        if self.ctx is not None and "fault_confirmed" in self.marks and not self.not_run and not self.skipped:
            self._evaluate()

    def _request_row(self, record) -> dict[str, Any]:
        row = record.to_json()
        row["crossed"] = crossed_boundaries(record, {k: v for k, v in self.marks.items() if k in (
            "injection_started", "fault_confirmed", "restore_started", "fault_cleared")})
        return row

    def _evaluate(self) -> None:
        ctx = self.ctx
        assert ctx is not None and self.load is not None
        records = self.load.snapshot()
        populations = assign_populations(records, self.marks)
        ctx.state["populations"] = populations
        self.evidence.write_json("populations.json", population_summary(populations, ctx.profile))
        try:
            produced = list(self.adapter.evaluate(ctx)) if self.adapter else []
        except Exception as exc:  # noqa: BLE001
            self.error(f"adapter evaluation failed: {type(exc).__name__}: {exc}")
            produced = []
        produced += self._runner_assertions(ctx)
        self.assertions = self._map_to_contract(produced)
        self._write_timings(ctx, records)

    def _runner_assertions(self, ctx: ExerciseContext) -> list[AssertionResult]:
        out = []
        declared = {a["kind"]: a["id"] for a in self.spec.get("assertions", []) if a["kind"] in RUNNER_ASSERTION_KINDS}
        recovery = ctx.state.get("recovery")
        criteria: RecoveryCriteria | None = ctx.state.get("recovery_criteria")
        if "runner-recovery" in declared and criteria is not None:
            aid = declared["runner-recovery"]
            expected = {"windows_required": criteria.windows_required, "window_s": criteria.window_s,
                        "min_success_ratio": criteria.min_success_ratio, "min_relative_goodput": criteria.min_relative_goodput,
                        "deadline_s_after_fault_cleared": criteria.deadline_s}
            if recovery is None:
                out.append(ctx.assertion(aid, AssertionStatus.ERROR, expected, "recovery was not evaluated"))
            else:
                status = {"RECOVERED": AssertionStatus.PASS, "NOT_RECOVERED": AssertionStatus.FAIL}.get(recovery.status, AssertionStatus.INCONCLUSIVE)
                out.append(ctx.assertion(aid, status, expected, {"status": recovery.status, "reason": recovery.reason,
                                                                 "windows_evaluated": len(recovery.windows)}, "timings.json"))
        if "runner-rto" in declared and criteria is not None:
            aid = declared["runner-rto"]
            reference = self.adapter.rto_reference if self.adapter else "restore_started"
            expected = {"rto_target_s": criteria.rto_target_s, "measured_from": reference, "basis": "policy target, not a guarantee"}
            if recovery is None or recovery.status != "RECOVERED" or reference not in self.marks:
                out.append(ctx.assertion(aid, AssertionStatus.INCONCLUSIVE, expected, "service did not reach recovery; no duration to compare"))
            else:
                measured = recovery.recovered_at_s - self.marks[reference]
                status = AssertionStatus.PASS if measured <= criteria.rto_target_s else AssertionStatus.FAIL
                out.append(ctx.assertion(aid, status, expected, {"measured_recovery_s": round(measured, 3)}, "timings.json"))
        return out

    def _map_to_contract(self, produced: list[AssertionResult]) -> list[AssertionResult]:
        """One-to-one mapping between declared contract assertions and results (F43)."""
        declared = [a["id"] for a in self.spec.get("assertions", [])]
        by_id: dict[str, AssertionResult] = {}
        out: list[AssertionResult] = []
        for a in produced:
            if a.id in by_id:
                out.append(AssertionResult(f"{a.id}-duplicate", a.requirement, AssertionStatus.ERROR, "one result per assertion", "adapter produced the assertion twice"))
                continue
            if a.id not in declared:
                out.append(AssertionResult(a.id, a.requirement, AssertionStatus.ERROR, "an assertion declared in the contract", "undeclared assertion produced by the adapter"))
                continue
            by_id[a.id] = a
        for aid in declared:
            if aid in by_id:
                out.append(by_id[aid])
            else:
                ref = self.i.contract.requirement_ref(self.exercise_id, self.i.tier, aid)
                out.append(AssertionResult(aid, ref, AssertionStatus.ERROR, "evaluated", "not evaluated by the adapter"))
        return out

    def _write_timings(self, ctx: ExerciseContext, records) -> None:
        m = self.marks

        def span(a: str, b: str) -> float | None:
            return round(m[b] - m[a], 3) if a in m and b in m else None

        recovery = ctx.state.get("recovery")
        criteria: RecoveryCriteria | None = ctx.state.get("recovery_criteria")
        reference = self.adapter.rto_reference if self.adapter else "restore_started"
        recovered_at = m.get("service_recovered_at")
        timings = {
            "definitions": "durations from monotonic event times; the RTO target is a policy objective, the other fields are measurements",
            "injection_to_confirmation_s": span("injection_started", "fault_confirmed"),
            "fault_held_s": span("fault_confirmed", "restore_started"),
            "restoration_s": span("restore_started", "fault_cleared"),
            "recovery_from_reference_s": round(recovered_at - m[reference], 3) if recovered_at is not None and reference in m else None,
            "recovery_reference": reference,
            "recovery_after_fault_cleared_s": round(recovered_at - m["fault_cleared"], 3) if recovered_at is not None and "fault_cleared" in m else None,
            "rto_target_s": criteria.rto_target_s if criteria else None,
            "configured_allowances": self.exercise.get("configured_timings", []),
            "recovery": recovery.to_json() if recovery else None,
        }
        self.evidence.write_json("timings.json", timings)
        end = m.get("service_recovered_at", ctx.clock.monotonic())
        if "injection_started" in m:
            self.evidence.write_json("budget.json", error_budget(records, ctx.profile, m["injection_started"], end))

    def _emit(self) -> Outcome:
        i = self.i
        verdict, reason = decide_verdict(not_run=self.not_run, skipped=self.skipped, errors=self.errors,
                                         inconclusive=self.inconclusive, assertions=self.assertions, cleanup=self.cleanup_status)
        finished = iso(self.clock.utc_now())
        limitations = list(self.limitations)
        limitations += [str(x) for x in self.exercise.get("uncertainty", [])][:10]
        if i.tier == "cpu":
            limitations.append("CPU tier: the llm-d inference simulator replaces vLLM; proves control-plane, routing and client behavior only, no KV transfer, cache or GPU latency")
        if i.source_dirty:
            limitations.append("the repository working tree had uncommitted changes at run time")
        if verdict is Verdict.NOT_RUN or not limitations:
            limitations = limitations or ["no limitation recorded"]
        record: dict[str, Any] = {
            "schema_version": 1,
            "run_id": i.run_id,
            "check_kind": "failure",
            "check_id": self.exercise_id,
            "composition_id": i.composition_id,
            "composition_sha256": i.composition_sha256,
            "source_commit": i.source_commit,
            "validation_scope": "integration-validated" if i.environment_kind == "kind-cpu" else (
                "gpu-validated" if i.environment_kind == "gpu-lab" else "static-validated"),
            "status": verdict.value,
            "started_at": None if verdict is Verdict.NOT_RUN else (self.started_at or finished),
            "finished_at": finished,
            "environment": self.environment_record,
            "events": self.events,
            "assertions": [] if verdict is Verdict.NOT_RUN else [a.to_record() for a in self.assertions],
            "cleanup": {"status": self.cleanup_status.value, "actions": [c.id for c in self.compensations.items],
                        "verified_at": finished if self.cleanup_status is CleanupStatus.VERIFIED else None,
                        "detail": self.cleanup_detail or "none"},
            "artifacts": self.evidence.artifacts(),
            "limitations": limitations,
            "evidence_uri": str(self.evidence.relative),
        }
        if record["validation_scope"] == "integration-validated":
            record["integration_subtype"] = "cpu-gateway"
        if verdict is not Verdict.PASS:
            record["status_reason"] = reason
        if verdict is Verdict.NOT_RUN:
            record["started_at"] = None
        record = self._validated(record)
        path = self.evidence.finalize(record)
        return Outcome(verdict=Verdict(record["status"]), reason=record.get("status_reason", reason), result_path=path, record=record)

    def _validated(self, record: dict[str, Any]) -> dict[str, Any]:
        schema = json.loads((self.i.root / "schemas/evidence-result.schema.json").read_text(encoding="utf-8"))
        try:
            jsonschema.validate(record, schema)
            return record
        except jsonschema.ValidationError as exc:
            self.evidence.write_json("result-invalid.json", record)
            fallback = dict(record)
            fallback.update({
                "status": "ERROR",
                "status_reason": f"runner defect: the result record failed schema validation at {'/'.join(map(str, exc.absolute_path))}: {exc.message}",
                "assertions": [],
                "artifacts": self.evidence.artifacts(),
                "started_at": record.get("started_at") or record["finished_at"],
            })
            jsonschema.validate(fallback, schema)
            return fallback


def adapter_baseline_metrics(adapter: Adapter, ctx: ExerciseContext) -> list[str]:
    """Optional adapter hook: names of required metrics that are unhealthy at baseline."""
    hook = getattr(adapter, "baseline_metrics", None)
    return list(hook(ctx)) if hook else []
