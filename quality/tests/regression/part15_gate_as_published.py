# Regression fixture: quality/gate.py from Part 15, "Quality-aware promotion criteria".
# Form: as published (13 December 2026 snapshot, source sha256 prefix 40bfbd91b3d0), copied
# byte for byte below this header. Kept only so tests/test_part15_regressions.py can show its
# defects. Never use it as a gate; the replacement is quality/qgate/gate.py.
# ruff: noqa
#!/usr/bin/env python3
"""Promotion gate. Exit 0: promote. Exit 1: roll back. Exit 2: hold."""
import json, math, sys

g = json.load(open(sys.argv[1]))          # gate-input.json from the replay and grading steps
c, cand, base = g["criteria"], g["candidate"], g["baseline"]


def quality():
    if g["canary_new_failures"] > 0:                  # one new canary failure is enough
        return "fail"
    d = [x - y for x, y in g["paired_scores"]]       # same items, candidate minus baseline
    if len(d) < c["min_items"]:
        return "hold"
    mean = sum(d) / len(d)
    half = 1.96 * math.sqrt(sum((x - mean) ** 2 for x in d) / (len(d) - 1)) / math.sqrt(len(d))
    if mean - half >= -c["quality_margin"]:
        return "pass"
    return "fail" if mean + half < -c["quality_margin"] else "hold"


def compare(key, limit, higher_is_better=False):    # candidate against baseline x limit
    if cand.get(key) is None or base.get(key) is None:
        return "hold"
    ok = cand[key] >= base[key] * limit if higher_is_better else cand[key] <= base[key] * limit
    return "pass" if ok else "fail"


verdicts = {
    "quality": quality(),
    "ttft_p95": compare("ttft_p95", c["latency_ratio"]),
    "tpot_p95": compare("tpot_p95", c["latency_ratio"]),
    "goodput": compare("request_goodput", 1.0, higher_is_better=True),
    "errors": compare("error_rate", 1.0 + c["error_margin"]),
    "cost": compare("cost_per_good_request", 1.0 + c["cost_margin"]),
}
for key in ("ttft_p95", "tpot_p95"):                 # the SLO holds whatever the baseline did
    if cand.get(key) is not None and cand[key] > c[key + "_slo"]:
        verdicts[key] = "fail"
print(json.dumps(verdicts, indent=2))
sys.exit(1 if "fail" in verdicts.values() else 2 if "hold" in verdicts.values() else 0)
