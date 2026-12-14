"""F01, F02, F03, F11, F16: offline checks of the rendered Part 9 policy set.

Reads every object in manifests/09-security/ and checks the properties the
trust boundary depends on, across objects: what one policy assumes another
must provide. kubeconform (scripts/test-security.sh) checks the schemas; these
tests check the meaning. Static only: no gateway runs here.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "manifests" / "09-security"

# Every header Part 9's table lists as changing router or sidecar behavior.
ROUTER_HEADERS = {
    "x-llm-d-inference-objective",
    "x-gateway-inference-objective",
    "x-llm-d-inference-fairness-id",
    "x-gateway-inference-fairness-id",
    "x-llm-d-model-name-rewrite",
    "x-gateway-model-name-rewrite",
    "x-llm-d-slo-ttft-ms",
    "x-llm-d-slo-tpot-ms",
    "x-llm-d-inference-ttl",
    "x-prefiller-host-port",
    "x-data-parallel-rank",
}
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")


def objects() -> list[dict]:
    out = []
    for path in sorted(DIR.glob("*.yaml")):
        out += [d for d in yaml.safe_load_all(path.read_text()) if d]
    return out


OBJS = objects()


def get(kind: str, name: str | None = None) -> list[dict] | dict:
    found = [o for o in OBJS if o["kind"] == kind and (name is None or o["metadata"]["name"] == name)]
    if name is not None:
        assert len(found) == 1, f"{kind}/{name}: {len(found)} objects"
        return found[0]
    return found


def entitlements() -> dict:
    return json.loads(get("ConfigMap", "tenant-salt-entitlements")["data"]["entitlements.json"])


# ---- listeners and routes (F02) ---------------------------------------------


def test_gateway_has_only_https_listeners_scoped_to_support():
    gw = get("Gateway", "kserve-ingress-gateway")
    assert {(l["name"], l["protocol"], l["port"]) for l in gw["spec"]["listeners"]} == {("https", "HTTPS", 443), ("batch", "HTTPS", 8443)}
    for l in gw["spec"]["listeners"]:
        ns = l["allowedRoutes"]["namespaces"]
        assert ns["from"] == "Selector"
        assert ns["selector"]["matchLabels"] == {"kubernetes.io/metadata.name": "support"}
    proxy = get("EnvoyProxy", gw["spec"]["infrastructure"]["parametersRef"]["name"])
    assert proxy["spec"]["provider"]["kubernetes"]["envoyService"]["type"] == "ClusterIP"


def test_only_route_is_exact_post_with_full_path_rewrite():
    routes = get("HTTPRoute")
    assert [r["metadata"]["name"] for r in routes] == ["support-assistant-inference"]
    route = routes[0]
    assert {p.get("sectionName") for p in route["spec"]["parentRefs"]} == {"https", "batch"}
    for rule in route["spec"]["rules"]:
        assert rule["matches"], "a rule without matches matches every request"
        for m in rule["matches"]:
            assert m["path"]["type"] == "Exact"
            assert m["method"] == "POST"
            assert "headers" not in m and "queryParams" not in m
        rewrites = [f for f in rule.get("filters", []) if f["type"] == "URLRewrite"]
        assert len(rewrites) == 1 and rewrites[0]["urlRewrite"]["path"]["type"] == "ReplaceFullPath"
        assert all(b["kind"] == "InferencePool" for b in rule["backendRefs"])


def test_processor_routes_equal_http_route_paths():
    paths = {m["path"]["value"] for r in get("HTTPRoute", "support-assistant-inference")["spec"]["rules"] for m in r["matches"]}
    assert set(entitlements()["routes"]) == paths


def test_service_uses_the_managed_route_not_the_generated_one():
    svc = get("LLMInferenceService", "support-assistant")
    assert svc["spec"]["router"]["route"]["http"]["refs"] == [{"name": "support-assistant-inference"}]


# ---- headers and identity ---------------------------------------------------


@pytest.mark.parametrize("listener", ["https", "batch"])
def test_every_router_header_is_stripped_or_overwritten_early(listener):
    ctp = [c for c in get("ClientTrafficPolicy") if c["spec"]["targetRefs"][0].get("sectionName") == listener]
    assert len(ctp) == 1
    spec = ctp[0]["spec"]
    early = spec["headers"]["earlyRequestHeaders"]
    covered = set(early.get("remove", [])) | {s["name"] for s in early.get("set", [])}
    assert covered == ROUTER_HEADERS
    assert spec["headers"]["withUnderscoresAction"] == "RejectRequest"
    assert spec["path"]["escapedSlashesAction"] == "RejectRequest"
    if listener == "batch":
        assert early["set"] == [{"name": "x-llm-d-inference-objective", "value": "support-batch"}]


def test_identity_headers_come_from_verified_credentials():
    apps = get("SecurityPolicy", "support-apps")["spec"]
    (provider,) = apps["jwt"]["providers"]
    assert apps["jwt"].get("optional") in (None, False)
    assert {(c["header"], c["claim"]) for c in provider["claimToHeaders"]} == {
        ("x-llm-d-inference-objective", "objective"),
        ("x-llm-d-inference-fairness-id", "tenant"),
    }
    batch = get("SecurityPolicy", "support-batch")["spec"]
    assert batch["apiKeyAuth"]["forwardClientIDHeader"] == "x-llm-d-inference-fairness-id"
    assert batch["apiKeyAuth"]["sanitize"] is True


def authorized_pairs() -> set[tuple[str, str]]:
    pairs = set()
    for sp in get("SecurityPolicy"):
        authz = sp["spec"]["authorization"]
        assert authz["defaultAction"] == "Deny", sp["metadata"]["name"]
        for rule in authz["rules"]:
            assert rule["action"] == "Allow"
            assert rule["operation"]["methods"] == ["POST"]
            principal = rule["principal"]
            if "jwt" in principal:
                claims = {c["name"]: c["values"] for c in principal["jwt"]["claims"]}
                assert len(claims["tenant"]) == 1 and len(claims["objective"]) == 1
                pairs.add((claims["tenant"][0], claims["objective"][0]))
            else:
                (h,) = principal["headers"]
                assert h["name"] == "x-llm-d-inference-fairness-id"
                (tenant,) = h["values"]
                pairs.add((tenant, "support-batch"))  # set by strip-batch
    return pairs


def test_gateway_authorization_and_processor_entitlements_agree():
    ent = entitlements()["tenants"]
    from_processor = {(t, o) for t, e in ent.items() for o in e["objectives"]}
    assert authorized_pairs() == from_processor


def test_every_tenant_has_its_own_quota_and_no_wildcard_bucket():
    rules = get("BackendTrafficPolicy", "tenant-limits")["spec"]["rateLimit"]["global"]["rules"]
    tenants = []
    for r in rules:
        (sel,) = r["clientSelectors"]
        (h,) = sel["headers"]
        assert h["name"] == "x-llm-d-inference-fairness-id" and h["type"] == "Exact"
        tenants.append(h["value"])
    assert sorted(tenants) == sorted(entitlements()["tenants"])


# ---- body processor (F01) ---------------------------------------------------


def test_body_processor_is_buffered_fail_closed_and_on_the_route():
    eep = get("EnvoyExtensionPolicy", "tenant-salt")["spec"]
    assert eep["targetRefs"] == [{"group": "gateway.networking.k8s.io", "kind": "HTTPRoute", "name": "support-assistant-inference"}]
    (proc,) = eep["extProc"]
    assert proc["failOpen"] is False
    assert proc["processingMode"]["request"]["body"] == "Buffered"
    assert "response" not in proc["processingMode"]
    assert not proc["processingMode"].get("allowModeOverride", False)
    assert proc["messageTimeout"]
    svc = get("Service", proc["backendRefs"][0]["name"])
    assert svc["spec"]["ports"][0]["port"] == proc["backendRefs"][0]["port"]


def test_entitlements_configmap_equals_tested_example():
    example = json.loads((ROOT / "security" / "tenant-salt" / "testdata" / "entitlements.example.json").read_text())
    assert entitlements() == example
    assert "kv_transfer_params" in example["strip_fields"]


def test_tenant_salt_pod_is_locked_down():
    dep = get("Deployment", "tenant-salt")
    pod = dep["spec"]["template"]["spec"]
    assert pod["automountServiceAccountToken"] is False
    assert get("ServiceAccount", pod["serviceAccountName"])["automountServiceAccountToken"] is False
    assert pod["securityContext"]["runAsNonRoot"] is True
    (c,) = pod["containers"]
    sc = c["securityContext"]
    assert sc["readOnlyRootFilesystem"] and not sc["allowPrivilegeEscalation"] and sc["capabilities"]["drop"] == ["ALL"]
    assert "grpc" in c["readinessProbe"] and "grpc" in c["livenessProbe"]
    salt_items = {i["key"] for v in pod["volumes"] if "secret" in v for i in v["secret"]["items"]}
    assert salt_items == set(entitlements()["tenants"])


# ---- artifacts and images (F03, F16) ---------------------------------------


def roles():
    svc = get("LLMInferenceService", "support-assistant")
    return svc, {"decode": svc["spec"]["template"], "prefill": svc["spec"]["prefill"]["template"]}


def test_storage_initializer_off_and_verifier_in_both_roles():
    svc, pods = roles()
    assert svc["spec"]["storageInitializer"] == {"enabled": False}
    for role, pod in pods.items():
        names = [c["name"] for c in pod["initContainers"]]
        assert names == ["fetch-and-verify"], role
        args = pod["initContainers"][0]["args"]
        assert args[0] == "fetch-and-verify"
        main = next(c for c in pod["containers"] if c["name"] == "main")
        (mount,) = [m for m in main["volumeMounts"] if m["name"] == "verified-model"]
        assert mount == {"name": "verified-model", "mountPath": "/mnt/models", "subPath": "model", "readOnly": True}


def test_model_uri_pins_a_full_commit_and_matches_the_verifier():
    svc, pods = roles()
    uri = svc["spec"]["model"]["uri"]
    assert re.match(r"^gs://.+/[0-9a-f]{40}/$", uri)
    for pod in pods.values():
        sig = next(a for a in pod["initContainers"][0]["args"] if a.startswith("--signature-uri="))
        assert sig.split("=", 1)[1] == uri.rstrip("/") + ".sigstore.json"


def test_images_by_digest_and_one_engine_digest_for_both_roles():
    _, pods = roles()
    engines = set()
    for role, pod in pods.items():
        for c in pod["containers"]:
            assert DIGEST.search(c["image"]), f"{role}/{c['name']} is not pinned by digest"
            if c["name"] == "main":
                engines.add(c["image"])
                assert "--load-format=safetensors" in next(e["value"] for e in c["env"] if e["name"] == "VLLM_ADDITIONAL_ARGS")
        for c in pod["initContainers"]:
            assert c["image"].endswith("@sha256:DIGEST") or DIGEST.search(c["image"]), "init image must be a digest"
    assert len(engines) == 1
    lock = yaml.safe_load((ROOT / "compositions" / "b1-operating-target.lock.yaml").read_text())
    assert engines == {lock["images"]["model_server"]}


def test_role_accounts():
    _, pods = roles()
    assert pods["decode"]["serviceAccountName"] == "support-assistant-decode"
    assert pods["prefill"]["serviceAccountName"] == "support-assistant-prefill"
    assert get("ServiceAccount", "support-assistant-prefill")["automountServiceAccountToken"] is False
    for name in ("support-assistant-decode", "support-assistant-prefill"):
        assert "secrets" not in get("ServiceAccount", name)


def test_no_forbidden_vllm_switches():
    text = "\n".join(p.read_text() for p in DIR.glob("*.yaml"))
    for switch in ("VLLM_SERVER_DEV_MODE", "VLLM_ALLOW_RUNTIME_LORA_UPDATING", "trust-remote-code", "trust_remote_code"):
        assert switch not in text


def test_gpu_quota():
    rq = get("ResourceQuota", "gpu")
    assert rq["spec"]["hard"] == {"requests.nvidia.com/gpu": "11"}


def test_lab_overlay_only_adds_the_lab_route():
    lab = [d for d in yaml.safe_load_all((ROOT / "tests/security/lab/lab-overlay.yaml").read_text()) if d]
    cm = next(d for d in lab if d["kind"] == "ConfigMap")
    got = json.loads(cm["data"]["entitlements.json"])
    want = entitlements()
    want["routes"]["/support/lab-recorder/v1/chat/completions"] = "chat-completions"
    assert got == want
    route = next(d for d in lab if d["kind"] == "HTTPRoute")
    assert route["spec"]["rules"][0]["matches"][0]["path"]["value"] in got["routes"]
