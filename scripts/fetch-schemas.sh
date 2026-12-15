#!/usr/bin/env bash
# Download the CustomResourceDefinitions this repository's manifests use, at the
# versions the series pins, verify each download against a recorded SHA-256, and
# convert them to JSON schemas for kubeconform. Also downloads the upstream file
# the experimental router v1.0.0 configuration is derived from, for comparison,
# and the strict Kubernetes core schemas (v1.36.2, yannh/kubernetes-json-schema
# at a pinned commit) for the core kinds the Operate manifests use.
#
# CRD sources: KServe v0.21.0, Gateway API v1.5.1, Gateway API Inference
# Extension v1.5.0, llm-d router v0.10.0, kube-prometheus-stack 94.2.2
# (Prometheus Operator ServiceMonitor), Envoy Gateway v1.8.1, Argo CD v3.6.6,
# KEDA 2.20.2. Checksums looked up on 14 December 2026.
#
# Side effects: writes .schemas/ (CRD schemas) and .schemas/core/ (Kubernetes
# core schemas), and .schemas-src/, in the repository root.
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
gie-v1.5.0-manifests.yaml|https://github.com/kubernetes-sigs/gateway-api-inference-extension/releases/download/v1.5.0/manifests.yaml|48e72a66bcc59f62d83dcd5faaa59a35763a5f7d7ad60071cfa924e41ea41247
envoy-gateway-v1.8.1-crds.yaml|https://github.com/envoyproxy/gateway/releases/download/v1.8.1/envoy-gateway-crds.yaml|702c25778b0cdc89b5ccc1496c7f82000ebafd58045e2c1be5e28fdade1bc4c3
argo-cd-v3.6.6-application-crd.yaml|https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.6/manifests/crds/application-crd.yaml|9fd0da3e7097ad6d1af614fabd5c960bc7ddb00d768c3ef485a2fda6e9460df8
argo-cd-v3.6.6-appproject-crd.yaml|https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.6/manifests/crds/appproject-crd.yaml|084150a2feccd188a1dee09cd8a3a259dfacecdfb7e10037df78900f60816482
keda-2.20.2-crds.yaml|https://github.com/kedacore/keda/releases/download/v2.20.2/keda-2.20.2-crds.yaml|2356c9ca2aafe42d3171af49064865298c340385fd866b35ef66fc1c00172fba
"""

# Kubernetes core schemas: name | sha256 (from K8S_SCHEMAS below)
K8S_SCHEMAS="https://raw.githubusercontent.com/yannh/kubernetes-json-schema/8f3a9bddccbbf525cf0ec3580f752659011e1fa8/v1.36.2-standalone-strict"
CORE="
serviceaccount-v1.json|8193d6c3561475c6d3d5c44e1faedb1df53905373d904bc17015694326d659cf
configmap-v1.json|e0eaddebd677c08aa092b2da2264d86ac4fc34eed112b9fac2945b3f00c1e9b1
namespace-v1.json|324fae677b98d1a6d54340db0c334d053e8ffbafceb3f73326e41de2610d5843
service-v1.json|8bf019854daed511e7c174896a898173fa65d88ec5937c687a37303d4cc9351b
resourcequota-v1.json|9546ed313e622ea84a0ab1ec7ef7e683f05acfbfe97beb746f0b5be6407691df
deployment-apps-v1.json|3725782fb01e3f27d8be2da565e2d653d7b78bf6debe5440804cea993c87b8f9
pod-v1.json|6f99b68397fd3fe1756eb434f756698415544c15facf923e6e1bd97fd89395fa
job-batch-v1.json|f49fee30367890a492146d63c3c433a7853e9088ebfe9e25cc792ec4b1400f18
poddisruptionbudget-policy-v1.json|92b2b2cf7c193b9d10943e7785ebe6eefce439d9e1e34e5fd9e820155a657137
networkpolicy-networking-v1.json|f6324cc464f62228b0418f438d167208e4f86c7e3677ba30f608e79a8b26ba79
role-rbac-v1.json|dfe8fb03b1642f985b57b12edd1727b6867c13ed4b6761ef81bdd51b1d236711
rolebinding-rbac-v1.json|b12ea4163fc37df2e02192b4291b1b7c28836e3e7665d989dd538bfcffa10076
validatingadmissionpolicy-admissionregistration-v1.json|6f694e5637b097f781139af4fc466afa63b992d3dc55d28808028c99746be35e
validatingadmissionpolicybinding-admissionregistration-v1.json|829b6a2fabcad663ba303c13e493a9b8c18a5737b0ca91c45dc0cf49a24c3927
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

mkdir -p "${OUT}/core"
while IFS='|' read -r name expected; do
  [ -z "${name}" ] && continue
  curl --fail --silent --show-error --location --retry 3 --output "${OUT}/core/${name}" "${K8S_SCHEMAS}/${name}"
  actual="$(sha256_of "${OUT}/core/${name}")"
  if [ "${actual}" != "${expected}" ]; then
    echo "checksum mismatch for core/${name}: expected ${expected}, got ${actual}" >&2
    exit 1
  fi
  echo "verified core/${name}"
done <<< "${CORE}"

tar -xzf "${SRC}/kserve-llmisvc-crd-v0.21.0.tgz" -C "${SRC}"

CRD_FILES=(
  "${SRC}/kserve-llmisvc-crd/templates/serving.kserve.io_llminferenceservices.yaml"
  "${SRC}/gateway-api-v1.5.1-standard-install.yaml"
  "${SRC}/llm-d-router-v0.10.0-manifests.yaml"
  "${SRC}/kube-prometheus-stack-94.2.2-crd-servicemonitors.yaml"
  "${SRC}/gie-v1.5.0-manifests.yaml"
  "${SRC}/envoy-gateway-v1.8.1-crds.yaml"
  "${SRC}/argo-cd-v3.6.6-application-crd.yaml"
  "${SRC}/argo-cd-v3.6.6-appproject-crd.yaml"
  "${SRC}/keda-2.20.2-crds.yaml"
)

cd "${OUT}"
export FILENAME_FORMAT='{fullgroup}_{kind}_{version}'
export DENY_ROOT_ADDITIONAL_PROPERTIES=1
"${PYTHON}" "${SRC}/openapi2jsonschema.py" "${CRD_FILES[@]}" >/dev/null
echo "wrote $(find . -name '*.json' | wc -l | tr -d ' ') schemas to ${OUT}"
