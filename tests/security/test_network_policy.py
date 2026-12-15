"""F11 and F41: the effective NetworkPolicy set has no unintended allow.

Offline. Computes the effective allow set of manifests/09-security/
80-network-policies.yaml over the endpoints of connectivity-matrix.yaml and
requires it to equal the intended set. Then shows, on the article's own
policies, the allows that the tightened set removes.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pytest
import yaml

from di_security.netpol import Endpoint, PolicySet, port_matches, selector_matches

ROOT = Path(__file__).resolve().parents[2]
MATRIX = Path(__file__).with_name("connectivity-matrix.yaml")
POLICIES = ROOT / "manifests" / "09-security" / "80-network-policies.yaml"
ARTICLE = Path(__file__).parent / "fixtures" / "part9-article-network-policies.yaml"


def load_docs(path: Path) -> list[dict]:
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def matrix():
    m = yaml.safe_load(MATRIX.read_text())
    eps = []
    for e in m["endpoints"]:
        ns = e.get("namespace")
        eps.append(
            Endpoint(
                name=e["name"],
                namespace=ns,
                labels=e.get("labels", {}),
                ns_labels={"kubernetes.io/metadata.name": ns} if ns else {},
                ip=e.get("ip"),
            )
        )
    intended = set()
    for a in m["allow"]:
        for port in a["ports"]:
            intended.add((a["from"], a["to"], a["protocol"], port))
    return m, eps, intended


@lru_cache(maxsize=4)
def effective(path: Path):
    m, eps, _ = matrix()
    ps = PolicySet(load_docs(path), m["namespace"])
    return ps.effective(eps, m["probe"]["protocols"], m["probe"]["ports"])


def test_matrix_names_are_endpoints():
    m, eps, intended = matrix()
    names = {e.name for e in eps}
    for src, dst, _, _ in intended:
        assert src in names and dst in names
    for kind in ("positive", "negative"):
        for p in m["lab_probes"][kind]:
            assert p["from"] in names and p["to"] in names
    for p in m["lab_probes"]["positive"]:
        assert (p["from"], p["to"], "TCP", p["port"]) in intended
    for p in m["lab_probes"]["negative"]:
        assert (p["from"], p["to"], "TCP", p["port"]) not in intended


def test_effective_set_equals_intended_set():
    _, _, intended = matrix()
    got = effective(POLICIES)
    unintended = sorted(got - intended)
    blocked = sorted(intended - got)
    assert not unintended, f"unintended allows: {unintended}"
    assert not blocked, f"needed connections blocked: {blocked}"


@pytest.mark.parametrize(
    "edge",
    [
        ("decode", "prefill", "UDP", 30000),  # article: every protocol between workload pods
        ("decode", "prefill", "SCTP", 22),
        ("prefill", "decode", "TCP", 5600),  # article: both directions, every port
        ("decode", "prefill", "TCP", 9090),
        ("grafana", "decode", "TCP", 8000),  # article: any pod in monitoring
        ("grafana", "picker", "TCP", 9090),
        ("envoy-gateway-controller", "decode", "TCP", 8000),  # article: any pod in envoy-gateway-system
        ("other-gateway-proxy", "picker", "TCP", 9002),
    ],
)
def test_article_policies_allow_what_the_tightened_set_refuses(edge):
    assert edge in effective(ARTICLE), "the article's set was expected to allow this"
    assert edge not in effective(POLICIES)


def test_article_policies_never_allowed_tenant_salt():
    # Part 9 says to allow 9000 from envoy-gateway-system if the salt service runs
    # in support, but its policy file has no such rule: with default deny the
    # body processor is unreachable and, failOpen false, every request fails.
    assert ("envoy-proxy", "tenant-salt", "TCP", 9000) not in effective(ARTICLE)
    assert ("envoy-proxy", "tenant-salt", "TCP", 9000) in effective(POLICIES)


def test_ucx_range_matches_the_service_environment():
    svc = load_docs(ROOT / "manifests" / "09-security" / "90-support-assistant-hardened.yaml")[0]
    ranges = set()
    for pod in (svc["spec"]["template"], svc["spec"]["prefill"]["template"]):
        main = next(c for c in pod["containers"] if c["name"] == "main")
        ranges |= {e["value"] for e in main["env"] if e["name"] == "UCX_TCP_PORT_RANGE"}
    assert ranges == {"30000-30099"}
    pol = {p["metadata"]["name"]: p for p in load_docs(POLICIES)}
    ports = [p for r in pol["prefill-ingress"]["spec"]["ingress"] for p in r.get("ports", []) if "endPort" in p]
    assert [(p["port"], p["endPort"]) for p in ports] == [(30000, 30099)]


# ---- evaluator self-tests ---------------------------------------------------


def test_selector_semantics():
    assert selector_matches({}, {"a": "b"})  # empty selector selects all
    assert not selector_matches(None, {"a": "b"})
    assert selector_matches({"matchExpressions": [{"key": "a", "operator": "In", "values": ["b"]}]}, {"a": "b"})
    assert not selector_matches({"matchExpressions": [{"key": "a", "operator": "DoesNotExist"}]}, {"a": "b"})


def test_port_semantics():
    assert port_matches(None, "UDP", 1)
    assert port_matches([{"port": 53}], "TCP", 53)  # protocol defaults to TCP
    assert not port_matches([{"port": 53}], "UDP", 53)
    assert port_matches([{"protocol": "TCP", "port": 10, "endPort": 20}], "TCP", 20)
    assert not port_matches([{"protocol": "TCP", "port": 10, "endPort": 20}], "TCP", 21)


def test_and_versus_or_peers():
    ns_label = {"kubernetes.io/metadata.name": "mon"}
    pol = {
        "kind": "NetworkPolicy",
        "metadata": {"name": "p", "namespace": "s"},
        "spec": {
            "podSelector": {},
            "policyTypes": ["Ingress"],
            "ingress": [{"from": [{"namespaceSelector": {"matchLabels": ns_label}, "podSelector": {"matchLabels": {"a": "1"}}}]}],
        },
    }
    dst = Endpoint("dst", "s", {"x": "y"}, {"kubernetes.io/metadata.name": "s"})
    good = Endpoint("good", "mon", {"a": "1"}, ns_label)
    other = Endpoint("other", "mon", {"a": "2"}, ns_label)
    ps = PolicySet([pol], "s")
    assert ps.allowed(good, dst, "TCP", 1)
    assert not ps.allowed(other, dst, "TCP", 1)
    # Split into two peer elements, the same selectors mean OR.
    pol["spec"]["ingress"][0]["from"] = [{"namespaceSelector": {"matchLabels": ns_label}}, {"podSelector": {"matchLabels": {"a": "1"}}}]
    assert ps.allowed(other, dst, "TCP", 1)
