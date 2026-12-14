# Provenance: composed for DI-OPERATE-01 (M8, F07). Form: new artifact.
# Validation status: static-validated (governance/tests/test_placement.py). Reads
# manifests only; never contacts a cluster.
"""Placement check: route each tenant only to pools whose manifests satisfy it.

Pool capabilities are derived from the LLMInferenceService manifest, not from a
label or a declaration:

* cache tiers: GPU always; OffloadingConnector with spec_name CPUOffloadingSpec
  (vLLM v0.34.0's default, vllm/v1/kv_offload/factory.py L31 and L62-L68) adds
  cpu-host-memory; every other connector or spec (LMCache, Mooncake,
  TieringOffloadingSpec, filesystem backends, anything unrecognised) counts as
  ``unknown`` and fails a volatile-only tenant closed;
* NixlConnector means KV blocks cross the pod network in plaintext (Part 14);
* --kv-events-config, --enable-log-requests, --enable-log-outputs,
  VLLM_LOGGING_LEVEL=DEBUG and VLLM_SERVER_DEV_MODE=1 are detected in args,
  command and the VLLM_ADDITIONAL_ARGS environment variable of every container
  of both roles (template and worker, containers and initContainers);
* an environment value from valueFrom cannot be read statically and fails a
  confidential tenant closed.

Residual risk, stated in every result: KServe merges LLMInferenceServiceConfig
presets in its controller after admission, so arguments a preset adds are not
in the manifest this check reads.
"""

from __future__ import annotations

import json
import shlex
from dataclasses import dataclass, field
from pathlib import Path

import jsonschema
import yaml

from govtools import REPO_ROOT, SCHEMA_DIR

VOLATILE_TIERS = {"gpu", "cpu-host-memory"}
PRESET_LIMITATION = ("KServe merges LLMInferenceServiceConfig presets after admission; arguments a preset adds "
                     "are not visible to this check (Part 14, Step 1)")


@dataclass
class Capabilities:
    tiers: set[str] = field(default_factory=lambda: {"gpu"})
    plaintext_kv_transfer: bool = False
    kv_events: bool = False
    request_logging: bool = False
    dev_endpoints: bool = False
    unresolved: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"tiers": sorted(self.tiers), "plaintext_kv_transfer": self.plaintext_kv_transfer,
                "kv_events": self.kv_events, "request_logging": self.request_logging,
                "dev_endpoints": self.dev_endpoints, "unresolved": list(self.unresolved)}


def _containers(spec: dict):
    for role, block in (("decode", spec), ("prefill", spec.get("prefill") or {})):
        for key in ("template", "worker"):
            tmpl = block.get(key) or {}
            for kind in ("containers", "initContainers"):
                for c in tmpl.get(kind) or []:
                    yield f"{role}/{key}/{c.get('name', '?')}", c


def _flag_values(tokens: list[str], flag: str) -> list[str]:
    values = []
    for i, tok in enumerate(tokens):
        if tok == flag and i + 1 < len(tokens):
            values.append(tokens[i + 1])
        elif tok.startswith(flag + "="):
            values.append(tok.split("=", 1)[1])
    return values


def _classify_connector(cfg: dict, caps: Capabilities, where: str) -> None:
    name = cfg.get("kv_connector")
    extra = cfg.get("kv_connector_extra_config") or {}
    if name == "MultiConnector":
        for sub in extra.get("connectors") or []:
            _classify_connector(sub, caps, where)
    elif name == "NixlConnector":
        caps.plaintext_kv_transfer = True
    elif name == "OffloadingConnector":
        spec = extra.get("spec_name", "CPUOffloadingSpec")
        if spec == "CPUOffloadingSpec":
            caps.tiers.add("cpu-host-memory")
        else:
            caps.tiers.add("unknown")
            caps.unresolved.append(f"{where}: offloading spec {spec} is not a verified volatile tier")
    else:
        caps.tiers.add("unknown")
        caps.unresolved.append(f"{where}: connector {name!r} is not a verified volatile tier")


