#!/usr/bin/env bash
# Prepare the disposable CPU lab (operations/cpu-lab) for the Part 9 security
# cases in tests/security/cases/test_lab_security.py; run.sh runs them.
#
# Needs: a lab built by operations/cpu-lab/bootstrap.sh; inputs from
# make_inputs.py and the signed lab model (see README.md) in $STATE/security;
# the images di-lab/{tenant-salt,request-recorder,artifact-verifier}:dev in the
# Docker daemon kind uses; docker, kind, kubectl, yq.
#
# Applies manifests/09-security except 80 (network policies, which run.sh
# applies after the baseline probes) and 90 (the GPU service). Lab
# substitutions, each also written to $STATE/security/substitutions.txt:
#   - the JWT provider's key set is inline (localJWKS) instead of fetched from
#     https://idp.example.com; issuer, audience, claims and rules are unchanged
#   - images are the ones built from this repository and loaded into kind
#   - the lab's simulator service routes through Part 9's HTTPRoute
#     (router.route.http.refs), as the hardened service does
#   - Envoy Gateway gets the rate limit configuration of
#     security/gateway-config/ and a lab Valkey store
# Refuses any cluster without the lab's disposable marker.
# Form: composed for DI-OPERATE-01.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "${HERE}/../../.." && pwd)"
STATE="${DI_OPERATE_LAB_STATE_DIR:-${ROOT}/operations/cpu-lab/.state}"
SEC="${STATE}/security"
M09="${ROOT}/manifests/09-security"
CLUSTER=di-operate-cpu
CTX=kind-di-operate-cpu
export KUBECONFIG="${STATE}/kubeconfig"

