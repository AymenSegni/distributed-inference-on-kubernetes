#!/usr/bin/env bash
# Download the CustomResourceDefinitions this repository's manifests use, at the
# versions the series pins, verify each download against a recorded SHA-256, and
# convert them to JSON schemas for kubeconform. Also downloads the upstream file
# the experimental router v1.0.0 configuration is derived from, for comparison.
#
# Side effects: writes .schemas/ and .schemas-src/ in the repository root.
# Network: HTTPS downloads from github.com and raw.githubusercontent.com only.
# Nothing is applied to any cluster.
#
# Usage: scripts/fetch-schemas.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="${ROOT}/.schemas-src"
OUT="${ROOT}/.schemas"
PYTHON="${PYTHON:-python3}"

# name | url | sha256
SOURCES="
openapi2jsonschema.py|https://raw.githubusercontent.com/yannh/kubeconform/v0.8.0/scripts/openapi2jsonschema.py|d145babfbb765004030764e1b4e518bfb7a4bd7f111691a08fa57983b81881f3
kserve-llmisvc-crd-v0.21.0.tgz|https://github.com/kserve/kserve/releases/download/v0.21.0/helm-chart-kserve-llmisvc-crd-v0.21.0.tgz|be27803c432cb8db70f1c9c1f72ee8f6d14eaa74393df572212b41f603db081e
gateway-api-v1.5.1-standard-install.yaml|https://github.com/kubernetes-sigs/gateway-api/releases/download/v1.5.1/standard-install.yaml|751002b3b91a87f7ae3bd2517c79a47a8d7ed6702901808a1cf9bd97d284f9b8
llm-d-router-v0.10.0-manifests.yaml|https://github.com/llm-d/llm-d-router/releases/download/v0.10.0/manifests.yaml|488c0f48f4d41067d2319e20761bae1e531cfcfc8c73ba979067365302ec1df0
kube-prometheus-stack-94.2.2-crd-servicemonitors.yaml|https://raw.githubusercontent.com/prometheus-community/helm-charts/kube-prometheus-stack-94.2.2/charts/kube-prometheus-stack/charts/crds/crds/crd-servicemonitors.yaml|355fa811104a0b0b0366814b7d2df952a10a47549dd16989f245f4de20a3f649
llm-d-router-v1.0.0-pd-epp-config.yaml|https://raw.githubusercontent.com/llm-d/llm-d-router/v1.0.0/deploy/config/pd-epp-config.yaml|70650a34e7607273e480d8aa68e2606f5ed767c14fc5b1bd23aeecc9ea289a21
"

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  else
    shasum -a 256 "$1" | cut -d' ' -f1
  fi
}

rm -rf "${SRC}" "${OUT}"
mkdir -p "${SRC}" "${OUT}"

while IFS='|' read -r name url expected; do
  [ -z "${name}" ] && continue
  curl --fail --silent --show-error --location --retry 3 --output "${SRC}/${name}" "${url}"
  actual="$(sha256_of "${SRC}/${name}")"
  if [ "${actual}" != "${expected}" ]; then
    echo "checksum mismatch for ${name}: expected ${expected}, got ${actual}" >&2
    exit 1
  fi
  echo "verified ${name}"
done <<< "${SOURCES}"

tar -xzf "${SRC}/kserve-llmisvc-crd-v0.21.0.tgz" -C "${SRC}"

CRD_FILES=(
  "${SRC}/kserve-llmisvc-crd/templates/serving.kserve.io_llminferenceservices.yaml"
  "${SRC}/gateway-api-v1.5.1-standard-install.yaml"
  "${SRC}/llm-d-router-v0.10.0-manifests.yaml"
  "${SRC}/kube-prometheus-stack-94.2.2-crd-servicemonitors.yaml"
)

cd "${OUT}"
export FILENAME_FORMAT='{fullgroup}_{kind}_{version}'
export DENY_ROOT_ADDITIONAL_PROPERTIES=1
"${PYTHON}" "${SRC}/openapi2jsonschema.py" "${CRD_FILES[@]}" >/dev/null
echo "wrote $(find . -name '*.json' | wc -l | tr -d ' ') schemas to ${OUT}"
