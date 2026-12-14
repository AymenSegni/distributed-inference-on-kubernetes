#!/usr/bin/env bash
# Run every static check this repository has, then every package's offline test
# suite (scripts/test-*.sh). Needs no cloud account and no GPU, and applies
# nothing to any cluster.
#
# Usage: scripts/validate.sh [--strict]
#   --strict  treat a check whose tool is missing as a failure (CI uses this)
#
# Tools are taken from PATH. Override with environment variables:
#   PROMTOOL=/path/to/promtool
#   LYCHEE=/path/to/lychee
#   MARKDOWNLINT=/path/to/markdownlint-cli2
#   INFERENCE_PERF_PYTHON=/path/to/python-with-inference-perf-0.7.1
#   KSERVE_V0210_CHECKOUT=/path/to/kserve-v0.21.0  opt-in: the KServe render test
#     in scripts/test-security.sh (a checkout of tag v0.21.0, d1482554)
# In CI, Markdown lint and external links run as separate pinned action steps;
# MARKDOWNLINT_DELEGATED=1 and LYCHEE_DELEGATED=1 record that here.
#
# Side effects: writes .schemas/ and .schemas-src/ (scripts/fetch-schemas.sh)
# when they are missing; the package suites create .venv directories, the
# security schema cache in ${TMPDIR:-/tmp} and, for promtool, .tools/. Network: schema downloads and, if lychee runs,
# external link checks.
# shellcheck disable=SC2329 # the check_* functions are invoked indirectly through run()
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}" || exit 1

STRICT=0
[ "${1:-}" = "--strict" ] && STRICT=1

PYTHON="${PYTHON:-python3}"
PROMTOOL="${PROMTOOL:-promtool}"
LYCHEE="${LYCHEE:-lychee}"
MARKDOWNLINT="${MARKDOWNLINT:-markdownlint-cli2}"
INFERENCE_PERF_PYTHON="${INFERENCE_PERF_PYTHON:-${PYTHON}}"
SCHEMA_LOCATION='.schemas/{{.Group}}_{{.ResourceKind}}_{{.ResourceAPIVersion}}.json'
CORE_SCHEMA_LOCATION='.schemas/core/{{.ResourceKind}}{{.KindSuffix}}.json'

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
  SKIPPED+=("$1 ($2)")
}

have() { command -v "$1" >/dev/null 2>&1; }

DELEGATED=()
delegate() {
  echo
  echo "=== $1"
  echo "DELEGATED: runs as a separate CI step"
  DELEGATED+=("$1")
}

check_yaml() { yamllint --strict .; }

check_shell_scripts() {
  local status=0 file
  while IFS= read -r file; do
    bash -n "${file}" || status=1
  done < <(git ls-files --cached --others --exclude-standard '*.sh')
  git ls-files --cached --others --exclude-standard -z '*.sh' | xargs -0 shellcheck --shell=bash || status=1
  return "${status}"
}

check_markdown_shell() { "${PYTHON}" scripts/check_markdown_shell.py; }

check_markdownlint() { "${MARKDOWNLINT}" "**/*.md"; }

check_relative_links() { "${PYTHON}" scripts/check_links.py; }

check_external_links() { "${LYCHEE}" --config lychee.toml --no-progress './**/*.md'; }

kubernetes_manifests() {
  find manifests tests/security/lab -type f \( -name '*.yaml' -o -name '*.yml' \) -not -path '*/experimental/*' | sort
}

