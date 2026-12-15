#!/usr/bin/env bash
# Run every offline test for Part 12's release engineering (DI-OPERATE-01,
# work package M6). Needs no cluster, no GPU, no cloud account, and applies
# nothing anywhere.
#
#   1. operations/release-gate  pytest: decision scenarios (missing, mismatched,
#                               stale, duplicate, failed, held, qualified, CPU pass
#                               offered for GPU), policy and change-class
#                               validation, CLI exit codes, GitOps structure
#   2. release-gate check-policy  the shipped policy and change classes
#   3. release-gate evaluate      the real state: B1 to production with no evidence
#                                 must HOLD (exit 2)
#   4. kubeconform                manifests/12-gitops against the Argo CD v3.6.6 CRDs
#                                 and Kubernetes v1.36.2 schemas
#   5. yamllint                   the YAML this package added, when yamllint is installed
#
# Usage: scripts/test-release.sh [--strict]
#   --strict  a missing tool (uv, kubeconform, yamllint) fails the run
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"
STRICT=0
[ "${1:-}" = "--strict" ] && STRICT=1
SCHEMAS="${DI_SECURITY_SCHEMAS:-${TMPDIR:-/tmp}/di-security-schemas}"
GATE=(uv run --frozen --project operations/release-gate release-gate)

PASSED=()
FAILED=()
SKIPPED=()

run() {
  local name="$1"
  shift
  echo
  echo "=== ${name}"
  if "$@"; then
    PASSED+=("${name}")
  else
    FAILED+=("${name}")
  fi
}

skip() {
  echo
  echo "=== $1"
  echo "SKIPPED: $2"
  if [ "${STRICT}" = 1 ]; then
    FAILED+=("$1 ($2)")
  else
    SKIPPED+=("$1 ($2)")
  fi
}

have() { command -v "$1" >/dev/null 2>&1; }

gate_tests() { uv run --frozen --project operations/release-gate --directory operations/release-gate pytest -q; }

gate_policy() { "${GATE[@]}" check-policy; }

gate_holds_without_evidence() {
  local empty rc=0
  empty="$(mktemp -d)"
  "${GATE[@]}" evaluate --composition B1 --lock compositions/b1-operating-target.lock.yaml \
    --environment production --change-class in-place --evidence "${empty}" >/dev/null || rc=$?
  rmdir "${empty}"
  if [ "${rc}" -eq 2 ]; then
    echo "HOLD (exit 2), as expected with no evidence"
  else
    echo "FAIL: expected HOLD (exit 2), got exit ${rc}"
    return 1
  fi
}

kubeconform_check() {
  security/kubeconform/fetch-schemas.sh "${SCHEMAS}" || return 1
  kubeconform -strict -summary \
    -schema-location "${SCHEMAS}/crd/{{.Group}}_{{.ResourceKind}}_{{.ResourceAPIVersion}}.json" \
    -schema-location "${SCHEMAS}/core/{{.ResourceKind}}{{.KindSuffix}}.json" \
    manifests/12-gitops/*.yaml manifests/12-gitops/apps/*.yaml
}

yaml_lint() {
  yamllint --strict manifests/12-gitops operations/change-classes.yaml operations/release-policy.yaml operations/release-gate
}

if have uv; then
  run "release-gate (pytest)" gate_tests
  run "release-gate check-policy" gate_policy
  run "release-gate holds with no evidence" gate_holds_without_evidence
else
  skip "release-gate" "uv not found"
fi
if have kubeconform && have uv; then
  run "Part 12 GitOps manifests (kubeconform, pinned schemas)" kubeconform_check
else
  skip "kubeconform" "kubeconform or uv not found"
fi
if have yamllint; then run "yamllint (this package)" yaml_lint; else skip "yamllint" "yamllint not found"; fi

echo
echo "=== Summary: ${#PASSED[@]} passed, ${#FAILED[@]} failed, ${#SKIPPED[@]} skipped"
for n in ${PASSED[@]+"${PASSED[@]}"}; do echo "PASS  ${n}"; done
for n in ${SKIPPED[@]+"${SKIPPED[@]}"}; do echo "SKIP  ${n}"; done
for n in ${FAILED[@]+"${FAILED[@]}"}; do echo "FAIL  ${n}"; done
[ "${#FAILED[@]}" -eq 0 ]
