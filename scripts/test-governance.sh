#!/usr/bin/env bash
# Offline tests for Part 14's data governance (DI-OPERATE-01, M8).
#
# Runs governance/ unit tests (inventory, placement, telemetry markers, CLI) and
# the inventory and placement checks on the committed files. No network after
# uv has cached the pinned packages; no cluster, GPU or cloud account. The
# marker harness's lab send step is never run here.
#
# Usage: scripts/test-governance.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export UV_LINK_MODE="${UV_LINK_MODE:-copy}"
cd "${ROOT}/governance"

echo "=== governance unit tests"
uv run --frozen --python 3.12 pytest

echo "=== data inventory"
uv run --frozen --python 3.12 python -m govtools inventory

echo "=== tenant placement"
uv run --frozen --python 3.12 python -m govtools placement >/dev/null
echo "PASS"

echo "test-governance: all checks passed"
