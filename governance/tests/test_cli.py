# Provenance: composed for DI-OPERATE-01 (M8). Validation status: these are the unit tests.
"""Governance CLI exit codes and evidence records."""

from __future__ import annotations

import json

import jsonschema
import yaml

from govtools import REPO_ROOT, SCHEMA_DIR
from govtools.cli import main

PLAN = REPO_ROOT / "governance" / "telemetry-markers" / "plan.example.yaml"


def test_inventory_command_passes():
    assert main(["inventory"]) == 0


def test_placement_command_passes(capsys):
    assert main(["placement"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"


def test_markers_scan_without_exports_is_inconclusive_with_valid_evidence(tmp_path, capsys):
    out = tmp_path / "markers.json"
    assert main(["markers", "generate", "--plan", str(PLAN), "--out", str(out)]) == 0
    ev = tmp_path / "ev.json"
    code = main(["markers", "scan", "--plan", str(PLAN), "--markers", str(out), "--root", str(tmp_path),
                 "--evidence-out", str(ev), "--composition-sha256", "0" * 64])
    assert code == 3
    record = json.loads(ev.read_text())
    jsonschema.validate(record, json.loads((SCHEMA_DIR / "evidence-result.schema.json").read_text()))
    assert record["status"] == "INCONCLUSIVE" and record["check_kind"] == "governance"


def test_send_without_lab_confirm_refused(tmp_path):
    out = tmp_path / "markers.json"
    main(["markers", "generate", "--plan", str(PLAN), "--out", str(out)])
    code = main(["markers", "send", "--plan", str(PLAN), "--markers", str(out),
                 "--endpoint", "https://gw.lab.example.test/v1/chat/completions", "--allowed-host", "*.lab.example.test"])
    assert code == 2
    assert not any(p["sent"] for p in json.loads(out.read_text())["paths"].values())


def test_unsafe_routing_fails(tmp_path, capsys):
    routing = yaml.safe_load((REPO_ROOT / "governance" / "placement" / "routing.yaml").read_text())
    routing["routes"][2]["pool"] = "support-assistant"
    path = tmp_path / "routing.yaml"
    path.write_text(yaml.safe_dump(routing))
    assert main(["placement", "--routing", str(path)]) == 1
