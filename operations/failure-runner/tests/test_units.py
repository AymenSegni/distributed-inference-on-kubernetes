"""Verdict rules, sandbox guard, typed operations, env file, evidence and compensations."""

from __future__ import annotations

import datetime as dt
import json
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

from conftest import ROOT, sandbox_entry
from fakes import CLUSTER_ID, KUBE_SYSTEM_UID, FakeCluster
from failure_runner.clock import FakeClock
from failure_runner.compensation import CompensationRegistry
from failure_runner.envfile import load_lab_environment, parse_env_text
from failure_runner.evidence import EvidenceDir, new_run_id, sanitize
from failure_runner.kube import KubectlClient, strip_server_fields, validate_operation
from failure_runner.lifecycle import GuardedKube, decide_verdict
from failure_runner.model import (
    EXIT_CODES,
    AssertionResult,
    AssertionStatus,
    AuthorizationError,
    CleanupStatus,
    Proof,
    RunnerError,
    Verdict,
)
from failure_runner.sandbox import SandboxGuard, load_allowlist

ALLOWLIST_SCHEMA = ROOT / "schemas/sandbox-allowlist.schema.json"


def a(status: AssertionStatus, aid: str = "A1") -> AssertionResult:
    return AssertionResult(aid, "req", status, None, None)


# -- verdicts -------------------------------------------------------------------

def test_exit_codes_match_the_specification():
    assert EXIT_CODES == {Verdict.PASS: 0, Verdict.FAIL: 1, Verdict.ERROR: 2, Verdict.INCONCLUSIVE: 3, Verdict.SKIPPED: 4, Verdict.NOT_RUN: 5}


@pytest.mark.parametrize("assertions,cleanup,errors,inconclusive,expected", [
    ([a(AssertionStatus.PASS)], CleanupStatus.VERIFIED, [], [], Verdict.PASS),
    ([a(AssertionStatus.FAIL)], CleanupStatus.VERIFIED, [], [], Verdict.FAIL),
    ([a(AssertionStatus.PASS)], CleanupStatus.FAILED, [], [], Verdict.ERROR),
    ([a(AssertionStatus.FAIL)], CleanupStatus.FAILED, [], [], Verdict.ERROR),
    ([a(AssertionStatus.PASS)], CleanupStatus.VERIFIED, ["kubectl timed out"], [], Verdict.ERROR),
    ([a(AssertionStatus.ERROR)], CleanupStatus.VERIFIED, [], [], Verdict.ERROR),
    ([a(AssertionStatus.INCONCLUSIVE)], CleanupStatus.VERIFIED, [], [], Verdict.INCONCLUSIVE),
    ([a(AssertionStatus.FAIL), a(AssertionStatus.INCONCLUSIVE, "A2")], CleanupStatus.VERIFIED, [], [], Verdict.FAIL),
    ([], CleanupStatus.NOT_NEEDED, [], ["baseline not qualified"], Verdict.INCONCLUSIVE),
    ([], CleanupStatus.VERIFIED, [], [], Verdict.ERROR),
    ([a(AssertionStatus.PASS)], CleanupStatus.NOT_ATTEMPTED, [], [], Verdict.ERROR),
])
def test_verdict_table(assertions, cleanup, errors, inconclusive, expected):
    verdict, _ = decide_verdict(not_run=None, skipped=None, errors=errors, inconclusive=inconclusive, assertions=assertions, cleanup=cleanup)
    assert verdict is expected


def test_cleanup_failure_keeps_the_original_failure_in_the_reason():
    verdict, reason = decide_verdict(not_run=None, skipped=None, errors=["primary: proof query failed"], inconclusive=[],
                                     assertions=[a(AssertionStatus.FAIL, "A2")], cleanup=CleanupStatus.FAILED)
    assert verdict is Verdict.ERROR and "primary: proof query failed" in reason and "A2" in reason


def test_secondary_errors_do_not_replace_the_primary():
    _, reason = decide_verdict(not_run=None, skipped=None, errors=["first", "second"], inconclusive=[], assertions=[], cleanup=CleanupStatus.NOT_NEEDED)
    assert reason.startswith("first") and "+1 secondary" in reason


