#!/usr/bin/env bash
# Fetch and verify the JSON schemas kubeconform needs for manifests/09-security,
# manifests/12-gitops and the security lab overlays: Envoy Gateway v1.8.1 CRDs,
# Argo CD v3.6.6 CRDs, Gateway API v1.5.1 and KServe v0.21.0 CRDs (same sources
# and checksums as scripts/fetch-schemas.sh), and Kubernetes v1.36.2 core
# schemas from yannh/kubernetes-json-schema at a pinned commit.
#
# Form: composed for DI-OPERATE-01. Every download is checked against the
# SHA-256 recorded below (looked up on 14 December 2026).
# Side effects: writes OUT (default: ${TMPDIR:-/tmp}/di-security-schemas), and
# reuses it when every file still verifies. Nothing is applied to a cluster.
# Network: HTTPS to github.com and raw.githubusercontent.com, only when OUT is
# empty or fails verification. Needs python3 with PyYAML (uv provides it).
#
# Usage: security/kubeconform/fetch-schemas.sh [OUT]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT="${1:-${TMPDIR:-/tmp}/di-security-schemas}"
SRC="${OUT}/src"
K8S="https://raw.githubusercontent.com/yannh/kubernetes-json-schema/8f3a9bddccbbf525cf0ec3580f752659011e1fa8/v1.36.2-standalone-strict"

# name | url | sha256
SOURCES="
openapi2jsonschema.py|https://raw.githubusercontent.com/yannh/kubeconform/v0.8.0/scripts/openapi2jsonschema.py|d145babfbb765004030764e1b4e518bfb7a4bd7f111691a08fa57983b81881f3
envoy-gateway-v1.8.1-crds.yaml|https://github.com/envoyproxy/gateway/releases/download/v1.8.1/envoy-gateway-crds.yaml|702c25778b0cdc89b5ccc1496c7f82000ebafd58045e2c1be5e28fdade1bc4c3
gateway-api-v1.5.1-standard-install.yaml|https://github.com/kubernetes-sigs/gateway-api/releases/download/v1.5.1/standard-install.yaml|751002b3b91a87f7ae3bd2517c79a47a8d7ed6702901808a1cf9bd97d284f9b8
kserve-llmisvc-crd-v0.21.0.tgz|https://github.com/kserve/kserve/releases/download/v0.21.0/helm-chart-kserve-llmisvc-crd-v0.21.0.tgz|be27803c432cb8db70f1c9c1f72ee8f6d14eaa74393df572212b41f603db081e
argo-cd-v3.6.6-application-crd.yaml|https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.6/manifests/crds/application-crd.yaml|9fd0da3e7097ad6d1af614fabd5c960bc7ddb00d768c3ef485a2fda6e9460df8
argo-cd-v3.6.6-appproject-crd.yaml|https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.6/manifests/crds/appproject-crd.yaml|084150a2feccd188a1dee09cd8a3a259dfacecdfb7e10037df78900f60816482
serviceaccount-v1.json|${K8S}/serviceaccount-v1.json|8193d6c3561475c6d3d5c44e1faedb1df53905373d904bc17015694326d659cf
configmap-v1.json|${K8S}/configmap-v1.json|e0eaddebd677c08aa092b2da2264d86ac4fc34eed112b9fac2945b3f00c1e9b1
deployment-apps-v1.json|${K8S}/deployment-apps-v1.json|3725782fb01e3f27d8be2da565e2d653d7b78bf6debe5440804cea993c87b8f9
pod-v1.json|${K8S}/pod-v1.json|6f99b68397fd3fe1756eb434f756698415544c15facf923e6e1bd97fd89395fa
service-v1.json|${K8S}/service-v1.json|8bf019854daed511e7c174896a898173fa65d88ec5937c687a37303d4cc9351b
poddisruptionbudget-policy-v1.json|${K8S}/poddisruptionbudget-policy-v1.json|92b2b2cf7c193b9d10943e7785ebe6eefce439d9e1e34e5fd9e820155a657137
resourcequota-v1.json|${K8S}/resourcequota-v1.json|9546ed313e622ea84a0ab1ec7ef7e683f05acfbfe97beb746f0b5be6407691df
networkpolicy-networking-v1.json|${K8S}/networkpolicy-networking-v1.json|f6324cc464f62228b0418f438d167208e4f86c7e3677ba30f608e79a8b26ba79
namespace-v1.json|${K8S}/namespace-v1.json|324fae677b98d1a6d54340db0c334d053e8ffbafceb3f73326e41de2610d5843
"

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  else
    shasum -a 256 "$1" | cut -d' ' -f1
  fi
}

all_verified() {
  local name url expected
  [ -f "${OUT}/.complete" ] || return 1
  while IFS='|' read -r name url expected; do
    [ -z "${name}" ] && continue
    [ -f "${SRC}/${name}" ] || return 1
    [ "$(sha256_of "${SRC}/${name}")" = "${expected}" ] || return 1
  done <<< "${SOURCES}"
}

if all_verified; then
  echo "schemas verified in ${OUT}"
  exit 0
fi

rm -rf "${OUT}"
mkdir -p "${SRC}" "${OUT}/crd" "${OUT}/core"
while IFS='|' read -r name url expected; do
  [ -z "${name}" ] && continue
  curl --fail --silent --show-error --location --retry 3 --output "${SRC}/${name}" "${url}"
  actual="$(sha256_of "${SRC}/${name}")"
  if [ "${actual}" != "${expected}" ]; then
    echo "checksum mismatch for ${name}: expected ${expected}, got ${actual}" >&2
    exit 1
  fi
done <<< "${SOURCES}"

tar -xzf "${SRC}/kserve-llmisvc-crd-v0.21.0.tgz" -C "${SRC}"
cp "${SRC}"/*-v1.json "${OUT}/core/"

PYTHON=(python3)
if command -v uv >/dev/null 2>&1; then
  PYTHON=(uv run --quiet --project "${ROOT}/tests/security" python)
fi
(
  cd "${OUT}/crd"
  export FILENAME_FORMAT='{fullgroup}_{kind}_{version}'
  export DENY_ROOT_ADDITIONAL_PROPERTIES=1
  "${PYTHON[@]}" "${SRC}/openapi2jsonschema.py" \
    "${SRC}/envoy-gateway-v1.8.1-crds.yaml" \
    "${SRC}/gateway-api-v1.5.1-standard-install.yaml" \
    "${SRC}/kserve-llmisvc-crd/templates/serving.kserve.io_llminferenceservices.yaml" \
    "${SRC}/argo-cd-v3.6.6-application-crd.yaml" \
    "${SRC}/argo-cd-v3.6.6-appproject-crd.yaml" >/dev/null
)
touch "${OUT}/.complete"
echo "wrote $(find "${OUT}/crd" "${OUT}/core" -name '*.json' | wc -l | tr -d ' ') schemas to ${OUT}"
