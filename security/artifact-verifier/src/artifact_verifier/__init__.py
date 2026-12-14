"""Download-then-verify gate for model and adapter artifacts.

Provenance: composed for DI-OPERATE-01 (Part 9 Step 8, spec 5.2). Signature
format and verification from sigstore/model-transparency (PyPI model-signing)
1.1.1: an in-toto statement over every file, in a Sigstore bundle signed with
an elliptic-curve key. Validation status: static-validated by the offline tests
in tests/; not integration-validated and not run on a GPU.
"""

__version__ = "0.1.0"
