"""Shared fixtures. Every test runs offline: no network, cluster, GPU or cloud account."""

from __future__ import annotations

import json
import socket
import sys
from pathlib import Path
from typing import Any, Callable

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fakes import CLUSTER_ID, KUBE_SYSTEM_UID, FakeCluster, FakeLoad, picker_responder, prom_transport, standard_cluster  # noqa: E402

from failure_runner.adapter import load_adapter  # noqa: E402
from failure_runner.clock import FakeClock  # noqa: E402
from failure_runner.contract import find_repo_root, load_contract  # noqa: E402
from failure_runner.envfile import LabEnvironment  # noqa: E402
from failure_runner.environment import composition_lock, lock_sha256  # noqa: E402
from failure_runner.lifecycle import ExerciseRun, Outcome, RunInputs  # noqa: E402
from failure_runner.load import LoadProfile  # noqa: E402
from failure_runner.prometheus import PrometheusClient  # noqa: E402
from failure_runner.sandbox import SandboxEntry, SandboxGuard  # noqa: E402

ROOT = find_repo_root(Path(__file__).resolve().parent)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that tries to open a non-loopback network connection."""
    real = socket.socket.connect

    def guarded(self, address):  # noqa: ANN001
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"test attempted a network connection to {host!r}")
        return real(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)


@pytest.fixture(scope="session")
def contract():
    return load_contract(ROOT)


@pytest.fixture(scope="session")
def result_schema() -> dict[str, Any]:
    return json.loads((ROOT / "schemas/evidence-result.schema.json").read_text(encoding="utf-8"))


def lab_env(prometheus: bool = False) -> LabEnvironment:
    return LabEnvironment(
        kube_context="kind-di-operate-cpu", namespace="support", llmisvc_name="support-assistant", model_name="support-assistant",
        gateway_url="http://127.0.0.1:18080", inference_path="/support/support-assistant/v1/chat/completions",
        prometheus_url="http://127.0.0.1:19090" if prometheus else None, picker_service=None,
        capture_namespaces=("support",), auth_token_file=None,
    )


def sandbox_entry(**overrides: Any) -> SandboxEntry:
    values = dict(name="approved-local", cluster_id=CLUSTER_ID, kube_system_uid=KUBE_SYSTEM_UID, context="kind-di-operate-cpu",
                  environment_kind="kind-cpu", permitted_namespaces=("support", "monitoring"), expires_at=None)
    values.update(overrides)
    return SandboxEntry(**values)


class Harness:
    """Builds one exercise run against the fake cluster in simulated time."""

    def __init__(self, tmp_path: Path, contract, *, exercise: str, cluster: FakeCluster | None = None,
                 clock: FakeClock | None = None, responder: Callable | None = None, die_at: float | None = None,
                 prometheus: bool = False, entry: SandboxEntry | None = None, guard: bool = True,
                 contract_override: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.clock = clock or FakeClock()
        self.cluster = cluster or standard_cluster(self.clock)
        self.contract = contract
        if contract_override is not None:
            import copy
            from failure_runner.contract import Contract
            data = copy.deepcopy(contract.data)
            contract_override(data)
            self.contract = Contract(root=contract.root, data=data, sha256=contract.sha256)
        self.exercise = exercise
        self.responder = responder or picker_responder()
        self.die_at = die_at
        self.tmp = tmp_path
        self.loads: list[FakeLoad] = []
        self.guard = SandboxGuard(entry or sandbox_entry(), reader=self.cluster.get, now=self.clock.utc_now) if guard else None
        self.cluster.guard = self.guard
        self.prom = PrometheusClient("http://127.0.0.1:19090", transport=prom_transport(self.cluster)) if prometheus else None
        lock_path, _ = composition_lock(ROOT, "B1")
        self.lock_sha = lock_sha256(lock_path)

    def load_factory(self, profile: LoadProfile) -> FakeLoad:
        load = FakeLoad(self.cluster, self.clock, profile, self.responder, die_at=self.die_at)
        self.loads.append(load)
        return load

    def run(self, *, required: bool = True, adapter: Any = "default", capture: Callable | None = None,
            run_id: str = "20261214T120000Z-abc123") -> tuple[Outcome, ExerciseRun]:
        spec = self.contract.tier(self.exercise, "cpu") or {}
        sha = None
        if adapter == "default":
            adapter = None
            if spec.get("status") == "implemented":
                loaded = load_adapter(ROOT, spec["adapter"], self.exercise)
                adapter, sha = loaded.adapter, loaded.sha256
        inputs = RunInputs(
            root=ROOT, contract=self.contract, composition_id="B1", composition_sha256=self.lock_sha, source_commit="7988092",
            source_dirty=False, tier="cpu", run_id=run_id, environment_name="approved-local",
            environment_kind="kind-cpu", env=lab_env(prometheus=self.prom is not None), kube=self.cluster, guard=self.guard,
            prom=self.prom, clock=self.clock, load_factory=self.load_factory, results_root=self.tmp / "results",
            capture=capture or (lambda: {"record": {"kubernetes_version": "v1.35.0", "effective_images": [],
                                                    "tool_versions": {"failure_contract_sha256": self.contract.sha256}},
                                         "conformance": {"matches": [], "mismatches": [], "unverifiable": []},
                                         "full": {"note": "fake capture"}}),
        )
        run = ExerciseRun(inputs, self.exercise, adapter, sha, required=required)
        return run.execute(), run


@pytest.fixture
def harness(tmp_path: Path, contract):
    def make(**kwargs: Any) -> Harness:
        return Harness(tmp_path, contract, **kwargs)

    return make
