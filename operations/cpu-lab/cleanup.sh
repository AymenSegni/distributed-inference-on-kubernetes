#!/usr/bin/env bash
# Delete the disposable CPU lab and verify it is gone. Idempotent.
# Form: composed (DI-OPERATE-01, M5).
#
# Usage: operations/cpu-lab/cleanup.sh
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLUSTER="di-operate-cpu"
STATE="${DI_OPERATE_LAB_STATE_DIR:-${HERE}/.state}"

"${HERE}/port-forward.sh" stop 2>/dev/null || true
if kind get clusters 2>/dev/null | grep -qx "${CLUSTER}"; then
  kind delete cluster --name "${CLUSTER}" --kubeconfig "${STATE}/kubeconfig"
fi
if kind get clusters 2>/dev/null | grep -qx "${CLUSTER}"; then
  echo "cleanup FAILED: cluster ${CLUSTER} still exists" >&2
  exit 1
fi
rm -f "${STATE}/kubeconfig" "${STATE}/lab.env" "${STATE}/sandbox-allowlist.yaml"
echo "cleanup verified: no cluster named ${CLUSTER}"