# -- sandbox -------------------------------------------------------------------

def write_allowlist(tmp_path: Path, **overrides) -> Path:
    entry = {"name": "approved-local", "cluster_id": CLUSTER_ID, "kube_system_uid": KUBE_SYSTEM_UID, "context": "kind-di-operate-cpu",
             "environment_kind": "kind-cpu", "permitted_namespaces": ["support"]}
    entry.update(overrides)
    path = tmp_path / "allowlist.yaml"
    path.write_text(yaml.safe_dump({"schema_version": 1, "sandboxes": [entry]}))
    return path


def test_missing_allowlist_denies_by_default(tmp_path):
    with pytest.raises(AuthorizationError, match="denied by default"):
        load_allowlist(tmp_path / "absent.yaml", ALLOWLIST_SCHEMA)


@pytest.mark.parametrize("override", [{"permitted_namespaces": ["kube-system"]}, {"environment_kind": "production"},
                                      {"cluster_id": "not-a-uuid"}])
def test_allowlist_rejects_unsafe_entries(tmp_path, override):
    with pytest.raises(AuthorizationError, match="invalid"):
        load_allowlist(write_allowlist(tmp_path, **override), ALLOWLIST_SCHEMA)


def test_allowlist_round_trip_and_selection(tmp_path):
    entries = load_allowlist(write_allowlist(tmp_path, expires_at="2027-01-01T00:00:00Z"), ALLOWLIST_SCHEMA)
    entry = SandboxGuard.select(entries, "approved-local")
    assert entry.permitted_namespaces == ("support",)
    with pytest.raises(AuthorizationError):
        SandboxGuard.select(entries, "other")


def guard_for(cluster: FakeCluster, **entry) -> SandboxGuard:
    return SandboxGuard(sandbox_entry(**entry), reader=cluster.get, now=cluster.clock.utc_now)


def test_guard_checks_live_identity():
    cluster = FakeCluster(FakeClock())
    guard = guard_for(cluster)
    assert guard.verify().cluster_id == CLUSTER_ID
    cluster.kube_system_uid = "99999999-9999-4999-8999-999999999999"
    with pytest.raises(AuthorizationError, match="UID mismatch"):
        guard.verify()


