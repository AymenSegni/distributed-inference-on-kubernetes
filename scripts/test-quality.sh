#!/usr/bin/env bash
# Offline tests for Part 15's evaluation and promotion gate (DI-OPERATE-01, M9).
#
# Runs quality/ unit tests (statistics, gate regression fixtures, datasets,
# records, provenance, Part 15 regressions, static checks of manifests/15-quality)
# and validates the committed examples. No network after uv has cached the pinned
# packages; no cluster, GPU or cloud account.
#
# Usage: scripts/test-quality.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export UV_LINK_MODE="${UV_LINK_MODE:-copy}"
cd "${ROOT}/quality"
run() { uv run --frozen --python 3.12 "$@"; }

echo "=== quality unit tests"
run pytest

echo "=== examples"
run python -m qgate dataset examples/datasets/support-golden.manifest.yaml
run python -m qgate record examples/eval-record.yaml
run python -m qgate judge examples/judge-calibration.example.yaml
run python -m qgate provenance examples/adapter-provenance.example.yaml \
  --adapter-dir examples/synthetic-adapter --lock "${ROOT}/compositions/b1-operating-target.lock.yaml"

echo "test-quality: all checks passed"
