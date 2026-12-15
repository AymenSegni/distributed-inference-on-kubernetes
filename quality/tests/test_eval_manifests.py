# Provenance: composed for DI-OPERATE-01 (M9, F02, F24). Validation status: these are the unit tests.
"""Static isolation checks over manifests/15-quality.

A reachability model built from the manifests: what the evaluator pod may
connect to (NetworkPolicy egress), and what the evaluation gateway routes
(HTTPRoute). Static only: no API server, CNI or gateway ran these objects."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from qgate import REPO_ROOT

DIR = REPO_ROOT / "manifests" / "15-quality"
DOCS = [d for f in sorted(DIR.glob("*.yaml")) for d in yaml.safe_load_all(f.read_text()) if d]
NS = "quality-eval"
INFERENCE_PATHS = {"/v1/chat/completions", "/v1/completions"}


def kind(k):
    return [d for d in DOCS if d["kind"] == k]


def test_every_namespaced_object_is_in_quality_eval():
    for d in DOCS:
        if d["kind"] != "Namespace":
            assert d["metadata"].get("namespace") == NS, d["metadata"]["name"]


def test_no_cluster_scoped_grants():
    assert not kind("ClusterRole") and not kind("ClusterRoleBinding")


def test_evaluator_has_no_api_token():
    sa = kind("ServiceAccount")[0]
    assert sa["automountServiceAccountToken"] is False
    job = kind("Job")[0]["spec"]["template"]["spec"]
    assert job["automountServiceAccountToken"] is False and job["serviceAccountName"] == sa["metadata"]["name"]
    assert not any(s["name"] == sa["metadata"]["name"] for rb in kind("RoleBinding") for s in rb["subjects"])


def test_operator_role_is_narrow():
    for rule in kind("Role")[0]["rules"]:
        assert "*" not in rule["verbs"] and "*" not in rule["resources"]
        assert not {"update", "patch", "escalate", "bind", "impersonate"} & set(rule["verbs"])
        assert not {"secrets", "roles", "rolebindings"} & set(rule["resources"])


def test_references_have_no_generated_route():
    for svc in kind("LLMInferenceService"):
        assert "route" not in (svc["spec"].get("router") or {}), svc["metadata"]["name"]
        assert "gateway" not in (svc["spec"].get("router") or {})


def test_reference_images_pinned_by_digest():
    for svc in kind("LLMInferenceService"):
        for role in (svc["spec"], svc["spec"].get("prefill") or {}):
            for c in (role.get("template") or {}).get("containers", []):
                assert "@sha256:" in c["image"]


def test_route_attaches_only_to_the_evaluation_gateway():
    for r in kind("HTTPRoute"):
        assert [p["name"] for p in r["spec"]["parentRefs"]] == ["quality-eval-gateway"]
        assert all(p.get("namespace", NS) == NS for p in r["spec"]["parentRefs"])
    gw = kind("Gateway")[0]
    assert all(lst["allowedRoutes"]["namespaces"]["from"] == "Same" for lst in gw["spec"]["listeners"])


def routed():
    out = []
    for r in kind("HTTPRoute"):
        for rule in r["spec"]["rules"]:
            rewrite = next(f["urlRewrite"]["path"]["replaceFullPath"] for f in rule["filters"] if f["type"] == "URLRewrite")
            for m in rule["matches"]:
                out.append((m["path"]["type"], m["path"]["value"], m.get("method"), rewrite,
                            [(b.get("kind", "Service"), b["name"], b.get("namespace", NS)) for b in rule["backendRefs"]]))
    return out


def test_only_exact_post_inference_paths_are_routed():
    refs = {s["metadata"]["name"] for s in kind("LLMInferenceService")}
    for ptype, value, method, rewrite, backends in routed():
        assert ptype == "Exact" and method == "POST"
        assert rewrite in INFERENCE_PATHS
        prefix = value.split("/")[1]
        assert prefix in refs and value == f"/{prefix}{rewrite}"
        for k, name, ns in backends:
            assert ns == NS
            assert name in (f"{prefix}-kserve-workload-svc", f"{prefix}-inference-pool")


@pytest.mark.parametrize("path", ["/metrics", "/health", "/tokenize", "/v1/models", "/v1/load_lora_adapter",
                                  "/reset_prefix_cache", "/ref-fp8/metrics", "/ref-fp8/v1/load_lora_adapter",
                                  "/support/support-assistant/v1/chat/completions"])
def test_management_and_production_paths_are_not_routed(path):
    assert not any(value == path for _, value, *_ in routed())


def test_authorization_admits_only_the_evaluation_tenant():
    sp = kind("SecurityPolicy")[0]["spec"]
    assert sp["targetRefs"][0]["name"] == "quality-eval-gateway"
    assert sp["authorization"]["defaultAction"] == "Deny"
    allows = [r for r in sp["authorization"]["rules"] if r["action"] == "Allow"]
    assert len(allows) == 1
    assert allows[0]["principal"]["jwt"]["claims"] == [{"name": "tenant", "values": ["quality-eval"]}]


def test_rate_limit_present():
    assert kind("BackendTrafficPolicy")[0]["spec"]["rateLimit"]["type"] == "Local"


def policies_for(labels):
    def selects(np):
        want = np["spec"]["podSelector"].get("matchLabels", {})
        return all(labels.get(k) == v for k, v in want.items())
    return [np for np in kind("NetworkPolicy") if selects(np)]


def test_default_deny_both_directions():
    dd = [np for np in kind("NetworkPolicy") if np["spec"]["podSelector"] == {}]
    assert dd and set(dd[0]["spec"]["policyTypes"]) == {"Ingress", "Egress"}
    assert "ingress" not in dd[0]["spec"] and "egress" not in dd[0]["spec"]


def test_evaluator_egress_reaches_only_dns_and_the_evaluation_gateway():
    labels = kind("Job")[0]["spec"]["template"]["metadata"]["labels"]
    peers = []
    for np in policies_for(labels):
        for rule in np["spec"].get("egress", []):
            for to in rule["to"]:
                assert "ipBlock" not in to, "the evaluator gets no IP-range egress"
                peers.append((to["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"], to["podSelector"]["matchLabels"]))
    assert peers == [("kube-system", {"k8s-app": "kube-dns"}),
                     ("envoy-gateway-system", {"gateway.envoyproxy.io/owning-gateway-name": "quality-eval-gateway",
                                               "gateway.envoyproxy.io/owning-gateway-namespace": NS})]
    # in particular: nothing in namespace support, no production gateway, no reference pod directly
    assert not any(ns == "support" for ns, _ in peers)


def test_references_accept_traffic_only_from_the_evaluation_gateway_and_each_other():
    labels = {"app.kubernetes.io/part-of": "llminferenceservice"}
    for np in policies_for(labels):
        for rule in np["spec"].get("ingress", []):
            for frm in rule["from"]:
                if "namespaceSelector" in frm:
                    assert frm["namespaceSelector"]["matchLabels"] == {"kubernetes.io/metadata.name": "envoy-gateway-system"}
                    assert frm["podSelector"]["matchLabels"]["gateway.envoyproxy.io/owning-gateway-name"] == "quality-eval-gateway"
                else:
                    assert frm["podSelector"]["matchLabels"] == labels
                assert "ipBlock" not in frm


def test_reference_egress_excludes_private_ranges():
    labels = {"app.kubernetes.io/part-of": "llminferenceservice"}
    for np in policies_for(labels):
        for rule in np["spec"].get("egress", []):
            for to in rule["to"]:
                block = to.get("ipBlock")
                if block and block["cidr"] == "0.0.0.0/0":
                    assert {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"} <= set(block["except"])
                    assert [p["port"] for p in rule["ports"]] == [443]


def test_evaluator_job_is_hardened_and_cleans_up():
    spec = kind("Job")[0]["spec"]
    assert spec["ttlSecondsAfterFinished"] > 0 and spec["activeDeadlineSeconds"] > 0
    pod = spec["template"]["spec"]
    assert pod["securityContext"]["runAsNonRoot"] is True
    c = pod["containers"][0]
    assert c["securityContext"]["allowPrivilegeEscalation"] is False
    assert c["securityContext"]["readOnlyRootFilesystem"] is True
    assert "/ref-" in next(a for a in c["args"] if a.startswith("--model_args"))


def test_gpu_quota_bounds_the_run():
    quota = kind("ResourceQuota")[0]["spec"]["hard"]
    gpus = sum(1 + (1 if s["spec"].get("prefill") else 0) for s in kind("LLMInferenceService"))
    assert int(quota["requests.nvidia.com/gpu"]) == gpus == 4


def test_evaluation_gateway_gets_no_load_balancer():
    gw = kind("Gateway")[0]["spec"]
    ref = gw["infrastructure"]["parametersRef"]
    proxy = next(p for p in kind("EnvoyProxy") if p["metadata"]["name"] == ref["name"])
    assert ref["kind"] == "EnvoyProxy"
    assert proxy["spec"]["provider"]["kubernetes"]["envoyService"]["type"] == "ClusterIP"