def test_guard_refuses_expired_approval_and_cluster_scope():
    cluster = FakeCluster(FakeClock())
    expired = guard_for(cluster, expires_at=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
    with pytest.raises(AuthorizationError, match="expired"):
        expired.verify()
    with pytest.raises(AuthorizationError, match="cluster-scoped"):
        guard_for(cluster).authorize_mutation(None)


def test_guard_rereads_identity_before_every_mutation():
    cluster = FakeCluster(FakeClock())
    guard = guard_for(cluster)
    guard.authorize_mutation("support")
    guard.authorize_mutation("support")
    assert guard.checks == 2


# -- typed operations -----------------------------------------------------------

@pytest.mark.parametrize("op", [
    {"op": "exec", "resource": "pod", "name": "x", "namespace": "support"},
    {"op": "delete", "resource": "namespace", "name": "support", "namespace": "support"},
    {"op": "scale", "resource": "pod", "name": "x", "namespace": "support", "replicas": 0},
    {"op": "scale", "resource": "deployment", "name": "x", "namespace": "support", "replicas": -1},
    {"op": "create", "manifest": {"kind": "ClusterRoleBinding", "metadata": {"name": "x"}}},
])
def test_operations_outside_the_closed_set_are_refused(op):
    with pytest.raises(AuthorizationError):
        validate_operation(op)


def test_kubectl_client_refuses_without_guard_and_never_uses_a_shell():
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

    client = KubectlClient("kind-di-operate-cpu", run=fake_run)
    with pytest.raises(AuthorizationError):
        client.operate({"op": "scale", "resource": "deployment", "name": "x", "namespace": "support", "replicas": 0})
    assert calls == []
    client.get("deployment.apps", "x", "support")
    cmd, kwargs = calls[0]
    assert cmd[:3] == ["kubectl", "--context", "kind-di-operate-cpu"] and "shell" not in kwargs and kwargs["timeout"] > 0


def test_kubectl_client_mutates_only_after_guard_and_with_context():
    cluster = FakeCluster(FakeClock())
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    client = KubectlClient("kind-di-operate-cpu", run=fake_run)
    client.guard = guard_for(cluster)
    client.operate({"op": "scale", "resource": "deployment", "name": "x", "namespace": "support", "replicas": 0})
    assert calls[-1][4:] == ["scale", "deployment.apps/x", "--replicas=0", "-n", "support"]
    with pytest.raises(AuthorizationError):
        client.operate({"op": "scale", "resource": "deployment", "name": "x", "namespace": "default", "replicas": 0})


def test_strip_server_fields():
    clean = strip_server_fields({"kind": "ServiceMonitor", "metadata": {"name": "m", "uid": "u", "resourceVersion": "1",
                                 "annotations": {"kubectl.kubernetes.io/last-applied-configuration": "{}"}}, "status": {}})
    assert clean == {"kind": "ServiceMonitor", "metadata": {"name": "m"}}


# -- env file -------------------------------------------------------------------

GOOD_ENV = """
# written by operations/cpu-lab/verify-ready.sh
KUBE_CONTEXT=kind-di-operate-cpu
NAMESPACE=support
LLMISVC_NAME=support-assistant
MODEL_NAME=support-assistant
GATEWAY_URL=http://127.0.0.1:18080
INFERENCE_PATH="/support/support-assistant/v1/chat/completions"
export PROMETHEUS_URL=http://127.0.0.1:19090
"""


def test_env_file_parses_literals(tmp_path):
    path = tmp_path / "lab.env"
    path.write_text(GOOD_ENV)
    env = load_lab_environment(path, environment_kind="kind-cpu")
    assert env.inference_path == "/support/support-assistant/v1/chat/completions"
    assert env.prometheus_url == "http://127.0.0.1:19090"


@pytest.mark.parametrize("line", ["GATEWAY_URL=$(curl evil)", "NAMESPACE=`id`", "MODEL_NAME=a;rm -rf /", "not an assignment"])
def test_env_file_rejects_shell(line):
    with pytest.raises(RunnerError):
        parse_env_text(line)


def test_env_file_requires_loopback_for_kind(tmp_path):
    path = tmp_path / "lab.env"
    path.write_text(GOOD_ENV.replace("127.0.0.1:18080", "inference.example.com"))
    with pytest.raises(RunnerError, match="loopback"):
        load_lab_environment(path, environment_kind="kind-cpu")


def test_env_file_rejects_credentials_in_urls(tmp_path):
    path = tmp_path / "lab.env"
    path.write_text(GOOD_ENV.replace("http://127.0.0.1:19090", "http://admin:pw@127.0.0.1:19090"))
    with pytest.raises(RunnerError, match="credentials"):
        load_lab_environment(path, environment_kind="kind-cpu")


def test_env_file_requires_keys(tmp_path):
    path = tmp_path / "lab.env"
    path.write_text("KUBE_CONTEXT=x\n")
    with pytest.raises(RunnerError, match="lacks"):
        load_lab_environment(path, environment_kind="kind-cpu")


# -- evidence -------------------------------------------------------------------

def test_evidence_directories_are_immutable(tmp_path):
    first = EvidenceDir(tmp_path, "20261214T120000Z-abc123", "B1", "picker-unavailable")
    with pytest.raises(FileExistsError):
        EvidenceDir(tmp_path, "20261214T120000Z-abc123", "B1", "picker-unavailable")
    first.write_json("baseline.json", {"a": 1})
    with pytest.raises(FileExistsError):
        first.write_json("baseline.json", {"a": 2})
    first.append("events", {"type": "x"})
    first.finalize({"status": "PASS"})
    for path in first.path.iterdir():
        assert not path.stat().st_mode & stat.S_IWUSR
    manifest = (first.path / "MANIFEST.sha256").read_text()
    assert "result.json" in manifest and "events.jsonl" in manifest


def test_evidence_rejects_path_traversal(tmp_path):
    with pytest.raises(ValueError):
        EvidenceDir(tmp_path, "../../etc", "B1", "x")
    ev = EvidenceDir(tmp_path, "20261214T120000Z-abc123", "B1", "x")
    with pytest.raises(ValueError):
        ev.write_json("../escape.json", {})


def test_sanitize_keeps_token_counts_readable():
    data = sanitize({"max_tokens": 16, "prompt_tokens": 3, "tokens": "abc", "bearer_token": "x", "auth-token-path": "/p",
                     "profile": {"max_tokens": 200}})
    assert data == {"max_tokens": 16, "prompt_tokens": 3, "tokens": "REDACTED", "bearer_token": "REDACTED",
                    "auth-token-path": "REDACTED", "profile": {"max_tokens": 200}}


def test_sanitize_redacts_credentials():
    data = sanitize({"Authorization": "Bearer abc", "nested": [{"api_key": "k", "ok": 1}], "token_file": "/tmp/t"})
    assert data == {"Authorization": "REDACTED", "nested": [{"api_key": "REDACTED", "ok": 1}], "token_file": "REDACTED"}


def test_run_ids_are_unique_and_valid():
    now = dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)
    ids = {new_run_id(now) for _ in range(50)}
    assert len(ids) == 50 and all(i.startswith("20261214T000000Z-") for i in ids)


