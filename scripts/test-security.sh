#!/usr/bin/env bash
# Run every offline test for Part 9's trust boundary and artifact integrity
# (DI-OPERATE-01, work package M2). Needs no cluster, no GPU, no cloud account,
# and applies nothing anywhere.
#
#   1. security/tenant-salt       go vet, go test -race (fake ext_proc stream, in-memory gRPC)
#   2. security/request-recorder  go vet, go test -race
#   3. security/artifact-verifier pytest (disposable keys generated per test)
#   4. tests/security             pytest: policy-set checks, effective NetworkPolicy set,
#                                 evidence records; the CPU-lab cases skip without DI_SEC_LAB=1
#   5. kubeconform                manifests/09-security and tests/security/lab against pinned
#                                 schemas (security/kubeconform/fetch-schemas.sh), and the
#                                 negative fixtures in tests/security/fixtures/invalid must fail
#   6. yamllint                   the YAML this package added, when yamllint is installed
#   7. KServe render test         only when KSERVE_V0210_CHECKOUT points at a KServe v0.21.0
#                                 checkout (security/artifact-verifier/kserve-render/README.md)
#
# Usage: scripts/test-security.sh [--strict]
#   --strict  a missing tool (go, uv, kubeconform, yamllint) fails the run; the
#             KServe render test stays opt-in
# Network: Go modules, Python wheels and schemas are downloaded on first use only.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"
STRICT=0
[ "${1:-}" = "--strict" ] && STRICT=1
SCHEMAS="${DI_SECURITY_SCHEMAS:-${TMPDIR:-/tmp}/di-security-schemas}"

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

go_tests() { (cd "$1" && go vet ./... && go test -race -count=1 ./...); }

uv_tests() { uv run --frozen --project "$1" --directory "$1" pytest -q; }

kubeconform_check() {
  security/kubeconform/fetch-schemas.sh "${SCHEMAS}" || return 1
  local status=0 fixture
  local -a loc=(
    -schema-location "${SCHEMAS}/crd/{{.Group}}_{{.ResourceKind}}_{{.ResourceAPIVersion}}.json"
    -schema-location "${SCHEMAS}/core/{{.ResourceKind}}{{.KindSuffix}}.json"
  )
  kubeconform -strict -summary "${loc[@]}" manifests/09-security/*.yaml tests/security/lab/*.yaml || status=1
  for fixture in tests/security/fixtures/invalid/*.yaml; do
    if kubeconform -strict "${loc[@]}" "${fixture}" >/dev/null 2>&1; then
      echo "FAIL: ${fixture} was accepted"
      status=1
    else
      echo "rejected as expected: ${fixture}"
    fi
  done
  return "${status}"
}

yaml_lint() {
  yamllint --strict manifests/09-security tests/security security
}

kserve_render() {
  local dir="${KSERVE_V0210_CHECKOUT}"
  [ "$(git -C "${dir}" rev-parse HEAD)" = d1482554fc4f66dd41aee70e01f5174e24f265bd ] || {
    echo "KSERVE_V0210_CHECKOUT is not KServe v0.21.0 (d1482554)"
    return 1
  }
  local target="${dir}/pkg/controller/v1alpha2/llmisvc/zz_series_verifier_order_test.go"
  cp security/artifact-verifier/kserve-render/verifier_order_test.go "${target}"
  local status=0
  (cd "${dir}" && SERIES_PART9="${ROOT}/manifests/09-security/90-support-assistant-hardened.yaml" \
    go test ./pkg/controller/v1alpha2/llmisvc/ \
    -run '^TestSeries(VerifierRunsAfterDownloadInBothRoles|InitializerLeftOnRunsAfterVerifier)$' -count=1 -v) || status=1
  rm -f "${target}"
  return "${status}"
}

if have go; then
  run "tenant-salt (go vet, go test -race)" go_tests security/tenant-salt
  run "request-recorder (go vet, go test -race)" go_tests security/request-recorder
else
  skip "Go unit tests" "go not found"
fi
if have uv; then
  run "artifact-verifier (pytest)" uv_tests security/artifact-verifier
  run "tests/security (pytest; lab cases skip)" uv_tests tests/security
else
  skip "Python tests" "uv not found"
fi
if have kubeconform && have uv; then
  run "Part 9 manifests (kubeconform, pinned schemas)" kubeconform_check
else
  skip "kubeconform" "kubeconform or uv not found"
fi
if have yamllint; then run "yamllint (this package)" yaml_lint; else skip "yamllint" "yamllint not found"; fi
if [ -n "${KSERVE_V0210_CHECKOUT:-}" ]; then
  run "KServe v0.21.0 render order (go test in checkout)" kserve_render
else
  # Opt-in: never a failure, even with --strict.
  echo
  echo "=== KServe v0.21.0 render order"
  echo "SKIPPED: KSERVE_V0210_CHECKOUT not set (opt-in)"
  SKIPPED+=("KServe v0.21.0 render order (KSERVE_V0210_CHECKOUT not set, opt-in)")
fi

echo
echo "=== Summary: ${#PASSED[@]} passed, ${#FAILED[@]} failed, ${#SKIPPED[@]} skipped"
for n in ${PASSED[@]+"${PASSED[@]}"}; do echo "PASS  ${n}"; done
for n in ${SKIPPED[@]+"${SKIPPED[@]}"}; do echo "SKIP  ${n}"; done
for n in ${FAILED[@]+"${FAILED[@]}"}; do echo "FAIL  ${n}"; done
[ "${#FAILED[@]}" -eq 0 ]
