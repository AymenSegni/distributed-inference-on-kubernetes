# Promotion gate regression cases

`base.passing-candidate.json` passes every check. Each `*.patch.json` turns it into one case from spec 12.3 (missing goodput, zero goodput in both arms, negative cost, one pair, identical tiny sample, hidden slice regression, duplicate pairs, non-finite values, mismatched composition and more) with RFC 6902 operations, plus `pairs_spec` and `raw_text` as documented in [../../gate_fixtures.py](../../gate_fixtures.py). Each patch names the expected decision. All values are synthetic.

Provenance: composed for DI-OPERATE-01. Validation status: static-validated by ../../test_gate.py. Dependencies: those of the parent project. Cost: none. Cleanup: nothing to remove.