# -- compensations --------------------------------------------------------------

def test_compensation_is_written_to_the_ledger_before_the_mutation():
    clock = FakeClock()
    order: list[str] = []
    registry = CompensationRegistry(operate=lambda op: order.append("operate"), clock=clock, ledger=lambda e: order.append(e["event"]))
    kube = GuardedKube(type("K", (), {"operate": lambda self, op: order.append("mutate"), "context": "c"})(), registry)
    with pytest.raises(RunnerError, match="before registering"):
        kube.operate({"op": "scale", "resource": "deployment", "name": "x", "namespace": "support", "replicas": 0})
    registry.register("c1", "undo", {"op": "scale"}, verify=lambda: Proof(True, "ok"), timeout_s=5)
    kube.operate({"op": "scale", "resource": "deployment", "name": "x", "namespace": "support", "replicas": 0})
    assert order == ["registered", "mutate"]


def test_compensations_run_in_reverse_and_each_failure_is_isolated():
    clock = FakeClock()
    applied: list[str] = []
    state = {"a": False, "b": False}

    def operate(op):
        if op["id"] == "b":
            raise RunnerError("api refused")
        state[op["id"]] = True
        applied.append(op["id"])

    registry = CompensationRegistry(operate=operate, clock=clock, ledger=lambda e: None, poll_s=1)
    registry.register("a", "undo a", {"id": "a"}, verify=lambda: Proof(state["a"], "a"), timeout_s=5)
    registry.register("b", "undo b", {"id": "b"}, verify=lambda: Proof(state["b"], "b"), timeout_s=5)
    registry.run_all()
    assert [c.state for c in registry.items] == ["verified", "failed"]
    assert applied == ["a"] and registry.pending


def test_verify_only_compensation_waits_with_a_bound():
    clock = FakeClock()
    registry = CompensationRegistry(operate=lambda op: None, clock=clock, ledger=lambda e: None, poll_s=1)
    registry.register("self-heal", "wait", None, verify=lambda: Proof(clock.monotonic() >= 3, "t"), timeout_s=10)
    registry.run_all()
    assert registry.items[0].state == "verified" and 3 <= clock.monotonic() <= 4
    never = CompensationRegistry(operate=lambda op: None, clock=clock, ledger=lambda e: None, poll_s=1)
    never.register("x", "never", None, verify=lambda: Proof(False, "no"), timeout_s=10)
    start = clock.monotonic()
    never.run_all()
    assert never.items[0].state == "failed" and clock.monotonic() - start <= 10.5


def test_cleanup_continues_after_a_signal():
    clock = FakeClock()
    clock.cancel_event.set()
    registry = CompensationRegistry(operate=lambda op: None, clock=clock, ledger=lambda e: None, poll_s=1)
    registry.register("x", "wait", None, verify=lambda: Proof(clock.monotonic() >= 2, "t"), timeout_s=10)
    registry.run_all()
    assert registry.items[0].state == "verified" and clock.cancel_event.is_set()


