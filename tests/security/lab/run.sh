#!/usr/bin/env bash
# Run the Part 9 security cases on the lab prepared by setup.sh and keep the
# records under results/security/<run-id>/ with a MANIFEST.sha256.
#
#  1. Baseline: every lab probe of connectivity-matrix.yaml before any Part 9
#     NetworkPolicy, so a later refusal can be told apart from a port nobody
#     listens on.
#  2. Applies manifests/09-security/80-network-policies.yaml with the lab's API
#     server endpoint for CONTROL_PLANE_IP and TEST-NET-1 (192.0.2.0/24, unused)
#     for MODEL_SOURCE_CIDR, then sends one valid request per tenant.
#  3. Runs tests/security/cases/test_lab_security.py with DI_SEC_LAB=1.
#  4. Observations kept apart from the cases: 64 KiB and 1 MiB request bodies,
#     the probes again, and both artifact pods.
# Form: composed for DI-OPERATE-01.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "${HERE}/../../.." && pwd)"
STATE="${DI_OPERATE_LAB_STATE_DIR:-${ROOT}/operations/cpu-lab/.state}"
SEC="${STATE}/security"
CTX=kind-di-operate-cpu
# With Rancher Desktop, run with DOCKER_HOST=unix://$HOME/.rd/docker.sock.
export KUBECONFIG="${STATE}/kubeconfig"

log() { printf '%s security-run: %s\n' "$(date -u +%FT%TZ)" "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }
k() { kubectl --context "${CTX}" "$@"; }

[ -f "${SEC}/lab-dynamic.env" ] || die "run setup.sh first"
[ "$(k get configmap di-operate-sandbox -n kube-system -o jsonpath='{.data.disposable}' 2>/dev/null)" = "true" ] \
  || die "context ${CTX} has no disposable lab marker; refusing"
set -a
# shellcheck disable=SC1091
. "${SEC}/lab-inputs.env"
# shellcheck disable=SC1091
. "${SEC}/lab-dynamic.env"
set +a

RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)-$(uuidgen | tr '[:upper:]' '[:lower:]' | cut -c1-6)"
OUT="${ROOT}/results/security/${RUN_ID}"
mkdir -p "${OUT}/records"
export DI_SEC_EVIDENCE_DIR="${OUT}/records"

# The client reaches the proxies through a lab NodePort and a socat container
# on kind's Docker network (gateway-access.yaml says why not port-forward).
FORWARDER=di-operate-lab-gateway
SOCAT_IMAGE=docker.io/alpine/socat:1.8.0.3@sha256:beb4a68d9e4fe6b0f21ea774a0fde6c31f580dde6368939ed70100c5385b015e
k apply -f "${HERE}/gateway-access.yaml" >/dev/null
NODE_IP="$(docker inspect -f '{{.NetworkSettings.Networks.kind.IPAddress}}' di-operate-cpu-worker)"
docker rm -f "${FORWARDER}" >/dev/null 2>&1 || true
docker run -d --rm --name "${FORWARDER}" --network kind \
  -p "127.0.0.1:${DI_SEC_APPS_PORT}:18443" -p "127.0.0.1:${DI_SEC_BATCH_PORT}:18444" --entrypoint sh "${SOCAT_IMAGE}" \
  -c "socat TCP-LISTEN:18443,fork,reuseaddr TCP:${NODE_IP}:30443 & exec socat TCP-LISTEN:18444,fork,reuseaddr TCP:${NODE_IP}:30444" >/dev/null
# kubectl itself in the background, not the k function: $! must be its PID for the trap.
kubectl --context "${CTX}" port-forward -n support svc/request-recorder 18081:8081 > "${OUT}/port-forward-recorder.log" 2>&1 &
PF_REC=$!
trap 'kill "${PF_REC}" 2>/dev/null || true; docker rm -f "${FORWARDER}" >/dev/null 2>&1 || true' EXIT
for _ in $(seq 1 30); do nc -z 127.0.0.1 "${DI_SEC_APPS_PORT}" 2>/dev/null && nc -z 127.0.0.1 18081 2>/dev/null && break; sleep 1; done
printf 'test client: 127.0.0.1:%s and :%s through a socat container to NodePorts 30443 and 30444 of Service lab-gateway-access (the proxies), not kubectl port-forward\n' "${DI_SEC_APPS_PORT}" "${DI_SEC_BATCH_PORT}" >> "${SEC}/substitutions.txt"

