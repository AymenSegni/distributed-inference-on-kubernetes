# Provenance: composed for DI-OPERATE-01 (M9, F06). Validation status: test helper.
"""Materialise the promotion-gate regression fixtures.

Each case in tests/fixtures/gate is a patch on base.passing-candidate.json:
RFC 6902 JSON Patch operations (add, remove, replace), plus two documented
extensions: ``pairs_spec`` regenerates quality.pairs from
[slice, tasks, candidate-only passes, baseline-only passes, both fail] rows, and
``raw_text`` produces a non-finite or truncated JSON text. Every score is
synthetic.

    uv run python tests/gate_fixtures.py OUTDIR   # writes every case as a full input file
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "gate"
BASE = FIXTURES / "base.passing-candidate.json"


def make_pairs(spec: list[list]) -> list[dict]:
    out, i = [], 0
    for sl, n, b, c, d in spec:
        for j in range(n):
            if j < b:
                cv, bv = 1, 0
            elif j < b + c:
                cv, bv = 0, 1
            elif j < b + c + d:
                cv, bv = 0, 0
            else:
                cv, bv = 1, 1
            out.append({"pair_id": f"p{i:05d}", "task_id": f"{sl}-t{j:04d}", "slice": sl, "candidate": cv, "baseline": bv})
            i += 1
    return out


def _unescape(token: str) -> str:
    return token.replace("~1", "/").replace("~0", "~")


def apply_patch(doc, ops):
    doc = copy.deepcopy(doc)
    for op in ops:
        parts = [_unescape(p) for p in op["path"].split("/")[1:]]
        parent = doc
        for p in parts[:-1]:
            parent = parent[int(p)] if isinstance(parent, list) else parent[p]
        last = parts[-1]
        if op["op"] == "remove":
            if isinstance(parent, list):
                parent.pop(int(last))
            else:
                del parent[last]
        elif op["op"] in ("add", "replace"):
            if isinstance(parent, list):
                if last == "-":
                    parent.append(op["value"])
                elif op["op"] == "add":
                    parent.insert(int(last), op["value"])
                else:
                    parent[int(last)] = op["value"]
            else:
                parent[last] = op["value"]
        else:
            raise ValueError(f"unsupported op {op['op']}")
    return doc


def cases() -> dict[str, dict]:
    base = json.loads(BASE.read_text())
    out = {"passing-candidate": {"text": BASE.read_text(), "expected_decision": "PROMOTE_ELIGIBLE", "expected_check": None}}
    for path in sorted(FIXTURES.glob("*.patch.json")):
        patch = json.loads(path.read_text())
        doc = apply_patch(base, patch["operations"])
        if "pairs_spec" in patch:
            doc["quality"]["pairs"] = make_pairs(patch["pairs_spec"])
        text = json.dumps(doc, indent=1)
        if patch.get("raw_text") == "nonfinite":
            text = text.replace('"request_goodput": 41.0', '"request_goodput": NaN', 1)
            assert "NaN" in text
        elif patch.get("raw_text") == "truncate":
            text = text[:500]
        out[path.name.removesuffix(".patch.json")] = {"text": text, "expected_decision": patch["expected_decision"],
                                                       "expected_check": patch["expected_check"]}
    return out


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=True)
    for name, case in cases().items():
        (target / f"{name}.json").write_text(case["text"] + "\n", encoding="utf-8")
    print(f"wrote {len(cases())} inputs to {target}")
