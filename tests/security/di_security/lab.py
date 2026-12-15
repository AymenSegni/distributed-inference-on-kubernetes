"""CPU-lab client helpers: HTTPS requests through the gateway with a chosen
SNI and address, the request recorder, and in-cluster connection probes.

Everything is read from the environment; nothing here has defaults that point
at a real system. Provenance: composed for DI-OPERATE-01. Not run against a
lab by the author (the lab owner runs it).
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import ssl
import subprocess
import urllib.request
import uuid
from dataclasses import dataclass

CHAT_PATH = "/support/support-assistant/v1/chat/completions"
LAB_PATH = "/support/lab-recorder/v1/chat/completions"


def env(name: str) -> str | None:
    value = os.environ.get(name)
    return value if value else None


@dataclass
class Response:
    status: int
    body: bytes
    headers: dict[str, str]


class _Conn(http.client.HTTPSConnection):
    """HTTPS to `address` while presenting `host` for SNI and Host."""

    def __init__(self, host: str, port: int, address: str, context: ssl.SSLContext, timeout: float):
        super().__init__(host, port, context=context, timeout=timeout)
        self._address = address

    def connect(self):
        sock = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class Gateway:
    """DI_SEC_HOST (SNI and Host), DI_SEC_ADDRESS (where to connect, e.g. a
    port-forward on 127.0.0.1), DI_SEC_APPS_PORT, DI_SEC_BATCH_PORT and
    DI_SEC_CA_FILE (the lab CA)."""

    def __init__(self):
        self.host = env("DI_SEC_HOST") or "assistant.example.com"
        self.address = env("DI_SEC_ADDRESS") or "127.0.0.1"
        self.ports = {"https": int(env("DI_SEC_APPS_PORT") or 0), "batch": int(env("DI_SEC_BATCH_PORT") or 0)}
        ca = env("DI_SEC_CA_FILE")
        self.ctx = ssl.create_default_context(cafile=ca) if ca else None

    def ready(self) -> str | None:
        if not self.ctx:
            return "DI_SEC_CA_FILE is not set"
        if not all(self.ports.values()):
            return "DI_SEC_APPS_PORT and DI_SEC_BATCH_PORT are required"
        return None

    def request(self, listener: str, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None) -> Response:
        conn = _Conn(self.host, self.ports[listener], self.address, self.ctx, timeout=30)
        try:
            conn.request(method, path, body=body, headers={"Content-Type": "application/json", **(headers or {})})
            r = conn.getresponse()
            return Response(r.status, r.read(), {k.lower(): v for k, v in r.getheaders()})
        finally:
            conn.close()


def chat_body(model: str = "support-assistant", **extra) -> bytes:
    return json.dumps({"model": model, "messages": [{"role": "user", "content": "synthetic ping"}], "max_tokens": 1, **extra}).encode()


def marker() -> str:
    return f"sec-{uuid.uuid4().hex[:16]}"


class Recorder:
    """DI_SEC_RECORDER_URL: the recorder's admin listener (port-forward)."""

    def __init__(self):
        self.url = env("DI_SEC_RECORDER_URL")

    def records(self, mark: str) -> list[dict]:
        with urllib.request.urlopen(f"{self.url}/records?marker={mark}", timeout=10) as r:  # noqa: S310 - lab URL from env
            return json.load(r)


def probe(source: str, target: str, port: int, timeout_s: int = 3) -> bool | None:
    """Open a TCP connection from a probe pod. DI_SEC_KUBECTL_CONTEXT names the
    lab context (never a default), DI_SEC_PROBE_PODS maps endpoint names to
    namespace/pod, DI_SEC_TARGETS maps endpoint names to IPs or DNS names.
    Returns None when the probe is not configured."""
    ctx = env("DI_SEC_KUBECTL_CONTEXT")
    pods = dict(p.split("=", 1) for p in (env("DI_SEC_PROBE_PODS") or "").split(",") if "=" in p)
    targets = dict(p.split("=", 1) for p in (env("DI_SEC_TARGETS") or "").split(",") if "=" in p)
    if not ctx or source not in pods or target not in targets:
        return None
    ns, pod = pods[source].split("/", 1)
    cmd = ["kubectl", "--context", ctx, "exec", "-n", ns, pod, "--", "nc", "-z", "-w", str(timeout_s), targets[target], str(port)]
    return subprocess.run(cmd, capture_output=True, timeout=timeout_s + 30).returncode == 0
