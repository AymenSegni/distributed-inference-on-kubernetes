#!/usr/bin/env python3
"""Validate benchmarks/configs/*.yml with inference-perf's own config loader.

inference-perf v0.7.1 builds its configuration from strict pydantic models
(unknown keys are rejected). This script loads every config through
inference_perf.config.read_config, the function the CLI uses, without sending
any request. It also proves the loader is strict by checking that a copy of a
config with one misspelled key is rejected.

Requires inference-perf==0.7.1 (Python 3.12 or later):
    pip install --require-hashes -r tests/requirements-inference-perf.txt

Usage: python3 scripts/check_inference_perf_configs.py
"""

from __future__ import annotations

import glob
import logging
import os
import sys
import tempfile

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED_VERSION = "0.7.1"


def main() -> int:
    logging.disable(logging.CRITICAL)
    try:
        from importlib.metadata import version

        from inference_perf.config import read_config
    except ImportError as error:
        print(f"inference-perf is not installed: {error}")
        return 2

    installed = version("inference-perf")
    if installed != EXPECTED_VERSION:
        print(f"inference-perf {installed} installed; these configs target {EXPECTED_VERSION}")
        return 2

    paths = sorted(glob.glob(os.path.join(ROOT, "benchmarks", "configs", "*.yml")))
    failures = 0
    for path in paths:
        rel = os.path.relpath(path, ROOT)
        try:
            config = read_config(path)
        except Exception as error:  # the loader raises pydantic and value errors
            failures += 1
            print(f"FAIL {rel}: {error}")
            continue
        print(f"ok   {rel} (load={config.load.type.value}, data={config.data.type.value})")

    # Strictness probe: a misspelled key must be rejected.
    with open(paths[0], encoding="utf-8") as handle:
        probe = yaml.safe_load(handle)
    probe["load"]["intervall"] = probe["load"].pop("interval", 15)
    with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as handle:
        yaml.safe_dump(probe, handle)
        probe_path = handle.name
    try:
        read_config(probe_path)
    except Exception:
        print("ok   strictness probe: a misspelled key (load.intervall) is rejected")
    else:
        failures += 1
        print("FAIL strictness probe: a misspelled key was accepted, so this check proves nothing")
    finally:
        os.unlink(probe_path)

    print(f"inference-perf {installed}: {len(paths)} configs, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
