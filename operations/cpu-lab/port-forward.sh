#!/usr/bin/env bash
# Start or stop the lab's port-forward to the Envoy service behind the KServe
# Gateway (127.0.0.1:18080 -> port 80). Form: composed (DI-OPERATE-01, M5).
#
# Usage: operations/cpu-lab/port-forward.sh start|stop|status
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE="${DI_OPERATE_LAB_STATE_DIR:-${HERE}/.state}"
PIDFILE="${STATE}/port-forward.pid"
export KUBECONFIG="${STATE}/kubeconfig"
[ -f "${KUBECONFIG}" ] || { echo "no lab kubeconfig; run bootstrap.sh" >&2; exit 2; }

gateway_service() {
  kubectl get service -n envoy-gateway-system \
    -l gateway.envoyproxy.io/owning-gateway-name=kserve-ingress-gateway \
    -o jsonpath='{.items[0].metadata.name}'
}

case "${1:-}" in
  start)
    if [ -f "${PIDFILE}" ] && kill -0 "$(cat "${PIDFILE}")" 2>/dev/null; then echo "already running"; exit 0; fi
    svc="$(gateway_service)"
    [ -n "${svc}" ] || { echo "gateway service not found" >&2; exit 1; }
    nohup kubectl port-forward -n envoy-gateway-system "service/${svc}" 18080:80 \
      > "${STATE}/port-forward.log" 2>&1 &
    echo $! > "${PIDFILE}"
    for _ in $(seq 1 30); do
      if curl -s -o /dev/null --max-time 1 http://127.0.0.1:18080/; then echo "gateway on 127.0.0.1:18080 (${svc})"; exit 0; fi
      sleep 1
    done
    echo "port-forward did not come up; see ${STATE}/port-forward.log" >&2; exit 1 ;;
  stop)
    if [ -f "${PIDFILE}" ]; then kill "$(cat "${PIDFILE}")" 2>/dev/null || true; rm -f "${PIDFILE}"; fi
    echo "stopped" ;;
  status)
    if [ -f "${PIDFILE}" ] && kill -0 "$(cat "${PIDFILE}")" 2>/dev/null; then echo "running"; else echo "stopped"; exit 1; fi ;;
  *) echo "usage: $0 start|stop|status" >&2; exit 2 ;;
esac
