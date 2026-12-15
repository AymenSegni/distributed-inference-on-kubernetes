# Provenance: composed for DI-OPERATE-01 (M7). Validation status: these are the unit tests.
"""The human worksheet and the machine schema describe the same structure."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from finops_calc.calculator import INPUT_SCHEMA, run

WORKSHEET = Path(__file__).resolve().parent.parent / "worksheet" / "cost-worksheet.v1.yaml"


def schema_paths(schema: dict, defs: dict, prefix: str = "") -> set[str]:
    if "$ref" in schema:
        schema = defs[schema["$ref"].split("/")[-1]]
    paths = set()
    for key, sub in schema.get("properties", {}).items():
        path = f"{prefix}{key}"
        paths.add(path)
        if "$ref" in sub:
            sub = defs[sub["$ref"].split("/")[-1]]
        if sub.get("type") == "object" and "properties" in sub:
            paths |= schema_paths(sub, defs, path + ".")
        elif sub.get("type") == "array" and isinstance(sub.get("items"), dict):
            item = sub["items"]
            if "$ref" in item:
                item = defs[item["$ref"].split("/")[-1]]
            paths |= schema_paths(item, defs, path + "[].")
    return paths


def doc_paths(doc, prefix: str = "") -> set[str]:
    paths = set()
    if isinstance(doc, dict):
        for key, value in doc.items():
            path = f"{prefix}{key}"
            paths.add(path)
            if isinstance(value, dict):
                paths |= doc_paths(value, path + ".")
            elif isinstance(value, list) and value and isinstance(value[0], dict):
                paths |= doc_paths(value[0], path + "[].")
    return paths


def test_worksheet_keys_exist_in_schema():
    schema = json.loads(INPUT_SCHEMA.read_text())
    allowed = schema_paths(schema, schema["$defs"])
    sheet = yaml.safe_load(WORKSHEET.read_text())
    unknown = {p for p in doc_paths(sheet) if not p.startswith("requests.fleet.success_evidence.")} - allowed
    assert unknown == set()


def test_worksheet_covers_every_required_top_level_block():
    schema = json.loads(INPUT_SCHEMA.read_text())
    sheet = yaml.safe_load(WORKSHEET.read_text())
    assert set(schema["required"]) <= set(sheet)


def test_unfilled_worksheet_is_rejected_not_computed():
    sheet = yaml.safe_load(WORKSHEET.read_text())
    report = run(json.dumps(sheet))
    assert report["status"] == "INVALID" and report["errors"]
    assert "billed_total" not in report
