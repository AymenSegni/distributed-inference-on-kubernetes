#!/usr/bin/env python3
"""Content checks that generic linters do not cover.

1. Result templates stay empty: no cell in benchmarks/results-template/*.csv may
   hold a number. The series publishes no original measurements, and this
   repository must not either.
2. Embedded JSON parses: every --kv-transfer-config / --kv_transfer_config value
   inside VLLM_ADDITIONAL_ARGS in manifests/ must be valid JSON, and every
   MultiConnector must list its connectors.
3. Every JSON file in the repository parses.

Usage: python3 scripts/check_static_content.py
"""

from __future__ import annotations

import csv
import glob
import json
import os
import re
import sys
from typing import List

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KV_FLAG = re.compile(r"--kv[-_]transfer[-_]config\s+'([^']*)'")


def is_number(text: str) -> bool:
    try:
        float(text.strip())
    except ValueError:
        return False
    return True


def check_templates() -> List[str]:
    problems = []
    paths = sorted(glob.glob(os.path.join(ROOT, "benchmarks", "results-template", "*.csv")))
    if not paths:
        problems.append("no result templates found")
    for path in paths:
        with open(path, newline="", encoding="utf-8") as handle:
            for row_number, row in enumerate(csv.reader(handle), start=1):
                for column, value in enumerate(row, start=1):
                    if value.strip() and is_number(value):
                        rel = os.path.relpath(path, ROOT)
                        problems.append(f"{rel}:{row_number}:{column}: template cell holds a number ({value!r})")
    return problems


def walk(node, found):
    if isinstance(node, dict):
        if node.get("name") == "VLLM_ADDITIONAL_ARGS" and isinstance(node.get("value"), str):
            found.append(node["value"])
        for value in node.values():
            walk(value, found)
    elif isinstance(node, list):
        for value in node:
            walk(value, found)


def check_embedded_json() -> List[str]:
    problems, checked = [], 0
    for path in sorted(glob.glob(os.path.join(ROOT, "manifests", "**", "*.yaml"), recursive=True)):
        rel = os.path.relpath(path, ROOT)
        with open(path, encoding="utf-8") as handle:
            documents = list(yaml.safe_load_all(handle))
        args: List[str] = []
        for document in documents:
            walk(document, args)
        for value in args:
            for raw in KV_FLAG.findall(value):
                checked += 1
                try:
                    config = json.loads(raw)
                except json.JSONDecodeError as error:
                    problems.append(f"{rel}: --kv-transfer-config is not valid JSON: {error}")
                    continue
                if config.get("kv_connector") == "MultiConnector":
                    connectors = config.get("kv_connector_extra_config", {}).get("connectors")
                    if not connectors:
                        problems.append(f"{rel}: MultiConnector without connectors")
    print(f"embedded kv-transfer-config values checked: {checked}")
    return problems


def check_json_files() -> List[str]:
    problems = []
    for path in sorted(glob.glob(os.path.join(ROOT, "**", "*.json"), recursive=True)):
        if "/.schemas" in path or "/node_modules/" in path:
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                json.load(handle)
        except json.JSONDecodeError as error:
            problems.append(f"{os.path.relpath(path, ROOT)}: {error}")
    return problems


def main() -> int:
    problems = check_templates() + check_embedded_json() + check_json_files()
    for problem in problems:
        print(problem)
    print(f"static content checks: {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