def test_ledger_entries_are_json(tmp_path):
    ev = EvidenceDir(tmp_path, "20261214T120000Z-abc123", "B1", "x")
    registry = CompensationRegistry(operate=lambda op: None, clock=FakeClock(), ledger=lambda e: ev.append("compensations", e))
    registry.register("c", "undo", {"op": "scale", "resource": "deployment", "name": "d", "namespace": "support", "replicas": 1},
                      verify=lambda: Proof(True, "ok"), timeout_s=1)
    ev.close_streams()
    entry = json.loads((ev.path / "compensations.jsonl").read_text().splitlines()[0])
    assert entry["operation"]["replicas"] == 1


# -- effective composition (F47) ------------------------------------------------

from failure_runner.adapter import load_adapter  # noqa: E402
from failure_runner.environment import composition_lock, conformance, effective_images, lock_digests, split_digest  # noqa: E402

SIM = "ghcr.io/llm-d/llm-d-inference-sim"
SIM_DIGEST = "sha256:d7d53cae99338eee030d79dd511ad1874916e0700d14b9860c39c7dfe7c7f617"


def test_split_digest_forms():
    assert split_digest(f"{SIM}:v1.1.0@{SIM_DIGEST}") == (SIM, SIM_DIGEST)
    assert split_digest(f"docker-pullable://{SIM}@{SIM_DIGEST}") == (SIM, SIM_DIGEST)
    assert split_digest("docker.io/vllm/vllm-openai@" + SIM_DIGEST) == ("vllm/vllm-openai", SIM_DIGEST)
    assert split_digest(f"{SIM}:v1.1.0") is None and split_digest(None) is None


def test_lock_digests_come_from_the_real_b1_lock():
    path, item = composition_lock(ROOT, "B1")
    digests = lock_digests(yaml.safe_load(path.read_text()))
    assert digests[SIM] == SIM_DIGEST and item["status"] == "proposed"
    with pytest.raises(RunnerError, match="no lock file"):
        composition_lock(ROOT, "B2")


def test_conformance_match_mismatch_and_unverifiable():
    lock = {"cpu_tier": {"simulator": f"{SIM}:v1.1.0@{SIM_DIGEST}"}}
    other = "sha256:" + "0" * 64
    images = [
        {"workload": "support/a", "container": "main", "reference": f"{SIM}:v1.1.0@{SIM_DIGEST}", "image_id": f"{SIM}@{SIM_DIGEST}"},
        {"workload": "support/b", "container": "main", "reference": f"{SIM}:v1.1.0", "image_id": f"{SIM}@{other}"},
        {"workload": "support/c", "container": "main", "reference": f"{SIM}:v1.1.0@{SIM_DIGEST}", "image_id": "sha256:" + "1" * 64},
        {"workload": "support/d", "container": "main", "reference": "busybox:1.37", "image_id": None},
    ]
    result = conformance(images, lock)
    assert [m["workload"] for m in result["matches"]] == ["support/a"]
    assert [m["workload"] for m in result["mismatches"]] == ["support/b"]
    assert [m["workload"] for m in result["unverifiable"]] == ["support/c"]


def test_effective_images_are_read_from_pods_not_assumed():
    from fakes import standard_cluster
    cluster = standard_cluster(FakeClock())
    images, placement, absent = effective_images(cluster, ("support", "missing-namespace"))
    assert {i["reference"] for i in images} >= {SIM + ":v1.1.0@" + SIM_DIGEST}
    assert all(p["node"] == "kind-control-plane" for p in placement)


def test_adapter_loading_is_confined_to_operations_exercises(tmp_path):
    for bad in ("operations/exercises/../../etc/passwd.py", "/tmp/x.py", "operations/exercises/Picker.py"):
        with pytest.raises(RunnerError):
            load_adapter(ROOT, bad, "picker-unavailable")
    with pytest.raises(RunnerError, match="does not implement"):
        load_adapter(ROOT, "operations/exercises/pod_drain.py", "picker-unavailable")
