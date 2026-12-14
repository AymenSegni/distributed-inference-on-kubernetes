#!/usr/bin/env bash
# Run every offline test of the failure runner (DI-OPERATE-01, M4 and M5).
#
# Provenance: composed for this repository. Validation status: the commands
# below are what this script runs; it needs no cluster, no GPU, no cloud
# account and no network once uv has the locked dependencies in its cache.
#
#   1. the failure contract against its schema and cross-reference checks
#   2. the plan for B1 on the CPU tier (read-only)
#   3. pytest: unit, lifecycle, adapter, aggregator and legacy-reproduction tests
#
# Usage: scripts/test-failure-runner.sh [extra pytest arguments]
# Requires: uv 0.9.16 (pinned in operations/failure-runner/pyproject.toml),
# bash and jq (the legacy reproductions run Part 11's published script).
# Side effects: creates operations/failure-runner/.venv; test evidence goes to
# pytest's temporary directories, never to the repository.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT="${ROOT}/operations/failure-runner"
UV="${UV:-uv}"

command -v "${UV}" >/dev/null 2>&1 || { echo "uv not found; install uv 0.9.16" >&2; exit 2; }
command -v jq >/dev/null 2>&1 || { echo "jq not found; the legacy reproductions need it" >&2; exit 2; }

export FAILURE_RUNNER_REQUIRE_LEGACY=1

echo "=== failure contract (schema and cross-references)"
"${UV}" run --project "${PROJECT}" --locked failure-runner --repo-root "${ROOT}" validate-contract

echo "=== plan: B1, cpu tier (read-only)"
plan_file="$(mktemp)"
trap 'rm -f "${plan_file}"' EXIT
rm -f "${plan_file}"
"${UV}" run --project "${PROJECT}" --locked failure-runner --repo-root "${ROOT}" plan --composition B1 --tier cpu --output "${plan_file}"
jq -r '"required: \(.required_total), with an adapter: \(.required_executable)"' "${plan_file}"

echo "=== pytest"
cd "${PROJECT}"
"${UV}" run --locked pytest -p no:cacheprovider -rs "$@"