check_kubeconform() {
  [ -d .schemas/core ] || scripts/fetch-schemas.sh || return 1
  local status=0

  echo "--- experimental/ holds Endpoint Picker configurations, not Kubernetes resources:"
  "${PYTHON}" - <<'EOF' || status=1
import glob, sys, yaml
bad = []
for path in sorted(glob.glob("manifests/**/experimental/*.yaml", recursive=True)):
    for doc in yaml.safe_load_all(open(path)):
        if doc and doc.get("kind") != "EndpointPickerConfig":
            bad.append(f"{path}: kind {doc.get('kind')!r} is not excluded from kubeconform")
        else:
            print(f"excluded from kubeconform (EndpointPickerConfig, no schema exists): {path}")
for line in bad:
    print(line)
sys.exit(1 if bad else 0)
EOF

  echo "--- manifests, strict, missing schemas are errors:"
  # shellcheck disable=SC2046 # one argument per manifest path; paths contain no spaces
  kubeconform -strict -summary -schema-location "${SCHEMA_LOCATION}" -schema-location "${CORE_SCHEMA_LOCATION}" $(kubernetes_manifests) || status=1

  echo "--- negative fixtures must be rejected:"
  local fixture
  for fixture in tests/fixtures/invalid/*.yaml tests/security/fixtures/invalid/*.yaml; do
    if kubeconform -strict -schema-location "${SCHEMA_LOCATION}" -schema-location "${CORE_SCHEMA_LOCATION}" "${fixture}" >/dev/null 2>&1; then
      echo "FAIL: ${fixture} was accepted"
      status=1
    else
      echo "rejected as expected: ${fixture}"
    fi
  done

  echo "--- known gaps (documented as not validated) still pass:"
  for fixture in tests/fixtures/known-gaps/*.yaml; do
    if kubeconform -strict -schema-location "${SCHEMA_LOCATION}" -schema-location "${CORE_SCHEMA_LOCATION}" "${fixture}" >/dev/null 2>&1; then
      echo "accepted, as documented: ${fixture}"
    else
      echo "CHANGED: ${fixture} is now rejected; update docs/validation-status.md"
      status=1
    fi
  done
  return "${status}"
}

check_derived_experimental() {
  [ -f .schemas-src/llm-d-router-v1.0.0-pd-epp-config.yaml ] || scripts/fetch-schemas.sh || return 1
  local derived=manifests/07-disaggregation-autoscaling/experimental/selective-pd-epp-config.router-v1.0.0.yaml
  # The file must equal upstream from its first upstream line on, except nonCachedTokens 16 -> 2048.
  if diff <(sed -n '/^# Sample EPP configuration/,$p' "${derived}") \
          <(sed 's/^    nonCachedTokens: 16$/    nonCachedTokens: 2048/' .schemas-src/llm-d-router-v1.0.0-pd-epp-config.yaml); then
    echo "${derived} equals llm-d-router v1.0.0 pd-epp-config.yaml except the stated nonCachedTokens change"
  else
    echo "FAIL: ${derived} differs from upstream beyond the stated change"
    return 1
  fi
}

check_inference_perf() { "${INFERENCE_PERF_PYTHON}" scripts/check_inference_perf_configs.py; }

check_promql() { "${PYTHON}" scripts/check_promql.py --promtool "${PROMTOOL}"; }

check_static_content() { "${PYTHON}" scripts/check_static_content.py; }

check_unit_tests() { "${PYTHON}" -m unittest discover -s tests -v; }

check_actionlint() { actionlint; }

# Package suites. Each script runs its own offline tests and prints its own
# summary; a missing tool skips the suite here (fails it with --strict).
STRICT_FLAG=()
[ "${STRICT}" -eq 1 ] && STRICT_FLAG=(--strict)
suite_failure_runner() { scripts/test-failure-runner.sh; }
suite_security() { scripts/test-security.sh "${STRICT_FLAG[@]+"${STRICT_FLAG[@]}"}"; }
suite_release() { scripts/test-release.sh "${STRICT_FLAG[@]+"${STRICT_FLAG[@]}"}"; }
suite_finops() {
  if have "${PROMTOOL}"; then PROMTOOL="$(command -v "${PROMTOOL}")" scripts/test-finops.sh; else scripts/test-finops.sh; fi
}
suite_governance() { scripts/test-governance.sh; }
suite_quality() { scripts/test-quality.sh; }

missing_tools() {
  local tool out=()
  for tool in "$@"; do have "${tool}" || out+=("${tool}"); done
  echo "${out[*]+"${out[*]}"}"
}

run_suite() {
  local name="$1" fn="$2" missing
  shift 2
  missing="$(missing_tools "$@")"
  if [ -n "${missing}" ]; then
    skip "${name}" "not found: ${missing}"
  else
    run "${name}" "${fn}"
  fi
}

check_secrets() {
  local status=0
  if git rev-parse --verify HEAD >/dev/null 2>&1; then
    gitleaks git --redact --no-banner . || status=1
  fi
  gitleaks dir --redact --no-banner . || status=1
  return "${status}"
}

run "YAML lint and parse (yamllint)" check_yaml
if have shellcheck; then run "Shell scripts (bash -n, shellcheck)" check_shell_scripts; else skip "Shell scripts" "shellcheck not found"; fi
if have shellcheck; then run "Shell blocks in Markdown (bash -n, shellcheck)" check_markdown_shell; else skip "Shell blocks in Markdown" "shellcheck not found"; fi
if [ "${MARKDOWNLINT_DELEGATED:-0}" = 1 ]; then delegate "Markdown lint (markdownlint-cli2)"
elif have "${MARKDOWNLINT}"; then run "Markdown lint (markdownlint-cli2)" check_markdownlint
else skip "Markdown lint" "markdownlint-cli2 not found"; fi
run "Relative links and anchors" check_relative_links
if [ "${LYCHEE_DELEGATED:-0}" = 1 ]; then delegate "External links (lychee)"
elif have "${LYCHEE}"; then run "External links (lychee)" check_external_links
else skip "External links" "lychee not found"; fi
if have kubeconform; then run "Kubernetes manifests (kubeconform, pinned CRD schemas)" check_kubeconform; else skip "Kubernetes manifests" "kubeconform not found"; fi
run "Derived experimental file matches upstream" check_derived_experimental
if "${INFERENCE_PERF_PYTHON}" -c "import inference_perf" >/dev/null 2>&1; then
  run "Benchmark configs (inference-perf 0.7.1 loader)" check_inference_perf
else
  skip "Benchmark configs" "inference-perf not importable with ${INFERENCE_PERF_PYTHON}"
fi
if have "${PROMTOOL}"; then run "PromQL queries (promtool)" check_promql; else skip "PromQL queries" "promtool not found"; fi
run "Result templates empty, embedded JSON, JSON files" check_static_content
run "Unit tests" check_unit_tests
run_suite "Failure runner (scripts/test-failure-runner.sh)" suite_failure_runner uv jq
run_suite "Security, Part 9 (scripts/test-security.sh)" suite_security go uv kubeconform
run_suite "Release, Part 12 (scripts/test-release.sh)" suite_release uv kubeconform
if have "${PROMTOOL}"; then
  run_suite "FinOps, Part 13 (scripts/test-finops.sh)" suite_finops uv
else
  run_suite "FinOps, Part 13 (scripts/test-finops.sh, downloads promtool 3.16.0)" suite_finops uv curl tar
fi
run_suite "Governance, Part 14 (scripts/test-governance.sh)" suite_governance uv
run_suite "Quality, Part 15 (scripts/test-quality.sh)" suite_quality uv
if have actionlint; then run "GitHub workflows (actionlint)" check_actionlint; else skip "GitHub workflows" "actionlint not found"; fi
if have gitleaks; then run "Secret scan (gitleaks)" check_secrets; else skip "Secret scan" "gitleaks not found"; fi

echo
echo "=== Summary"
echo "passed:  ${#PASSED[@]}"
for item in "${PASSED[@]}"; do echo "  ok    ${item}"; done
echo "failed:  ${#FAILED[@]}"
for item in "${FAILED[@]+"${FAILED[@]}"}"; do echo "  FAIL  ${item}"; done
echo "delegated: ${#DELEGATED[@]}"
for item in "${DELEGATED[@]+"${DELEGATED[@]}"}"; do echo "  ci    ${item}"; done
echo "skipped: ${#SKIPPED[@]}"
for item in "${SKIPPED[@]+"${SKIPPED[@]}"}"; do echo "  skip  ${item}"; done

if [ "${#FAILED[@]}" -gt 0 ]; then exit 1; fi
if [ "${STRICT}" -eq 1 ] && [ "${#SKIPPED[@]}" -gt 0 ]; then exit 1; fi
exit 0