log() { printf '%s security-setup: %s\n' "$(date -u +%FT%TZ)" "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }
k() { kubectl --context "${CTX}" "$@"; }

for tool in docker kind kubectl yq; do command -v "${tool}" >/dev/null || die "${tool} not found"; done
[ -f "${SEC}/lab-inputs.env" ] || die "no lab inputs; run make_inputs.py first"
[ -f "${SEC}/mirror/policy.json" ] || die "no signed lab model; see README.md"
[ "$(k get configmap di-operate-sandbox -n kube-system -o jsonpath='{.data.disposable}' 2>/dev/null)" = "true" ] \
  || die "context ${CTX} has no disposable lab marker; refusing"
: > "${SEC}/substitutions.txt"
note() { printf '%s\n' "$*" >> "${SEC}/substitutions.txt"; log "$*"; }

log "loading the lab images into kind"
kind load docker-image --name "${CLUSTER}" di-lab/tenant-salt:dev di-lab/request-recorder:dev di-lab/artifact-verifier:dev >/dev/null

log "rate limit store and Envoy Gateway rate limit configuration"
k apply -f "${HERE}/rate-limit-store.yaml" >/dev/null
k rollout status deployment/redis -n envoy-gateway-system --timeout=180s >/dev/null
k get configmap envoy-gateway-config -n envoy-gateway-system -o jsonpath='{.data.envoy-gateway\.yaml}' > "${SEC}/envoy-gateway.orig.yaml"
yq eval-all 'select(fileIndex == 0) * select(fileIndex == 1)' "${SEC}/envoy-gateway.orig.yaml" \
  "${ROOT}/security/gateway-config/envoy-gateway-ratelimit.fragment.yaml" > "${SEC}/envoy-gateway.lab.yaml"
k create configmap envoy-gateway-config -n envoy-gateway-system --from-file=envoy-gateway.yaml="${SEC}/envoy-gateway.lab.yaml" \
  --dry-run=client -o yaml | k apply -f - >/dev/null
note "envoy-gateway-config: merged security/gateway-config/envoy-gateway-ratelimit.fragment.yaml (Valkey store, failClosed: true)"
k rollout restart deployment/envoy-gateway -n envoy-gateway-system >/dev/null
k rollout status deployment/envoy-gateway -n envoy-gateway-system --timeout=180s >/dev/null
for _ in $(seq 1 36); do k get deployment envoy-ratelimit -n envoy-gateway-system >/dev/null 2>&1 && break; sleep 5; done
k rollout status deployment/envoy-ratelimit -n envoy-gateway-system --timeout=300s >/dev/null || die "envoy-ratelimit did not become ready"

log "lab secrets (generated, never committed)"
k create secret tls support-assistant-tls -n kserve --cert="${SEC}/tls.crt" --key="${SEC}/tls.key" --dry-run=client -o yaml | k apply -f - >/dev/null
k create secret generic support-batch-api-keys -n kserve --from-file=support-ops="${SEC}/api-key" --dry-run=client -o yaml | k apply -f - >/dev/null
k create secret generic tenant-salts -n support --from-file=helpdesk="${SEC}/salts/helpdesk" \
  --from-file=contract-review="${SEC}/salts/contract-review" --from-file=support-ops="${SEC}/salts/support-ops" \
  --dry-run=client -o yaml | k apply -f - >/dev/null

log "Part 9 manifests (00 to 70)"
k apply -f "${M09}/00-service-accounts.yaml" -f "${M09}/10-gateway.yaml" -f "${M09}/20-client-traffic-policies.yaml" >/dev/null
JWKS="${SEC}/jwks.json" yq '(select(.metadata.name == "support-apps") | .spec.jwt.providers[0]) |= (del(.remoteJWKS) | .localJWKS = {"type": "Inline", "inline": load_str(strenv(JWKS))})' \
  "${M09}/30-security-policies.yaml" | k apply -f - >/dev/null
note "30-security-policies.yaml: support-apps jwt provider idp uses localJWKS (lab key set) instead of remoteJWKS https://idp.example.com/.well-known/jwks.json"
k apply -f "${M09}/40-inference-route.yaml" -f "${M09}/45-endpoint-picker-per-route.yaml" >/dev/null
yq '(select(.kind == "Deployment") | .spec.template.spec.containers[0]) |= (.image = "di-lab/tenant-salt:dev" | .imagePullPolicy = "Never")' \
  "${M09}/50-tenant-salt.yaml" | k apply -f - >/dev/null
note "50-tenant-salt.yaml: image di-lab/tenant-salt:dev built from security/tenant-salt/Dockerfile"
k apply -f "${M09}/60-rate-limits.yaml" -f "${M09}/70-resource-quota.yaml" >/dev/null

log "simulator service through Part 9's route"
k patch llminferenceservice support-assistant -n support --type merge \
  -p '{"spec":{"router":{"route":{"http":{"refs":[{"name":"support-assistant-inference"}]}},"gateway":null}}}' >/dev/null
note "LLMInferenceService support-assistant (lab simulator): router.route.http.refs = support-assistant-inference, managed gateway removed"

log "lab overlay: request recorder, recorder route, low quotas"
yq '(select(.kind == "Deployment") | .spec.template.spec.containers[0]) |= (.image = "di-lab/request-recorder:dev" | .imagePullPolicy = "Never")' \
  "${HERE}/request-recorder.yaml" | k apply -f - >/dev/null
note "tests/security/lab/request-recorder.yaml: image di-lab/request-recorder:dev"
k apply -f "${HERE}/lab-overlay.yaml" >/dev/null
k rollout restart deployment/tenant-salt -n support >/dev/null
k rollout status deployment/tenant-salt -n support --timeout=180s >/dev/null
k rollout status deployment/request-recorder -n support --timeout=180s >/dev/null

log "probe pods and artifact pods"
k apply -f "${HERE}/probe-pods.yaml" >/dev/null
for node in $(kind get nodes --name "${CLUSTER}"); do
  docker exec "${node}" rm -rf /lab-mirror
  docker exec "${node}" mkdir -p /lab-mirror
  docker cp "${SEC}/mirror/good" "${node}:/lab-mirror/good" >/dev/null
  docker cp "${SEC}/mirror/tampered" "${node}:/lab-mirror/tampered" >/dev/null
done
k create namespace support-artifacts --dry-run=client -o yaml | k apply -f - >/dev/null
k create configmap model-signing-trust -n support-artifacts --from-file=policy.json="${SEC}/mirror/policy.json" \
  --from-file=mirror.pub="${SEC}/model-signing.pub" --dry-run=client -o yaml | k apply -f - >/dev/null
k apply -f "${HERE}/artifact-pods.yaml" >/dev/null
for p in envoy-gateway-system/probe-envoy-proxy envoy-gateway-system/probe-eg-controller monitoring/probe-prometheus \
  monitoring/probe-grafana default/probe-stranger support/probe-other support-artifacts/verify-good; do
  k wait --for=condition=Ready "pod/${p#*/}" -n "${p%/*}" --timeout=180s >/dev/null || die "pod ${p} not ready"
done

log "waiting for the service and the gateway"
k wait --for=condition=Ready llminferenceservice/support-assistant -n support --timeout=600s >/dev/null
k wait --for=condition=Programmed gateway/kserve-ingress-gateway -n kserve --timeout=300s >/dev/null

pod_ip() { k get pod -n "$1" -l "$2" -o jsonpath='{.items[0].status.podIP}'; }
{
  printf 'DI_SEC_PROBE_PODS=envoy-proxy=envoy-gateway-system/probe-envoy-proxy,envoy-gateway-controller=envoy-gateway-system/probe-eg-controller,prometheus=monitoring/probe-prometheus,grafana=monitoring/probe-grafana,stranger=default/probe-stranger,other-support-pod=support/probe-other\n'
  printf 'DI_SEC_TARGETS=decode=%s,prefill=%s,picker=%s,tenant-salt=%s\n' \
    "$(pod_ip support 'llm-d.ai/role=decode')" "$(pod_ip support 'llm-d.ai/role=prefill')" \
    "$(pod_ip support 'app.kubernetes.io/component=llminferenceservice-router-scheduler')" "$(pod_ip support 'app.kubernetes.io/name=tenant-salt')"
} > "${SEC}/lab-dynamic.env"
log "ready; next: tests/security/lab/run.sh"
