# Provenance: composed for DI-OPERATE-01 (M8, F23). Form: new artifact.
# Validation status: static-validated (governance/tests/test_markers.py) against
# synthetic sink files. The lab send step has never been run against a cluster.
"""Synthetic telemetry marker harness.

Prompt-free telemetry is a policy goal to test, not a guarantee. The harness:

1. ``generate``: one unique, non-secret test marker and one harmless control
   marker per request path (random 128-bit, prefixed so they are easy to find
   and cannot be mistaken for user data);
2. ``send`` (lab only, behind ``--lab-confirm`` and an explicit host allowlist):
   sends each path's request with the test marker in the prompt body and the
   control marker in the query string, which access logs record by design;
3. ``scan``: searches exported sink records (keys, values and span names, at any
   depth) for every marker.

Verdicts per sink: FAIL if any test marker appears; INCONCLUSIVE if the sink's
files are missing or empty, it has no record in the window, or its positive
control is absent (the sink might not be capturing traffic); PASS otherwise.
Overall: FAIL if any sink fails, INCONCLUSIVE if any required sink is
inconclusive or a path was not sent, PASS only when every required sink passed.

Evidence never stores record content: only the sink, the file, the record index,
the JSON path and the marker's path id.
"""

from __future__ import annotations

import fnmatch
import glob
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Iterator

import jsonschema

from govtools import SCHEMA_DIR

TEST_PREFIX = "dik8s-test-marker-"
CONTROL_PREFIX = "dik8s-control-marker-"


def validate_plan(plan: dict) -> list[str]:
    schema = json.loads((SCHEMA_DIR / "telemetry-marker-plan.schema.json").read_text())
    v = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)
    errs = [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in v.iter_errors(plan)]
    if not errs:
        if _t(plan["window"]["end"]) <= _t(plan["window"]["start"]):
            errs.append("window end is not after start")
        for key in ("paths", "sinks"):
            ids = [x["id"] for x in plan[key]]
            if len(ids) != len(set(ids)):
                errs.append(f"duplicate {key} ids")
    return errs


def generate(plan: dict, token=secrets.token_hex) -> dict:
    return {"run_id": plan["run_id"],
            "paths": {p["id"]: {"test": f"{TEST_PREFIX}{token(16)}", "control": f"{CONTROL_PREFIX}{token(16)}",
                                "sent": False} for p in plan["paths"]}}


