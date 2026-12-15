#!/usr/bin/env bash
# Offline tests for Part 13's cost model and metric integrity (DI-OPERATE-01, M7).
#
# Runs, with no network once the tools are cached, no cluster, GPU or cloud account:
#   1. benchmarks/finops unit tests (uv project, Python 3.12, exact pins in uv.lock);
#   2. promtool check rules and promtool test rules for benchmarks/queries.
#
# promtool: taken from $PROMTOOL if set; otherwise the pinned Prometheus 3.16.0
# release archive is downloaded once into .tools/prometheus-3.16.0/ (gitignored),
# verified against the SHA-256 published in the release's sha256sums.txt, and
# only promtool is extracted. Nothing is installed system-wide.
#
# Usage: scripts/test-finops.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROMETHEUS_VERSION="3.16.0"
TOOLS="${ROOT}/.tools/prometheus-${PROMETHEUS_VERSION}"
export UV_LINK_MODE="${UV_LINK_MODE:-copy}"

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

install_promtool() {
  local os arch platform expected archive
  os="$(uname -s | tr '[:upper:]' '[:lower:]')"
  arch="$(uname -m)"
  case "${os}-${arch}" in
    linux-x86_64) platform="linux-amd64"; expected="68727009472a2c02e1ff7f062fd5b3e637285bffc8fc2d340c76fb449d6e0f34" ;;
    darwin-arm64) platform="darwin-arm64"; expected="f7c71b553316f822bdd860a3ea527ebefb2f8e944e5b7dfd419ae2653cf3ba01" ;;
    *) echo "no pinned promtool checksum for ${os}-${arch}; set PROMTOOL=/path/to/promtool ${PROMETHEUS_VERSION}" >&2; return 1 ;;
  esac
  archive="$(mktemp -d)/prometheus.tar.gz"
  curl --fail --silent --show-error --location --retry 3 --output "${archive}" \
    "https://github.com/prometheus/prometheus/releases/download/v${PROMETHEUS_VERSION}/prometheus-${PROMETHEUS_VERSION}.${platform}.tar.gz"
  if [ "$(sha256_of "${archive}")" != "${expected}" ]; then
    echo "checksum mismatch for prometheus-${PROMETHEUS_VERSION}.${platform}.tar.gz" >&2
    return 1
  fi
  mkdir -p "${TOOLS}"
  tar -xzf "${archive}" -C "${TOOLS}" --strip-components=1 "prometheus-${PROMETHEUS_VERSION}.${platform}/promtool"
  rm -rf "$(dirname "${archive}")"
}

if [ -z "${PROMTOOL:-}" ]; then
  [ -x "${TOOLS}/promtool" ] || install_promtool
  PROMTOOL="${TOOLS}/promtool"
fi
"${PROMTOOL}" --version | head -1

echo "=== benchmarks/finops unit tests"
(cd "${ROOT}/benchmarks/finops" && uv run --frozen --python 3.12 pytest)

echo "=== promtool check rules"
"${PROMTOOL}" check rules "${ROOT}/benchmarks/queries/finops-rules.yaml" \
  "${ROOT}/benchmarks/queries/tests/fixtures/part13-finops-rules.as-published.yaml"

echo "=== promtool test rules (corrected rules, and the published rules' documented defects)"
(cd "${ROOT}/benchmarks/queries/tests" && "${PROMTOOL}" test rules finops-rules.test.yaml part13-as-published.test.yaml)

echo "test-finops: all checks passed"
