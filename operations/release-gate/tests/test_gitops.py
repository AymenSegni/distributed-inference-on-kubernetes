"""manifests/12-gitops: waves follow Part 5's install order, every layer
Application is guarded the same way, and the Application health check that
app-of-apps waves need is restored (Argo CD v3.6.6 health.md)."""

from __future__ import annotations

from pathlib import Path

import yaml
from conftest import ROOT

DIR = ROOT / "manifests" / "12-gitops"
ORDER = ["cert-manager", "api-crds", "gateway", "lws", "kserve", "kserve-presets", "platform", "edge", "support"]

ARGO_DOC_SNIPPET = """hs = {}
hs.status = "Progressing"
hs.message = ""
if obj.status ~= nil then
  if obj.status.health ~= nil then
    hs.status = obj.status.health.status
    if obj.status.health.message ~= nil then
      hs.message = obj.status.health.message
    end
  end
end
return hs
"""


def docs(path: Path):
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def apps():
    return [d for p in sorted((DIR / "apps").glob("*.yaml")) for d in docs(p)]


def test_waves_follow_install_order():
    waves = {a["metadata"]["name"]: int(a["metadata"]["annotations"]["argocd.argoproj.io/sync-wave"]) for a in apps()}
    assert sorted(waves, key=waves.get) == ORDER
    assert len(set(waves.values())) == len(ORDER)


def test_every_layer_is_guarded_alike():
    project = docs(DIR / "01-appproject.yaml")[0]
    for a in apps():
        spec = a["spec"]
        assert spec["project"] == project["metadata"]["name"]
        assert spec["source"]["repoURL"] in project["spec"]["sourceRepos"]
        assert any(d["namespace"] == spec["destination"]["namespace"] for d in project["spec"]["destinations"])
        auto = spec["syncPolicy"]["automated"]
        assert auto["prune"] is False and auto["selfHeal"] is True
        assert "ServerSideApply=true" in spec["syncPolicy"]["syncOptions"]
        assert "finalizers" not in a["metadata"], "deleting an Application must not cascade into the layer"


def test_health_customizations():
    cm = docs(DIR / "00-argocd-cm-health.yaml")[0]
    assert cm["data"]["resource.customizations.health.argoproj.io_Application"] == ARGO_DOC_SNIPPET
    assert 'c.type == "Ready"' in cm["data"]["resource.customizations.health.serving.kserve.io_LLMInferenceService"]


def test_root_is_bootstrapped_not_managed():
    root = docs(DIR / "02-root-application.yaml")[0]
    assert root["spec"]["source"]["path"] == "gitops/apps"
    assert all(a["metadata"]["name"] != root["metadata"]["name"] for a in apps())


def test_historical_baseline_untouched():
    # The B0 manifests stay as published; GitOps manages B1 layers only.
    text = "\n".join(p.read_text() for p in DIR.rglob("*.yaml"))
    for path in ("manifests/05-baseline", "manifests/06-routing-cache", "manifests/07-disaggregation-autoscaling"):
        assert path not in text
