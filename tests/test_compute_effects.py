"""Unit tests for benchmarks/scripts/compute_effects.py.

The numbers below are synthetic test inputs chosen to make the arithmetic easy
to check by hand. They are not measurements and say nothing about any cluster.
"""

import csv
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "benchmarks", "scripts"))

import compute_effects  # noqa: E402

TEMPLATE = os.path.join(ROOT, "benchmarks", "results-template", "routing-offload-2x2.csv")


def write_csv(rows):
    handle = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, newline="")
    writer = csv.DictWriter(handle, fieldnames=["cell", "routing", "cpu_tier", "benchmark", "goodput_rps"])
    writer.writeheader()
    writer.writerows(rows)
    handle.close()
    return handle.name


class ComputeEffectsTest(unittest.TestCase):
    def test_effects_and_interaction(self):
        synthetic = {"A": 1.0, "B": 3.0, "C": 2.0, "D": 7.0}
        result = compute_effects.effects_for(synthetic)
        self.assertEqual(result["routing_effect_b_minus_a"], 2.0)
        self.assertEqual(result["routing_effect_d_minus_c"], 5.0)
        self.assertEqual(result["cpu_tier_effect_c_minus_a"], 1.0)
        self.assertEqual(result["cpu_tier_effect_d_minus_b"], 4.0)
        self.assertEqual(result["interaction"], 3.0)

    def test_empty_template_is_reported_incomplete(self):
        report = compute_effects.compute(compute_effects.load_rows(TEMPLATE), "goodput_rps")
        self.assertEqual(set(report), {"same-load", "many-prefixes", "sessions"})
        for result in report.values():
            self.assertEqual(result["status"], "incomplete")
            self.assertEqual(result["missing_cells"], ["A", "B", "C", "D"])
        self.assertEqual(compute_effects.main([TEMPLATE]), 1)

    def test_duplicate_cell_is_rejected(self):
        path = write_csv([
            {"cell": "A", "routing": "off", "cpu_tier": "off", "benchmark": "x", "goodput_rps": "1"},
            {"cell": "A", "routing": "off", "cpu_tier": "off", "benchmark": "x", "goodput_rps": "2"},
        ])
        try:
            with self.assertRaises(ValueError):
                compute_effects.compute(compute_effects.load_rows(path), "goodput_rps")
        finally:
            os.unlink(path)

    def test_unknown_metric_is_rejected(self):
        with self.assertRaises(ValueError):
            compute_effects.compute(compute_effects.load_rows(TEMPLATE), "not_a_column")


if __name__ == "__main__":
    unittest.main()
