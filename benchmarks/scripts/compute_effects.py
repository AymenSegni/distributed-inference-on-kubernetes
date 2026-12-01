#!/usr/bin/env python3
"""Compute the routing and CPU-tier effects from a filled-in 2x2 results table.

Part 6 of the series measures routing and the CPU tier in four cells:

    A: routing off, CPU tier off     B: routing on,  CPU tier off
    C: routing off, CPU tier on      D: routing on,  CPU tier on

and reads each effect twice:

    routing effect   = B - A,  and again as D - C
    CPU tier effect  = C - A,  and again as D - B
    interaction      = (D - C) - (B - A)

Input is a CSV with the columns of benchmarks/results-template/routing-offload-2x2.csv.
Copy the template, fill in your own measurements, and run:

    python3 benchmarks/scripts/compute_effects.py my-results.csv --metric goodput_rps

The script only does arithmetic on numbers you measured. It refuses to report an
effect when any of the four cells for a benchmark is empty.
"""

from __future__ import annotations

import argparse
import csv
import sys
from typing import Dict, List, Optional

CELLS = ("A", "B", "C", "D")


def load_rows(path: str) -> List[Dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def parse_value(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    return float(text)


def effects_for(values: Dict[str, float]) -> Dict[str, float]:
    a, b, c, d = (values[cell] for cell in CELLS)
    return {
        "routing_effect_b_minus_a": b - a,
        "routing_effect_d_minus_c": d - c,
        "cpu_tier_effect_c_minus_a": c - a,
        "cpu_tier_effect_d_minus_b": d - b,
        "interaction": (d - c) - (b - a),
    }


def compute(rows: List[Dict[str, str]], metric: str) -> Dict[str, Dict[str, object]]:
    if rows and metric not in rows[0]:
        raise ValueError(f"metric column {metric!r} not found; columns are {sorted(rows[0])}")

    by_benchmark: Dict[str, Dict[str, Optional[float]]] = {}
    for row in rows:
        cell = row.get("cell", "").strip()
        benchmark = row.get("benchmark", "").strip()
        if cell not in CELLS:
            raise ValueError(f"unexpected cell {cell!r}; expected one of {CELLS}")
        slot = by_benchmark.setdefault(benchmark, {})
        if cell in slot:
            raise ValueError(f"cell {cell} appears twice for benchmark {benchmark!r}")
        slot[cell] = parse_value(row.get(metric))

    report: Dict[str, Dict[str, object]] = {}
    for benchmark, values in by_benchmark.items():
        missing = [cell for cell in CELLS if values.get(cell) is None]
        if missing:
            report[benchmark] = {"status": "incomplete", "missing_cells": missing}
            continue
        report[benchmark] = {"status": "ok", **effects_for({k: float(v) for k, v in values.items()})}
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv_path", help="filled-in copy of routing-offload-2x2.csv")
    parser.add_argument("--metric", default="goodput_rps", help="column to compare (default: goodput_rps)")
    args = parser.parse_args(argv)

    try:
        report = compute(load_rows(args.csv_path), args.metric)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    incomplete = False
    for benchmark, result in report.items():
        print(f"[{benchmark}] metric={args.metric}")
        if result["status"] != "ok":
            incomplete = True
            print(f"  incomplete: missing cells {', '.join(result['missing_cells'])}")
            continue
        for name, value in result.items():
            if name != "status":
                print(f"  {name:28s} {value:+.4f}")
        if abs(result["routing_effect_b_minus_a"] - result["routing_effect_d_minus_c"]) > 1e-12:
            print("  the two readings of the routing effect differ: the changes interact")
    return 1 if incomplete else 0


if __name__ == "__main__":
    sys.exit(main())