obs() { (cd "${ROOT}/tests/security" && PYTHONPATH=. uv run --quiet --frozen python lab/observe.py "$@"); }

policies() {
  sed -e "s#CONTROL_PLANE_IP/32#${CP_IP}/32#" -e "s#MODEL_SOURCE_CIDR#192.0.2.0/24#" "${ROOT}/manifests/09-security/80-network-policies.yaml"
}
CP_IP="$(k get endpointslice -n default -l kubernetes.io/service-name=kubernetes -o jsonpath='{.items[0].endpoints[0].addresses[0]}')"
[ -n "${CP_IP}" ] || die "no API server endpoint"
policies | k delete --ignore-not-found -f - >/dev/null
sleep 5
log "run ${RUN_ID}: baseline probes, no Part 9 NetworkPolicy"
k get networkpolicy -n support -o name > "${OUT}/networkpolicies-before.txt"
obs probes "${OUT}/probes-before-policies.json"

policies | k apply -f - > "${OUT}/networkpolicies-applied.txt"
printf '80-network-policies.yaml: CONTROL_PLANE_IP=%s (the kubernetes Service endpoint), MODEL_SOURCE_CIDR=192.0.2.0/24 (TEST-NET-1, unused in the lab)\n' "${CP_IP}" >> "${SEC}/substitutions.txt"
sleep 15
obs smoke "${OUT}/smoke-after-policies.json"

log "security cases"
set +e
(cd "${ROOT}/tests/security" && uv run --quiet --frozen pytest -p no:cacheprovider -rA -q cases/test_lab_security.py --junitxml="${OUT}/junit.xml") > "${OUT}/pytest.txt" 2>&1
PYTEST_EXIT=$?
set -e
log "pytest exit ${PYTEST_EXIT}"

log "observations"
observe() {
  obs "$1" "${OUT}/$2" 2> "${OUT}/$1.err" || log "observation $1 failed; see $1.err"
  [ -s "${OUT}/$1.err" ] || rm -f "${OUT}/$1.err"
}
observe bodies bodies.json
observe probes probes-after-policies.json
observe artifacts artifacts.json
observe forged forged-tokens.json
observe unrouted unrouted.json

cp "${SEC}/substitutions.txt" "${OUT}/substitutions.txt"
{
  printf 'run_id: %s\nsource_commit: %s\nsource_dirty: %s\n' "${RUN_ID}" "$(git -C "${ROOT}" rev-parse HEAD)" \
    "$([ -z "$(git -C "${ROOT}" status --porcelain)" ] && echo false || echo true)"
  printf 'kubernetes: %s\n' "$(k version -o json | yq -p json '.serverVersion.gitVersion')"
  printf 'images:\n'
  k get pods -A -o jsonpath='{range .items[*]}{range .spec.containers[*]}{.image}{"\n"}{end}{range .spec.initContainers[*]}{.image}{"\n"}{end}{end}' | sort -u | sed 's/^/  - /'
  printf 'image_ids_lab_built:\n'
  k get pods -A -o jsonpath='{range .items[*]}{range .status.containerStatuses[*]}{.image}{" "}{.imageID}{"\n"}{end}{range .status.initContainerStatuses[*]}{.image}{" "}{.imageID}{"\n"}{end}{end}' \
    | { grep 'di-lab/' || true; } | sort -u | sed 's/^/  - /'
} > "${OUT}/environment.yaml"
(cd "${OUT}" && find . -type f | sort | xargs shasum -a 256 > "${OUT}.manifest" && mv "${OUT}.manifest" MANIFEST.sha256)
log "records in ${OUT}"
exit "${PYTEST_EXIT}"
