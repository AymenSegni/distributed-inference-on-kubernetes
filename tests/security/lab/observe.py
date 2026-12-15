"""Lab observations that sit beside the security cases, recorded apart from them.

  probes OUT      every lab probe of connectivity-matrix.yaml, as connected or not
  smoke OUT       one valid request per tenant through the gateway
  bodies OUT      contract-review requests of 64 KiB and 1 MiB, both under the
                  processor's 4 MiB limit, to see which layer limits body size
  artifacts OUT   the init and main container states of verify-good and
                  verify-tampered, with the verifier's own output
  forged OUT      the forged token of the credentials case (no audience) and the
                  same token with the right audience, with Envoy's reply text
  unrouted OUT    POST requests that match no route, with and without a credential
                  and with another Host header, and the route itself as a control;
                  a body starting "inference error" came from the Endpoint Picker

Run from tests/security with the lab inputs in the environment (run.sh does).
Form: composed for DI-OPERATE-01.
"""

from __future__ import annotations

import base64
import json
import os
import time
import subprocess
import sys
from pathlib import Path

import yaml

from di_security.lab import CHAT_PATH, Gateway, chat_body, probe

MATRIX = Path(__file__).resolve().parents[1] / "connectivity-matrix.yaml"


def write(out: str, data) -> None:
    Path(out).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


def probes(out: str) -> None:
    m = yaml.safe_load(MATRIX.read_text())
    rows = []
    for kind in ("positive", "negative"):
        for p in m["lab_probes"][kind]:
            rows.append({"kind": kind, "from": p["from"], "to": p["to"], "port": p["port"], "connected": probe(p["from"], p["to"], p["port"])})
    write(out, rows)


def smoke(out: str) -> None:
    gw = Gateway()
    rows = []
    for tenant, listener, headers in (
        ("helpdesk", "https", {"Authorization": f"Bearer {os.environ['DI_SEC_TOKEN_HELPDESK']}"}),
        ("contract-review", "https", {"Authorization": f"Bearer {os.environ['DI_SEC_TOKEN_CONTRACT_REVIEW']}"}),
        ("support-ops", "batch", {"x-api-key": os.environ["DI_SEC_API_KEY_SUPPORT_OPS"]}),
    ):
        r = gw.request(listener, "POST", CHAT_PATH, chat_body(), headers)
        rows.append({"tenant": tenant, "listener": listener, "status": r.status})
    write(out, rows)


def bodies(out: str) -> None:
    gw = Gateway()
    h = {"Authorization": f"Bearer {os.environ['DI_SEC_TOKEN_CONTRACT_REVIEW']}"}
    rows = []
    for name, size in (("64KiB", 64 << 10), ("1MiB", 1 << 20)):
        body = chat_body(padding="x" * size)
        r = gw.request("https", "POST", CHAT_PATH, body, h)
        rows.append({"body": name, "bytes": len(body), "status": r.status, "response": r.body[:200].decode(errors="replace")})
    write(out, rows)


def artifacts(out: str) -> None:
    ctx = os.environ["DI_SEC_KUBECTL_CONTEXT"]
    rows = []
    for pod in ("verify-good", "verify-tampered"):
        status = json.loads(subprocess.run(["kubectl", "--context", ctx, "get", "pod", "-n", "support-artifacts", pod, "-o", "json"],
                                           capture_output=True, text=True, check=True, timeout=30).stdout)["status"]
        init = {s["name"]: s for s in status.get("initContainerStatuses", [])}.get("fetch-and-verify", {})
        term = init.get("state", {}).get("terminated") or init.get("lastState", {}).get("terminated") or {}
        main = {s["name"]: s for s in status.get("containerStatuses", [])}.get("main", {})
        log = subprocess.run(["kubectl", "--context", ctx, "logs", "-n", "support-artifacts", pod, "-c", "fetch-and-verify"]
                             + (["--previous"] if not init.get("state", {}).get("terminated") and init.get("lastState", {}).get("terminated") else []),
                             capture_output=True, text=True, timeout=30)
        rows.append({"pod": pod, "init_exit_code": term.get("exitCode"), "init_restarts": init.get("restartCount"),
                     "main_started": bool(main.get("started")), "pod_ready": any(c["type"] == "Ready" and c["status"] == "True" for c in status.get("conditions", [])),
                     "verifier_output": log.stdout.strip().splitlines()[-3:]})
    write(out, rows)


def forged(out: str) -> None:
    def token(claims: dict) -> str:
        part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
        return f"{part({'alg': 'RS256', 'typ': 'JWT'})}.{part(claims)}.c2ln"

    gw = Gateway()
    claims = {"iss": "https://idp.example.com", "tenant": "helpdesk", "objective": "support-chat"}
    rows = []
    for name, c in (("as-in-case-no-audience", claims),
                    ("with-audience-and-expiry", {**claims, "aud": "support-assistant", "exp": int(time.time()) + 3600})):
        r = gw.request("https", "POST", CHAT_PATH, chat_body(), {"Authorization": f"Bearer {token(c)}"})
        rows.append({"token": name, "status": r.status, "response": r.body[:200].decode(errors="replace")})
    write(out, rows)


def unrouted(out: str) -> None:
    gw = Gateway()
    helpdesk = {"Authorization": f"Bearer {os.environ['DI_SEC_TOKEN_HELPDESK']}"}
    rows = []
    for listener, path, headers, note in (
        ("https", "/support/x/tokenize", {}, "no route, no credential"),
        ("batch", "/support/x/tokenize", {}, "no route, no credential"),
        ("https", "/support/x/tokenize", {"Host": "other.example.com"}, "no virtual host, no credential"),
        ("https", "/support/support-assistant/tokenize", helpdesk, "no route, valid credential"),
        ("https", CHAT_PATH, {}, "the route, no credential (control)"),
        ("batch", CHAT_PATH, {}, "the route, no credential (control)"),
    ):
        r = gw.request(listener, "POST", path, chat_body(), headers)
        rows.append({"listener": listener, "path": path, "host": headers.get("Host", gw.host), "note": note, "status": r.status,
                     "reached_endpoint_picker": r.body.startswith(b"inference error"), "response": r.body[:120].decode(errors="replace")})
    write(out, rows)


if __name__ == "__main__":
    commands = {"probes": probes, "smoke": smoke, "bodies": bodies, "artifacts": artifacts, "forged": forged, "unrouted": unrouted}
    if len(sys.argv) != 3 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    commands[sys.argv[1]](sys.argv[2])