def derive(manifest_path: Path) -> tuple[str, Capabilities]:
    docs = [d for d in yaml.safe_load_all(manifest_path.read_text(encoding="utf-8")) if d]
    services = [d for d in docs if d.get("kind") == "LLMInferenceService"]
    if len(services) != 1:
        raise ValueError(f"{manifest_path}: expected exactly one LLMInferenceService, found {len(services)}")
    svc = services[0]
    caps = Capabilities()
    for where, c in _containers(svc.get("spec") or {}):
        tokens = [str(t) for t in (c.get("command") or []) + (c.get("args") or [])]
        for env in c.get("env") or []:
            name = env.get("name")
            if "valueFrom" in env and name in ("VLLM_ADDITIONAL_ARGS", "VLLM_LOGGING_LEVEL", "VLLM_SERVER_DEV_MODE"):
                caps.unresolved.append(f"{where}: {name} comes from valueFrom and cannot be read statically")
                continue
            value = str(env.get("value", ""))
            if name == "VLLM_ADDITIONAL_ARGS":
                try:
                    tokens += shlex.split(value)
                except ValueError as exc:
                    caps.unresolved.append(f"{where}: VLLM_ADDITIONAL_ARGS does not parse: {exc}")
            elif name == "VLLM_LOGGING_LEVEL" and value.upper() == "DEBUG":
                caps.request_logging = True
            elif name == "VLLM_SERVER_DEV_MODE" and value not in ("", "0"):
                caps.dev_endpoints = True
        for raw in _flag_values(tokens, "--kv-transfer-config"):
            try:
                _classify_connector(json.loads(raw), caps, where)
            except json.JSONDecodeError:
                caps.tiers.add("unknown")
                caps.unresolved.append(f"{where}: --kv-transfer-config is not valid JSON")
        if _flag_values(tokens, "--kv-events-config") or "--kv-events-config" in tokens:
            caps.kv_events = True
        if any(t in ("--enable-log-requests", "--enable-log-outputs") or t.startswith(("--enable-log-requests=", "--enable-log-outputs="))
               for t in tokens):
            caps.request_logging = True
    return svc["metadata"]["name"], caps


def routes_from_httproutes(path: Path, pools: dict[str, dict], names: dict[str, str]) -> tuple[list[dict], list[str]]:
    """Read tenant routes from HTTPRoutes labeled governance.dik8s.io/tenant."""
    routes, problems = [], []
    by_backend = {}
    for pool_id, svc_name in names.items():
        by_backend[("InferencePool", f"{svc_name}-inference-pool")] = pool_id
        by_backend[("Service", f"{svc_name}-kserve-workload-svc")] = pool_id
    for doc in yaml.safe_load_all(path.read_text(encoding="utf-8")):
        if not doc or doc.get("kind") != "HTTPRoute":
            continue
        tenant = ((doc.get("metadata") or {}).get("labels") or {}).get("governance.dik8s.io/tenant")
        rname = (doc.get("metadata") or {}).get("name", "?")
        if not tenant:
            problems.append(f"HTTPRoute {rname}: no governance.dik8s.io/tenant label; its traffic cannot be placed")
            continue
        for rule in (doc.get("spec") or {}).get("rules") or []:
            for ref in rule.get("backendRefs") or []:
                key = (ref.get("kind", "Service"), ref.get("name"))
                pool = by_backend.get(key)
                if pool is None:
                    problems.append(f"HTTPRoute {rname}: backend {key[0]}/{key[1]} is not a pool in the policy")
                    continue
                routes.append({"tenant": tenant, "pool": pool, "isolation_mechanism": "pool",
                               "source": f"HTTPRoute {rname}"})
    return routes, problems


def _schema_errors(doc: dict) -> list[str]:
    schema = json.loads((SCHEMA_DIR / "placement-policy.schema.json").read_text())
    return [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}"
            for e in jsonschema.Draft202012Validator(schema).iter_errors(doc)]


