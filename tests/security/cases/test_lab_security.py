"""Spec 5.1 required CPU tests as runnable contract cases (F01, F02, F11, F50).

Skipped unless DI_SEC_LAB=1. Each case writes one evidence record to
DI_SEC_EVIDENCE_DIR (default: results/security/, git-ignored). A case whose
lab input is missing writes SKIPPED with the reason, which the release gate
treats as a hold, never as a pass. Synthetic identities and payloads only.

Lab inputs (all from the environment; see tests/security/README.md):
  gateway      DI_SEC_HOST DI_SEC_ADDRESS DI_SEC_APPS_PORT DI_SEC_BATCH_PORT DI_SEC_CA_FILE
  identities   DI_SEC_TOKEN_HELPDESK DI_SEC_TOKEN_CONTRACT_REVIEW DI_SEC_API_KEY_SUPPORT_OPS
               DI_SEC_TOKEN_EXPIRED DI_SEC_TOKEN_UNKNOWN_TENANT DI_SEC_TOKEN_MISMATCHED
               DI_SEC_TOKEN_WRONG_AUDIENCE
  recorder     DI_SEC_RECORDER_URL DI_SEC_SALT_SHA256_HELPDESK DI_SEC_SALT_SHA256_CONTRACT_REVIEW
               DI_SEC_SALT_SHA256_SUPPORT_OPS
  quota        DI_SEC_QUOTA_HELPDESK_PER_MINUTE (the lab overlay's limit)
  probes       DI_SEC_KUBECTL_CONTEXT DI_SEC_PROBE_PODS DI_SEC_TARGETS
  artifacts    DI_SEC_TAMPERED_POD (namespace/pod started with a tampered model)
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

import pytest
import yaml

from di_security import evidence
from di_security.lab import CHAT_PATH, LAB_PATH, Gateway, Recorder, chat_body, env, marker, probe

pytestmark = [
    pytest.mark.lab,
    pytest.mark.skipif(os.environ.get("DI_SEC_LAB") != "1", reason="CPU-lab case: set DI_SEC_LAB=1 and the lab inputs"),
]

OUT = Path(env("DI_SEC_EVIDENCE_DIR") or evidence.ROOT / "results" / "security")
MATRIX = Path(__file__).resolve().parents[1] / "connectivity-matrix.yaml"
FORGED = {
    "x-llm-d-inference-objective": "support-batch",
    "x-gateway-inference-objective": "support-batch",
    "x-llm-d-inference-fairness-id": "support-ops",
    "x-gateway-inference-fairness-id": "support-ops",
    "x-prefiller-host-port": "10.0.0.1:8000",
    "x-llm-d-model-name-rewrite": "other-model",
}


@pytest.fixture
def gw():
    return Gateway()


def run_case(check_id: str, needs: list[str], body):
    rec = evidence.Record(check_id=check_id)
    missing = [n for n in needs if not env(n)]
    if missing:
        evidence.write(rec.finish("SKIPPED", f"lab input missing: {', '.join(missing)}"), OUT)
        pytest.skip(f"missing {missing}")
    try:
        body(rec)
    except AssertionError:
        raise
    except Exception as exc:  # noqa: BLE001 - any harness error is recorded as ERROR
        evidence.write(rec.finish("ERROR", f"{type(exc).__name__}: {exc}"[:500]), OUT)
        raise
    result = rec.finish()
    evidence.write(result, OUT)
    assert result["status"] == "PASS", [a for a in result["assertions"] if a["status"] != "PASS"]


def bearer(name: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {env(name)}"}


GW = ["DI_SEC_CA_FILE", "DI_SEC_APPS_PORT", "DI_SEC_BATCH_PORT"]


def test_authn_rejects_missing_and_invalid_credentials(gw):
    def body(rec):
        r = gw.request("https", "POST", CHAT_PATH, chat_body())
        rec.check("no-token", "5.1 missing credential", 401, r.status, r.status == 401)
        # A structurally valid JWT with the right issuer, audience and expiry,
        # signed by nobody the gateway trusts, so only the signature is wrong.
        # (Its first version had no audience; Envoy checks the audience before
        # the signature and answered 403 for that reason, F59.)
        claims = {"iss": "https://idp.example.com", "aud": "support-assistant", "tenant": "helpdesk",
                  "objective": "support-chat", "exp": int(time.time()) + 3600}
        fake = ".".join(base64.urlsafe_b64encode(json.dumps(p).encode()).decode().rstrip("=") for p in ({"alg": "RS256", "typ": "JWT"}, claims)) + ".c2ln"
        r = gw.request("https", "POST", CHAT_PATH, chat_body(), {"Authorization": f"Bearer {fake}"})
        rec.check("forged-token", "5.1 invalid credential (untrusted signature)", 401, r.status, r.status == 401)
        # A token the identity provider really signed, for another audience.
        r = gw.request("https", "POST", CHAT_PATH, chat_body(), bearer("DI_SEC_TOKEN_WRONG_AUDIENCE"))
        rec.check("wrong-audience", "5.1 credential issued for another audience", 403, r.status, r.status == 403)
        r = gw.request("https", "POST", CHAT_PATH, chat_body(), bearer("DI_SEC_TOKEN_EXPIRED"))
        rec.check("expired-token", "5.1 expired credential", 401, r.status, r.status == 401)
        r = gw.request("batch", "POST", CHAT_PATH, chat_body(), {"x-api-key": "not-a-key"})
        rec.check("wrong-api-key", "5.1 invalid credential (batch)", 401, r.status, r.status == 401)
        r = gw.request("batch", "POST", CHAT_PATH, chat_body())
        rec.check("no-api-key", "5.1 missing credential (batch)", 401, r.status, r.status == 401)

    run_case("security-authn-credentials", GW + ["DI_SEC_TOKEN_EXPIRED", "DI_SEC_TOKEN_WRONG_AUDIENCE"], body)


def test_valid_identity_per_tenant(gw):
    def body(rec):
        for tenant, listener, headers in (
            ("helpdesk", "https", bearer("DI_SEC_TOKEN_HELPDESK")),
            ("contract-review", "https", bearer("DI_SEC_TOKEN_CONTRACT_REVIEW")),
            ("support-ops", "batch", {"x-api-key": env("DI_SEC_API_KEY_SUPPORT_OPS")}),
        ):
            r = gw.request(listener, "POST", CHAT_PATH, chat_body(), headers)
            rec.check(f"{tenant}-served", "5.1 valid identities for each tenant", 200, r.status, r.status == 200)

    run_case("security-tenant-valid-identities", GW + ["DI_SEC_TOKEN_HELPDESK", "DI_SEC_TOKEN_CONTRACT_REVIEW", "DI_SEC_API_KEY_SUPPORT_OPS"], body)


def test_identity_denials(gw):
    def body(rec):
        r = gw.request("https", "POST", CHAT_PATH, chat_body(), bearer("DI_SEC_TOKEN_UNKNOWN_TENANT"))
        rec.check("unknown-tenant", "5.1 unknown identity", 403, r.status, r.status == 403)
        r = gw.request("https", "POST", CHAT_PATH, chat_body(), bearer("DI_SEC_TOKEN_MISMATCHED"))
        rec.check("tenant-objective-mismatch", "5.1 entitlement: objective of another tenant", 403, r.status, r.status == 403)
        r = gw.request("https", "POST", CHAT_PATH, chat_body(model="support-assistant-ref-bf16"), bearer("DI_SEC_TOKEN_HELPDESK"))
        rec.check("model-denied", "5.1 model/adapter entitlement denial", 403, r.status, r.status == 403)
        r = gw.request("https", "POST", CHAT_PATH, chat_body(model="support-assistant-summarizer-v2"), bearer("DI_SEC_TOKEN_HELPDESK"))
        rec.check("adapter-denied", "5.1 model/adapter entitlement denial", 403, r.status, r.status == 403)

    run_case("security-identity-entitlement-denials", GW + ["DI_SEC_TOKEN_UNKNOWN_TENANT", "DI_SEC_TOKEN_MISMATCHED", "DI_SEC_TOKEN_HELPDESK"], body)


def test_malformed_and_oversized(gw):
    def body(rec):
        h = bearer("DI_SEC_TOKEN_HELPDESK")
        for name, payload in (("not-json", b'{"model":'), ("array", b"[]"), ("duplicate-model", b'{"model":"support-assistant","model":"x","messages":[1]}')):
            r = gw.request("https", "POST", CHAT_PATH, payload, h)
            rec.check(name, "5.1 malformed request", 400, r.status, r.status == 400)
        big = chat_body(padding="x" * (5 << 20))  # above the 4 MiB processor limit
        r = gw.request("https", "POST", CHAT_PATH, big, h)
        rec.check("oversized", "5.1 oversized request", 413, r.status, r.status == 413)

    run_case("security-malformed-oversized", GW + ["DI_SEC_TOKEN_HELPDESK"], body)


def test_route_allowlist(gw):
    def body(rec):
        h = bearer("DI_SEC_TOKEN_HELPDESK")
        for name, method, path, want in (
            ("tokenize", "POST", "/support/support-assistant/tokenize", 404),
            ("suffix", "POST", CHAT_PATH + "/render", 404),
            ("encoded-slash", "POST", "/support/support-assistant/v1/chat%2Fcompletions", 400),
            ("get", "GET", CHAT_PATH, 404),
            ("metrics", "GET", "/support/support-assistant/metrics", 404),
            ("root", "GET", "/", 404),
        ):
            r = gw.request("https", method, path, chat_body() if method == "POST" else None, h)
            rec.check(name, "5.1 denied routes/methods", want, r.status, r.status == want)
        r = gw.request("batch", "GET", CHAT_PATH, None, {"x-api-key": env("DI_SEC_API_KEY_SUPPORT_OPS")})
        rec.check("batch-get", "5.1 denied methods on the second listener", 404, r.status, r.status == 404)

    run_case("security-route-allowlist", GW + ["DI_SEC_TOKEN_HELPDESK", "DI_SEC_API_KEY_SUPPORT_OPS"], body)


def test_rewritten_body_and_headers_at_backend(gw):
    """Through the lab route to the request recorder: what reaches the backend."""

    def body(rec):
        rc = Recorder()
        mark = marker()
        payload = chat_body(cache_salt="attacker-chosen", kv_transfer_params={"remote_host": "10.0.0.1"})
        r = gw.request("https", "POST", LAB_PATH, payload, {**bearer("DI_SEC_TOKEN_HELPDESK"), **FORGED, "x-di-test-id": mark})
        rec.check("served", "5.1 correct rewritten body at backend", 200, r.status, r.status == 200)
        records = rc.records(mark)
        rec.check("one-record", "exactly one request reached the backend", 1, len(records), len(records) == 1)
        if len(records) != 1:
            return
        got = records[0]
        headers = {}
        for h in got["headers"]:
            headers.setdefault(h["name"], []).append(h.get("value"))
        rec.check("no-kv-fields", "kv_transfer_params removed", False, got["kv_transfer_params_present"], not got["kv_transfer_params_present"])
        want_salt = env("DI_SEC_SALT_SHA256_HELPDESK")
        rec.check("tenant-salt", "cache_salt is the tenant's", want_salt, got["cache_salt_sha256"], got["cache_salt_sha256"] == want_salt)
        rec.check("client-salt-gone", "client cache_salt not forwarded", "not sha256(attacker-chosen)", got["cache_salt_sha256"], got["cache_salt_sha256"] != hashlib.sha256(b"attacker-chosen").hexdigest())
        rec.check("fairness", "fairness ID from identity", ["helpdesk"], headers.get("x-llm-d-inference-fairness-id"), headers.get("x-llm-d-inference-fairness-id") == ["helpdesk"])
        rec.check("objective", "objective from identity", ["support-chat"], headers.get("x-llm-d-inference-objective"), headers.get("x-llm-d-inference-objective") == ["support-chat"])
        for name in ("x-gateway-inference-objective", "x-gateway-inference-fairness-id", "x-prefiller-host-port", "x-llm-d-model-name-rewrite"):
            rec.check(f"stripped-{name}", "spoofed header removed", None, headers.get(name), name not in headers)
        rec.check("path", "full-path rewrite", "/v1/chat/completions", got["path"], got["path"] == "/v1/chat/completions")

    rec_needs = GW + ["DI_SEC_TOKEN_HELPDESK", "DI_SEC_RECORDER_URL", "DI_SEC_SALT_SHA256_HELPDESK"]
    run_case("security-body-rewrite-reaches-backend", rec_needs, body)


def test_quota_is_per_tenant(gw):
    def body(rec):
        limit = int(env("DI_SEC_QUOTA_HELPDESK_PER_MINUTE"))
        h = bearer("DI_SEC_TOKEN_HELPDESK")
        codes = [gw.request("https", "POST", CHAT_PATH, chat_body(), h).status for _ in range(limit + 3)]
        rec.check("helpdesk-limited", "5.1 quota: own tenant gets 429 above its limit", 429, codes[-1], codes[-1] == 429)
        other = gw.request("https", "POST", CHAT_PATH, chat_body(), bearer("DI_SEC_TOKEN_CONTRACT_REVIEW")).status
        rec.check("other-tenant-unaffected", "5.1 quota is not shared across tenants", 200, other, other == 200)

    run_case("security-quota-per-tenant", GW + ["DI_SEC_QUOTA_HELPDESK_PER_MINUTE", "DI_SEC_TOKEN_HELPDESK", "DI_SEC_TOKEN_CONTRACT_REVIEW"], body)


# The gateway-dependency faults (processor unavailable, timeout, malformed
# response; rate limit store outage) are failure exercises owned by
# operations/failure-contract.yaml (tenant-processor-unavailable,
# tenant-processor-timeout, tenant-processor-malformed, rate-limiter-unavailable).
# They are not duplicated here: one owner per ID. security/tenant-salt's
# fault-processor is the injection tool those exercises can use.


def test_network_policy_probes():
    def body(rec):
        m = yaml.safe_load(MATRIX.read_text())
        ran = 0
        for kind, want in (("positive", True), ("negative", False)):
            for p in m["lab_probes"][kind]:
                got = probe(p["from"], p["to"], p["port"])
                if got is None:
                    continue
                ran += 1
                rec.check(f"{p['from']}->{p['to']}:{p['port']}", f"5.1 {kind} policy connection", want, got, got == want)
        rec.check("probes-ran", "every probe configured", len(m["lab_probes"]["positive"]) + len(m["lab_probes"]["negative"]), ran, ran == len(m["lab_probes"]["positive"]) + len(m["lab_probes"]["negative"]))

    run_case("security-network-policy-probes", ["DI_SEC_KUBECTL_CONTEXT", "DI_SEC_PROBE_PODS", "DI_SEC_TARGETS"], body)


def test_tampered_artifact_blocks_engine():
    def body(rec):
        ns, pod = env("DI_SEC_TAMPERED_POD").split("/", 1)
        out = subprocess.run(
            ["kubectl", "--context", env("DI_SEC_KUBECTL_CONTEXT"), "get", "pod", "-n", ns, pod, "-o", "json"],
            capture_output=True, text=True, check=True, timeout=30,
        )
        status = json.loads(out.stdout)["status"]
        init = {s["name"]: s for s in status.get("initContainerStatuses", [])}
        state = init.get("fetch-and-verify", {})
        terminated = (state.get("state", {}).get("terminated") or state.get("lastState", {}).get("terminated") or {})
        rec.check("verifier-refused", "5.2 init failure", 1, terminated.get("exitCode"), terminated.get("exitCode") == 1)
        main_started = any(s.get("started") for s in status.get("containerStatuses", []) if s["name"] == "main")
        rec.check("engine-not-started", "5.2 init failure blocks readiness", False, main_started, not main_started)

    run_case("security-artifact-tamper-blocks-start", ["DI_SEC_KUBECTL_CONTEXT", "DI_SEC_TAMPERED_POD"], body)
