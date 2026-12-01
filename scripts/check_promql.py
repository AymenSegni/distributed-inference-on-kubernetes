#!/usr/bin/env python3
"""Parse every PromQL query in the repository with promtool.

Covers benchmarks/queries/*.promql and the KEDA Prometheus trigger queries in
spec.scaling.keda and spec.prefill.scaling.keda of every manifest.

promtool has no command that checks a bare query, so this script wraps each
query in a recording rule and runs `promtool check rules`, which parses the
expression with Prometheus' own PromQL parser. Queries are separated by blank
lines; lines starting with # are comments. No Prometheus server is contacted.

Usage: python3 scripts/check_promql.py [--promtool PATH]
"""

from __future__ import annotations

import argparse
import glob
import os
import subprocess
import sys
import tempfile

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def queries(path: str):
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    for block in text.split("\n\n"):
        lines = [line for line in block.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        if lines:
            yield " ".join(line.strip() for line in lines)


def trigger_queries():
    for path in sorted(glob.glob(os.path.join(ROOT, "manifests", "**", "*.yaml"), recursive=True)):
        with open(path, encoding="utf-8") as handle:
            documents = [d for d in yaml.safe_load_all(handle) if d]
        for document in documents:
            spec = document.get("spec") or {}
            for role, block in (("decode", spec), ("prefill", spec.get("prefill") or {})):
                keda = ((block.get("scaling") or {}).get("keda") or {})
                for index, trigger in enumerate(keda.get("triggers") or []):
                    query = (trigger.get("metadata") or {}).get("query")
                    if trigger.get("type") == "prometheus" and query:
                        yield os.path.relpath(path, ROOT), role, index, query


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--promtool", default="promtool")
    args = parser.parse_args()

    rules = []
    for path in sorted(glob.glob(os.path.join(ROOT, "benchmarks", "queries", "*.promql"))):
        stem = os.path.splitext(os.path.basename(path))[0].replace("-", "_")
        for index, expr in enumerate(queries(path), start=1):
            rules.append({"record": f"check:{stem}:{index}", "expr": expr})

    for rel, role, index, expr in trigger_queries():
        stem = os.path.splitext(os.path.basename(rel))[0].replace("-", "_")
        rules.append({"record": f"check:{stem}:{role}_trigger_{index}", "expr": expr})

    with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as handle:
        yaml.safe_dump({"groups": [{"name": "companion-queries", "rules": rules}]}, handle)
        rule_file = handle.name
    try:
        result = subprocess.run([args.promtool, "check", "rules", rule_file], capture_output=True, text=True)
    finally:
        os.unlink(rule_file)
    print(result.stdout.strip() or result.stderr.strip())
    print(f"promql queries checked: {len(rules)}")
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
