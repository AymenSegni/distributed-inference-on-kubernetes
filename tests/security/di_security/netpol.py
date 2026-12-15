"""Offline evaluator for Kubernetes NetworkPolicy (networking.k8s.io/v1).

Computes which connections a set of policies admits between labelled
endpoints, following the semantics in the Kubernetes documentation
(https://kubernetes.io/docs/concepts/services-networking/network-policies/):

* A pod is isolated for a direction when at least one policy in its namespace
  selects it and lists that direction in policyTypes (Ingress is implied; Egress
  is implied when the policy has egress rules). An isolated pod admits only
  what the union of the selecting policies' rules allows: rules are additive.
* A connection needs both the source's egress and the destination's ingress to
  allow it. Policies in the evaluated namespace govern only its own pods; a
  peer outside it is treated as unrestricted on its own side.
* namespaceSelector and podSelector in one peer element mean AND; separate
  elements mean OR. A rule with no peers admits all peers, with no ports all
  ports and protocols. protocol defaults to TCP; endPort makes a range.

Not modelled: named ports, node-to-pod traffic (kubelet probes), CNI-specific
extensions, Service IPs. Placeholder CIDRs (such as CONTROL_PLANE_IP/32) match
endpoints whose ``ip`` equals the text before the slash.

Provenance: composed for DI-OPERATE-01 (F11, F41). Validation status:
static-validated by its own unit tests.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Endpoint:
    name: str
    namespace: str | None = None  # None for IP endpoints
    labels: dict[str, str] = field(default_factory=dict, hash=False, compare=False)
    ns_labels: dict[str, str] = field(default_factory=dict, hash=False, compare=False)
    ip: str | None = None

    @property
    def is_pod(self) -> bool:
        return self.namespace is not None


def _match_expr(labels: dict[str, str], expr: dict[str, Any]) -> bool:
    key, op, values = expr["key"], expr["operator"], expr.get("values", [])
    if op == "In":
        return labels.get(key) in values
    if op == "NotIn":
        return labels.get(key) not in values
    if op == "Exists":
        return key in labels
    if op == "DoesNotExist":
        return key not in labels
    raise ValueError(f"unknown operator {op}")


def selector_matches(selector: dict[str, Any] | None, labels: dict[str, str]) -> bool:
    if selector is None:
        return False
    for k, v in (selector.get("matchLabels") or {}).items():
        if labels.get(k) != v:
            return False
    return all(_match_expr(labels, e) for e in selector.get("matchExpressions") or [])


def _ip_in(cidr: str, ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return cidr.split("/")[0] == ip  # placeholder text


def peer_matches(peer: dict[str, Any], policy_ns: str, ep: Endpoint) -> bool:
    if "ipBlock" in peer:
        if ep.is_pod or ep.ip is None:
            return False
        block = peer["ipBlock"]
        return _ip_in(block["cidr"], ep.ip) and not any(_ip_in(x, ep.ip) for x in block.get("except") or [])
    if not ep.is_pod:
        return False
    ns_sel, pod_sel = peer.get("namespaceSelector"), peer.get("podSelector")
    if ns_sel is None and pod_sel is None:
        return False
    ns_ok = ep.namespace == policy_ns if ns_sel is None else selector_matches(ns_sel, ep.ns_labels)
    pod_ok = True if pod_sel is None else selector_matches(pod_sel, ep.labels)
    return ns_ok and pod_ok


def port_matches(ports: list[dict[str, Any]] | None, protocol: str, port: int) -> bool:
    if not ports:
        return True
    for p in ports:
        if p.get("protocol", "TCP") != protocol:
            continue
        if "port" not in p:
            return True
        start = p["port"]
        if not isinstance(start, int):
            raise ValueError("named ports are not modelled")
        end = p.get("endPort", start)
        if start <= port <= end:
            return True
    return False


def _types(policy: dict[str, Any]) -> list[str]:
    spec = policy["spec"]
    if "policyTypes" in spec:
        return spec["policyTypes"]
    return ["Ingress", "Egress"] if spec.get("egress") else ["Ingress"]


class PolicySet:
    def __init__(self, policies: list[dict[str, Any]], namespace: str):
        self.namespace = namespace
        self.policies = [
            p for p in policies if p.get("kind") == "NetworkPolicy" and p["metadata"].get("namespace") == namespace
        ]

    def _selecting(self, ep: Endpoint, direction: str) -> list[dict[str, Any]]:
        if not ep.is_pod or ep.namespace != self.namespace:
            return []
        return [
            p
            for p in self.policies
            if direction in _types(p) and selector_matches(p["spec"].get("podSelector", {}), ep.labels)
        ]

    def _allows(self, selecting, key, peer_ep, protocol, port) -> bool:
        for p in selecting:
            for rule in p["spec"].get(key) or []:
                peers = rule.get("from" if key == "ingress" else "to")
                if peers and not any(peer_matches(peer, self.namespace, peer_ep) for peer in peers):
                    continue
                if port_matches(rule.get("ports"), protocol, port):
                    return True
        return False

    def allowed(self, src: Endpoint, dst: Endpoint, protocol: str, port: int) -> bool:
        egress = self._selecting(src, "Egress")
        if egress and not self._allows(egress, "egress", dst, protocol, port):
            return False
        ingress = self._selecting(dst, "Ingress")
        return not ingress or self._allows(ingress, "ingress", src, protocol, port)

    def governs(self, src: Endpoint, dst: Endpoint) -> bool:
        """True when at least one side is a pod of the evaluated namespace."""
        return any(e.is_pod and e.namespace == self.namespace for e in (src, dst))

    def effective(self, endpoints: list[Endpoint], protocols: list[str], ports: list[int]) -> set[tuple[str, str, str, int]]:
        out = set()
        for src in endpoints:
            for dst in endpoints:
                if src is dst or not self.governs(src, dst):
                    continue
                if not dst.is_pod and not src.is_pod:
                    continue
                for proto in protocols:
                    for port in ports:
                        if self.allowed(src, dst, proto, port):
                            out.add((src.name, dst.name, proto, port))
        return out