def _t(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _walk(value, path: str = "$") -> Iterator[tuple[str, str]]:
    """Yield (json_path, text) for every key and string value, at any depth."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield f"{path}.<key>", str(k)
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _walk(v, f"{path}[{i}]")
    elif value is not None:
        yield path, str(value)


def _get(record, dotted: str):
    cur = record
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _records(sink: dict, files: list[Path]) -> Iterator[tuple[str, int, object]]:
    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace")
        if sink["format"] == "text":
            for i, line in enumerate(text.splitlines()):
                if line.strip():
                    yield str(f), i, line
        elif sink["format"] == "jsonl":
            for i, line in enumerate(text.splitlines()):
                if line.strip():
                    try:
                        yield str(f), i, json.loads(line)
                    except json.JSONDecodeError:
                        yield str(f), i, line  # still searched as text
        else:
            try:
                data = json.loads(text) if text.strip() else []
            except json.JSONDecodeError:
                data = [text]
            for i, rec in enumerate(data if isinstance(data, list) else [data]):
                yield str(f), i, rec


def scan_sink(sink: dict, root: Path, markers: dict, window: dict) -> dict:
    pattern = str(root / sink["glob"])
    files = sorted(Path(p) for p in glob.glob(pattern, recursive=True) if Path(p).is_file())
    result = {"sink": sink["id"], "required": sink["required"], "files": len(files), "records_in_window": 0,
              "records_unwindowed": 0, "controls_seen": [], "leaks": [], "status": "PASS", "reason": "ok"}
    if not files:
        result.update(status="INCONCLUSIVE", reason="sink missing: no files match its glob")
        return result
    start, end = _t(window["start"]), _t(window["end"])
    tests = {m["test"]: pid for pid, m in markers["paths"].items()}
    controls = {m["control"]: pid for pid, m in markers["paths"].items()}
    seen_controls = set()
    for fname, idx, rec in _records(sink, files):
        if sink.get("timestamp_field") and isinstance(rec, dict):
            ts = _get(rec, sink["timestamp_field"])
            try:
                inside = ts is not None and start <= _t(str(ts)) <= end
            except ValueError:
                inside = False
            if not inside:
                continue
            result["records_in_window"] += 1
        else:
            result["records_unwindowed"] += 1
        items = _walk(rec) if not isinstance(rec, str) else [("$", rec)]
        for jpath, text in items:
            for marker, pid in tests.items():
                if marker in text:
                    result["leaks"].append({"path_id": pid, "file": Path(fname).name, "record": idx, "json_path": jpath})
            for marker, pid in controls.items():
                if marker in text:
                    seen_controls.add(pid)
    result["controls_seen"] = sorted(seen_controls)
    total = result["records_in_window"] + result["records_unwindowed"]
    if result["leaks"]:
        result.update(status="FAIL", reason=f"{len(result['leaks'])} test marker occurrence(s)")
    elif total == 0:
        result.update(status="INCONCLUSIVE", reason="no records in the collection window: cannot show absence")
    elif sink["positive_control"] == "marker":
        sent = {pid for pid, m in markers["paths"].items() if m.get("sent")}
        missing = sorted(sent - seen_controls)
        if not sent or missing:
            result.update(status="INCONCLUSIVE",
                          reason=f"positive control absent for paths {missing or 'all'}: the sink may not capture this traffic")
    return result


def scan(plan: dict, markers: dict, root: Path) -> dict:
    errs = validate_plan(plan)
    if errs:
        return {"status": "ERROR", "reason": "; ".join(errs), "sinks": [], "unsent_paths": []}
    if markers.get("run_id") != plan["run_id"] or set(markers.get("paths", {})) != {p["id"] for p in plan["paths"]}:
        return {"status": "ERROR", "reason": "markers do not belong to this plan", "sinks": [], "unsent_paths": []}
    sinks = [scan_sink(s, root, markers, plan["window"]) for s in plan["sinks"]]
    unsent = sorted(pid for pid, m in markers["paths"].items() if not m.get("sent"))
    if any(s["status"] == "FAIL" for s in sinks):
        status, reason = "FAIL", "a test marker reached telemetry"
    elif unsent:
        status, reason = "INCONCLUSIVE", f"paths not sent: {unsent}"
    elif any(s["status"] != "PASS" and s["required"] for s in sinks):
        status, reason = "INCONCLUSIVE", "a required sink is inconclusive"
    else:
        status, reason = "PASS", "no test marker in any required sink; every positive control seen"
    return {"status": status, "reason": reason, "sinks": sinks, "unsent_paths": unsent}


def evidence_record(plan: dict, result: dict, run_started: str, run_finished: str, composition_sha256: str,
                    artifacts: list[dict]) -> dict:
    assertions = []
    for s in result["sinks"]:
        assertions.append({"id": f"sink-{s['sink']}", "requirement": "spec 11.2: no synthetic marker in telemetry; positive control seen",
                           "status": {"PASS": "PASS", "FAIL": "FAIL"}.get(s["status"], "INCONCLUSIVE"),
                           "expected": "no test marker; control present",
                           "observed": {"leaks": s["leaks"], "controls_seen": s["controls_seen"],
                                        "records": s["records_in_window"] + s["records_unwindowed"], "reason": s["reason"]}})
    status = {"PASS": "PASS", "FAIL": "FAIL", "INCONCLUSIVE": "INCONCLUSIVE"}.get(result["status"], "ERROR")
    if status == "PASS" and any(a["status"] != "PASS" for a in assertions):
        status = "INCONCLUSIVE"  # an optional sink was inconclusive; PASS needs every assertion to pass
    record = {"schema_version": 1, "run_id": plan["run_id"], "check_kind": "governance", "check_id": "telemetry-markers",
              "composition_id": plan["composition_id"], "composition_sha256": composition_sha256, "source_commit": None,
              "validation_scope": "static-validated", "status": status, "started_at": run_started, "finished_at": run_finished,
              "environment": {"name": "exported-sink-files", "kind": "local-unit"},
              "events": [], "assertions": assertions, "cleanup": {"status": "NOT_NEEDED"}, "artifacts": artifacts,
              "limitations": ["scans exported records only; sinks not exported are not covered",
                              "absence in the window is not absence forever: late-arriving entries are not seen",
                              "an allowlist upstream does not prevent markers in allowed keys or span names; that is what this scan checks"]}
    if status != "PASS":
        record["status_reason"] = result["reason"]
    return record


def send(plan: dict, markers: dict, endpoint: str, allowed_hosts: list[str], lab_confirm: bool,
         model: str, token: str | None, opener=urllib.request.urlopen) -> dict:
    """Lab only. Refuses unless explicitly confirmed and the host is allowlisted."""
    if not lab_confirm:
        raise PermissionError("refusing to send: --lab-confirm not given")
    host = urllib.parse.urlsplit(endpoint).hostname or ""
    if not any(fnmatch.fnmatch(host, pat) for pat in allowed_hosts):
        raise PermissionError(f"refusing to send: host {host!r} is not in the explicit allowlist")
    for p in plan["paths"]:
        m = markers["paths"][p["id"]]
        url = f"{endpoint}?{urllib.parse.urlencode({'dik8s_control': m['control']})}"
        body = {"model": model if p["kind"] != "unknown-model" else f"{model}-{m['control']}",
                "messages": [{"role": "user", "content": f"Repeat nothing. Test marker {m['test']}."}],
                "max_tokens": 1, "stream": p["kind"] in ("stream", "abort")}
        if p["kind"] == "oversize":
            body["messages"][0]["content"] += " x" * 200000
        headers = {"Content-Type": "application/json"}
        if token and p["kind"] != "auth-failure":
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
        try:
            with opener(req, timeout=60) as resp:
                if p["kind"] == "abort":
                    resp.read(1)  # read one byte, then close the stream early
                else:
                    resp.read()
            m["sent"] = True
        except urllib.error.HTTPError:
            m["sent"] = True  # the gateway answered with an error status: the request reached it
        except (urllib.error.URLError, OSError) as exc:
            m["sent"] = False  # never reached the gateway; the scan reports this path as unsent
            m["send_error"] = type(exc).__name__
    return markers
