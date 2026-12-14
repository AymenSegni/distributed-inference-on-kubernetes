# Provenance: composed for DI-OPERATE-01 (M8, F23). Validation status: these are the unit tests.
"""Synthetic telemetry markers: leaks fail, missing or silent sinks are inconclusive."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
import yaml

from govtools import REPO_ROOT, markers

PLAN = REPO_ROOT / "governance" / "telemetry-markers" / "plan.example.yaml"
T_IN = "2026-12-14T10:05:00Z"
T_OUT = "2026-12-14T09:00:00Z"


@pytest.fixture
def plan():
    return yaml.safe_load(PLAN.read_text())


@pytest.fixture
def marks(plan):
    counter = iter(range(10**6))
    m = markers.generate(plan, token=lambda n: f"{next(counter):0{2 * n}d}")
    for p in m["paths"].values():
        p["sent"] = True
    return m


def write_clean(root: Path, plan, marks, *, leak=None, drop=None, control=True, ts=T_IN):
    """Synthetic exports: every sink has records; controls appear in the access-log sinks."""
    exp = root / "exports"
    (exp / "traces").mkdir(parents=True)
    (exp / "metrics").mkdir()
    logs = []
    for pid, m in marks["paths"].items():
        path = f"/v1/chat/completions?dik8s_control={m['control']}" if control else "/v1/chat/completions"
        logs.append({"timestamp": ts, "jsonPayload": {"path": path, "response_code": 200, "request_id": f"req-{pid}"}})
    engine = [f"INFO 200 POST /v1/chat/completions?dik8s_control={m['control']}" if control else "INFO 200 POST"
              for m in marks["paths"].values()]
    spans = [{"name": "llm_request", "startTimeUnixNano": "1", "attributes": {"gen_ai.request.id": "req-1",
                                                                            "gen_ai.usage.prompt_tokens": 12}}]
    metrics = ['vllm:num_requests_running{model_name="support-assistant",engine="0"} 0']
    if leak == "log-value":
        logs[0]["jsonPayload"]["prompt"] = f"Test marker {marks['paths']['chat']['test']}."
    if leak == "span-allowed-key":
        spans[0]["attributes"]["gen_ai.request.id"] = marks["paths"]["chat"]["test"]
    if leak == "span-name":
        spans[0]["name"] = f"generate {marks['paths']['stream']['test']}"
    if leak == "json-key":
        logs[1]["jsonPayload"][marks["paths"]["abort"]["test"]] = 1
    if leak == "metric-label":
        metrics.append(f'llm_d_epp_request_total{{fairness_id="{marks["paths"]["chat"]["test"]}"}} 1')
    files = {"cloud-logging": (exp / "cloud-logging.json", json.dumps(logs)),
             "engine-stdout": (exp / "engine.log", "\n".join(engine) + "\n"),
             "traces": (exp / "traces" / "spans.jsonl", "\n".join(json.dumps(s) for s in spans) + "\n"),
             "metrics": (exp / "metrics" / "decode.txt", "\n".join(metrics) + "\n")}
    for sink, (path, text) in files.items():
        if sink != drop:
            path.write_text(text)


def test_example_plan_is_valid(plan):
    assert markers.validate_plan(plan) == []


def test_markers_are_unique_and_prefixed(plan):
    m = markers.generate(plan)
    values = [v for p in m["paths"].values() for v in (p["test"], p["control"])]
    assert len(values) == len(set(values))
    assert all(v.startswith(("dik8s-test-marker-", "dik8s-control-marker-")) for v in values)


def test_clean_exports_pass(tmp_path, plan, marks):
    write_clean(tmp_path, plan, marks)
    r = markers.scan(plan, marks, tmp_path)
    assert r["status"] == "PASS", r


@pytest.mark.parametrize("leak", ["log-value", "span-allowed-key", "span-name", "json-key", "metric-label"])
def test_any_leak_fails(tmp_path, plan, marks, leak):
    write_clean(tmp_path, plan, marks, leak=leak)
    r = markers.scan(plan, marks, tmp_path)
    assert r["status"] == "FAIL"
    leaks = [l for s in r["sinks"] for l in s["leaks"]]
    assert leaks and all(set(l) == {"path_id", "file", "record", "json_path"} for l in leaks)


def test_leak_evidence_does_not_store_content(tmp_path, plan, marks):
    write_clean(tmp_path, plan, marks, leak="log-value")
    r = markers.scan(plan, marks, tmp_path)
    rec = markers.evidence_record(plan, r, T_IN, T_IN, "0" * 64, [])
    text = json.dumps(rec)
    assert "Test marker" not in text and marks["paths"]["chat"]["test"] not in text


@pytest.mark.parametrize("sink", ["cloud-logging", "engine-stdout", "traces", "metrics"])
def test_missing_required_sink_is_inconclusive(tmp_path, plan, marks, sink):
    write_clean(tmp_path, plan, marks, drop=sink)
    r = markers.scan(plan, marks, tmp_path)
    assert r["status"] == "INCONCLUSIVE"
    assert next(s for s in r["sinks"] if s["sink"] == sink)["reason"].startswith("sink missing")


def test_no_telemetry_at_all_is_inconclusive_not_pass(tmp_path, plan, marks):
    r = markers.scan(plan, marks, tmp_path)
    assert r["status"] == "INCONCLUSIVE"


def test_empty_sink_is_inconclusive(tmp_path, plan, marks):
    write_clean(tmp_path, plan, marks)
    (tmp_path / "exports" / "engine.log").write_text("")
    assert markers.scan(plan, marks, tmp_path)["status"] == "INCONCLUSIVE"


def test_absent_positive_control_is_inconclusive(tmp_path, plan, marks):
    write_clean(tmp_path, plan, marks, control=False)
    r = markers.scan(plan, marks, tmp_path)
    assert r["status"] == "INCONCLUSIVE"
    assert "positive control absent" in next(s for s in r["sinks"] if s["sink"] == "cloud-logging")["reason"]


def test_records_outside_window_do_not_count(tmp_path, plan, marks):
    write_clean(tmp_path, plan, marks, ts=T_OUT)
    r = markers.scan(plan, marks, tmp_path)
    cl = next(s for s in r["sinks"] if s["sink"] == "cloud-logging")
    assert cl["status"] == "INCONCLUSIVE" and cl["records_in_window"] == 0


def test_leak_outside_window_is_not_attributed_to_this_run(tmp_path, plan, marks):
    write_clean(tmp_path, plan, marks, leak="log-value", ts=T_OUT)
    cl = next(s for s in markers.scan(plan, marks, tmp_path)["sinks"] if s["sink"] == "cloud-logging")
    assert cl["leaks"] == []


def test_unsent_path_is_inconclusive(tmp_path, plan, marks):
    write_clean(tmp_path, plan, marks)
    marks["paths"]["oversize"]["sent"] = False
    r = markers.scan(plan, marks, tmp_path)
    assert r["status"] == "INCONCLUSIVE" and r["unsent_paths"] == ["oversize"]


def test_optional_sink_missing_does_not_block_pass(tmp_path, plan, marks):
    p = copy.deepcopy(plan)
    p["sinks"].append({"id": "extra", "format": "text", "glob": "exports/none/*.txt", "required": False,
                       "positive_control": "records-in-window", "covers": ["optional"]})
    write_clean(tmp_path, p, marks)
    r = markers.scan(p, marks, tmp_path)
    assert r["status"] == "PASS"
    rec = markers.evidence_record(p, r, T_IN, T_IN, "0" * 64, [])
    assert rec["status"] == "INCONCLUSIVE"  # the evidence record never passes with an inconclusive assertion


def test_markers_from_another_plan_are_rejected(tmp_path, plan, marks):
    other = copy.deepcopy(marks)
    other["run_id"] = "another-run-id"
    assert markers.scan(plan, other, tmp_path)["status"] == "ERROR"


def test_invalid_plan_is_error(plan, marks, tmp_path):
    p = copy.deepcopy(plan)
    p["window"]["end"] = p["window"]["start"]
    assert markers.scan(p, marks, tmp_path)["status"] == "ERROR"


def test_send_refuses_without_confirmation(plan, marks):
    with pytest.raises(PermissionError, match="lab-confirm"):
        markers.send(plan, marks, "https://lab.example.test/v1/chat/completions", ["lab.example.test"], False, "m", None,
                     opener=_no_network)


def test_send_refuses_unlisted_host(plan, marks):
    with pytest.raises(PermissionError, match="allowlist"):
        markers.send(plan, marks, "https://api.example.com/v1/chat/completions", ["*.lab.example.test"], True, "m", None,
                     opener=_no_network)


def test_send_marks_paths_and_puts_control_in_query(plan, marks):
    seen = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=-1):
            return b""

    def fake(req, timeout):
        seen.append(req)
        return Resp()

    for p in marks["paths"].values():
        p["sent"] = False
    out = markers.send(plan, marks, "https://gw.lab.example.test/v1/chat/completions", ["*.lab.example.test"], True,
                       "support-assistant", "synthetic-token", opener=fake)
    assert all(p["sent"] for p in out["paths"].values())
    assert len(seen) == len(plan["paths"])
    for req in seen:
        assert "dik8s_control=dik8s-control-marker-" in req.full_url
        assert b"dik8s-test-marker-" in req.data
    auth = [r.get_header("Authorization") for r in seen]
    assert auth.count(None) == 1  # the auth-failure path sends no token


def test_send_unreachable_marks_unsent(plan, marks):
    import urllib.error

    def refuse(req, timeout):
        raise urllib.error.URLError("connection refused")

    out = markers.send(plan, marks, "https://gw.lab.example.test/x", ["*.lab.example.test"], True, "m", None, opener=refuse)
    assert not any(p["sent"] for p in out["paths"].values())


def _no_network(*a, **k):
    raise AssertionError("network must not be used")
