"""The lab environment file: KEY=VALUE lines, parsed, never sourced.

The CPU lab's scripts write this file. Part 11's harness sourced exercise
scripts into its own shell; this runner reads plain assignments and rejects
anything that looks like shell code. URLs must be http(s), and for a kind-cpu
environment they must point at a loopback address (the lab port-forwards),
so load and queries cannot be sent to an arbitrary host.

Keys (required unless marked optional):

    KUBE_CONTEXT            kubeconfig context of the lab, e.g. kind-di-operate-cpu
    NAMESPACE               namespace of the service, e.g. support
    LLMISVC_NAME            LLMInferenceService name, e.g. support-assistant
    MODEL_NAME              model name sent in requests, e.g. support-assistant
    GATEWAY_URL             e.g. http://127.0.0.1:18080
    INFERENCE_PATH          e.g. /support/support-assistant/v1/chat/completions
    PROMETHEUS_URL          optional; needed by exercises that read metrics
    PICKER_SERVICE          optional; if set, must equal the InferencePool's
                            endpointPickerRef.name, which the adapters read
    CAPTURE_NAMESPACES      optional; comma-separated namespaces whose Pod
                            images are recorded (default below)
    AUTH_TOKEN_FILE         optional; path of a file holding a bearer token
                            for a synthetic test tenant. Read at run time,
                            never logged or stored.
"""

from __future__ import annotations

import ipaddress
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from .model import RunnerError

LINE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")
FORBIDDEN = ("$(", "`", "${", ";", "&&", "||", "|")
REQUIRED = ("KUBE_CONTEXT", "NAMESPACE", "LLMISVC_NAME", "MODEL_NAME", "GATEWAY_URL", "INFERENCE_PATH")
DEFAULT_CAPTURE = "support,kserve,envoy-gateway-system,envoy-ai-gateway-system,keda,monitoring"
NAME = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")


@dataclass(frozen=True)
class LabEnvironment:
    kube_context: str
    namespace: str
    llmisvc_name: str
    model_name: str
    gateway_url: str
    inference_path: str
    prometheus_url: str | None
    picker_service: str | None
    capture_namespaces: tuple[str, ...]
    auth_token_file: str | None

    def describe(self) -> dict[str, object]:
        return {
            "kube_context": self.kube_context,
            "namespace": self.namespace,
            "llmisvc_name": self.llmisvc_name,
            "model_name": self.model_name,
            "gateway_url": _host_only(self.gateway_url),
            "inference_path": self.inference_path,
            "prometheus_url": _host_only(self.prometheus_url) if self.prometheus_url else None,
            "picker_service": self.picker_service,
            "capture_namespaces": list(self.capture_namespaces),
            "authenticated_load": self.auth_token_file is not None,
        }

    def read_token(self) -> str | None:
        if not self.auth_token_file:
            return None
        token = Path(self.auth_token_file).read_text(encoding="utf-8").strip()
        if not token or any(c.isspace() for c in token):
            raise RunnerError("AUTH_TOKEN_FILE is empty or malformed")
        return token


def _host_only(url: str | None) -> str | None:
    if url is None:
        return None
    parts = urllib.parse.urlsplit(url)
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{parts.hostname}{port}"


def parse_env_text(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        match = LINE.match(line)
        if not match:
            raise RunnerError(f"env file line {number}: not KEY=VALUE")
        key, value = match.group(1), match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if any(token in value for token in FORBIDDEN):
            raise RunnerError(f"env file line {number}: {key} contains shell syntax; values are literal")
        if key in values:
            raise RunnerError(f"env file line {number}: {key} set twice")
        values[key] = value
    return values


def _check_url(key: str, url: str, *, loopback_only: bool) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise RunnerError(f"{key} must be an http(s) URL")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise RunnerError(f"{key} must not carry credentials, a query or a fragment")
    if loopback_only:
        host = parts.hostname
        try:
            is_loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            is_loopback = host == "localhost" or host.endswith(".localhost")
        if not is_loopback:
            raise RunnerError(f"{key} must point at a loopback address for a kind-cpu environment")


def load_lab_environment(path: Path, *, environment_kind: str) -> LabEnvironment:
    try:
        values = parse_env_text(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise RunnerError(f"cannot read env file {path}: {exc}") from exc
    missing = [k for k in REQUIRED if not values.get(k)]
    if missing:
        raise RunnerError(f"env file {path} lacks {', '.join(missing)}")
    loopback = environment_kind == "kind-cpu"
    _check_url("GATEWAY_URL", values["GATEWAY_URL"], loopback_only=loopback)
    if values.get("PROMETHEUS_URL"):
        _check_url("PROMETHEUS_URL", values["PROMETHEUS_URL"], loopback_only=loopback)
    if not values["INFERENCE_PATH"].startswith("/"):
        raise RunnerError("INFERENCE_PATH must start with /")
    for key in ("NAMESPACE", "LLMISVC_NAME"):
        if not NAME.match(values[key]):
            raise RunnerError(f"{key} is not a Kubernetes name")
    capture = tuple(n for n in values.get("CAPTURE_NAMESPACES", DEFAULT_CAPTURE).split(",") if n)
    if any(not NAME.match(n) for n in capture):
        raise RunnerError("CAPTURE_NAMESPACES holds an invalid namespace name")
    return LabEnvironment(
        kube_context=values["KUBE_CONTEXT"],
        namespace=values["NAMESPACE"],
        llmisvc_name=values["LLMISVC_NAME"],
        model_name=values["MODEL_NAME"],
        gateway_url=values["GATEWAY_URL"],
        inference_path=values["INFERENCE_PATH"],
        prometheus_url=values.get("PROMETHEUS_URL") or None,
        picker_service=values.get("PICKER_SERVICE") or None,
        capture_namespaces=capture,
        auth_token_file=values.get("AUTH_TOKEN_FILE") or None,
    )