def check(policy: dict, routing: dict | None = None, httproutes: Path | None = None,
          root: Path = REPO_ROOT) -> dict:
    """Return {status: PASS|FAIL|ERROR, findings, pools, limitations}."""
    errors = _schema_errors(policy) + (_schema_errors(routing) if routing else [])
    if errors:
        return {"status": "ERROR", "findings": errors, "pools": {}, "limitations": [PRESET_LIMITATION]}
    if policy["kind"] != "PlacementPolicy" or (routing and routing["kind"] != "RoutingTable"):
        return {"status": "ERROR", "findings": ["wrong document kinds"], "pools": {}, "limitations": [PRESET_LIMITATION]}
    findings: list[str] = []
    tenants = {t["id"]: t for t in policy["tenants"]}
    pools = {p["id"]: p for p in policy["pools"]}
    caps: dict[str, Capabilities] = {}
    names: dict[str, str] = {}
    for pid, pool in pools.items():
        try:
            names[pid], caps[pid] = derive(root / pool["manifest"])
        except (OSError, ValueError, yaml.YAMLError) as exc:
            return {"status": "ERROR", "findings": [f"pool {pid}: {exc}"], "pools": {}, "limitations": [PRESET_LIMITATION]}
        if pool["ownership"] == "dedicated" and (pool.get("dedicated_to") is None or pool["tenants_admitted"] != [pool["dedicated_to"]]):
            findings.append(f"pool {pid}: a dedicated pool admits exactly its dedicated tenant")
        declared = pool.get("declared_cache_persistence")
        if declared == "volatile" and not caps[pid].tiers <= VOLATILE_TIERS:
            findings.append(f"pool {pid}: declared volatile but its manifest uses tiers {sorted(caps[pid].tiers)}")
    if httproutes is not None:
        routes, problems = routes_from_httproutes(httproutes, pools, names)
        findings += problems
    else:
        routes = (routing or {}).get("routes", [])
    routed: dict[str, set[str]] = {}
    for r in routes:
        t, p = r["tenant"], r["pool"]
        if t not in tenants:
            findings.append(f"route to {p}: unknown tenant {t}; unplaced traffic is rejected")
            continue
        if p not in pools:
            findings.append(f"tenant {t}: route to unknown pool {p}")
            continue
        routed.setdefault(p, set()).add(t)
        req, cap, pool = tenants[t]["requires"], caps[p], pools[p]
        where = f"tenant {t} -> pool {p}"
        if r["isolation_mechanism"] == "request-flag":
            findings.append(f"{where}: relies on a per-request flag for a deployment-wide property")
        if t not in pool["tenants_admitted"]:
            findings.append(f"{where}: pool does not admit this tenant")
        bad_tiers = cap.tiers - set(req["allowed_cache_tiers"])
        if bad_tiers:
            findings.append(f"{where}: cache tiers {sorted(bad_tiers)} not allowed")
        if req["kv_events"] == "forbidden" and cap.kv_events:
            findings.append(f"{where}: KV events publish prompt token IDs")
        if req["request_logging"] == "forbidden" and cap.request_logging:
            findings.append(f"{where}: request, output or DEBUG logging is on")
        if req["plaintext_kv_transfer"] == "forbidden" and cap.plaintext_kv_transfer:
            findings.append(f"{where}: KV blocks cross the pod network in plaintext (NixlConnector)")
        if req["dev_endpoints"] == "forbidden" and cap.dev_endpoints:
            findings.append(f"{where}: VLLM_SERVER_DEV_MODE exposes development endpoints")
        if req["dedicated_pool"] and pool["ownership"] != "dedicated":
            findings.append(f"{where}: tenant requires a dedicated pool")
        if tenants[t]["data_class"] == "confidential" and cap.unresolved:
            findings.append(f"{where}: pool configuration not fully readable: {'; '.join(cap.unresolved)}")
    for p, ts in routed.items():
        if pools[p]["ownership"] == "dedicated" and ts != {pools[p]["dedicated_to"]}:
            findings.append(f"pool {p}: dedicated to {pools[p]['dedicated_to']} but routed from {sorted(ts)}")
    for t in tenants:
        if not any(t in ts for ts in routed.values()):
            findings.append(f"tenant {t}: no route to any eligible pool")
    return {"status": "FAIL" if findings else "PASS", "findings": findings,
            "pools": {p: c.as_dict() for p, c in caps.items()}, "limitations": [PRESET_LIMITATION]}
