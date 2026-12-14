"""Spec 5.2 tests: valid, altered file, missing or wrong signature, unauthorized
signer, wrong revision, wrong base model, mutation after verification, plus the
file-set, path and format rules the policy adds."""

from __future__ import annotations

import base64
import json
import os
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import model_signing
import pytest
from conftest import OTHER_REV, REV, make_tree, policy_doc, write_policy

from artifact_verifier.cli import main
from artifact_verifier.fetch import FetchError, fetch_tree
from artifact_verifier.policy import PolicyError, load_policy, parse_policy
from artifact_verifier.verify import VerificationError, check_receipt, verify_tree


def sign(world, key="trusted", policy=None, model=None):
    priv, _ = world[key]
    rc = main(
        [
            "prepare-and-sign",
            "--policy",
            str(policy or world["policy"]),
            "--model-dir",
            str(model or world["model"]),
            "--private-key",
            str(priv),
            "--signature",
            str(world["sig"]),
        ]
    )
    assert rc == 0


def verify(world, pub=None, policy=None, model=None):
    return verify_tree(
        load_policy(policy or world["policy"]), model or world["model"], world["sig"], [pub or world["trusted"][1]]
    )


def refused(world, match, **kw):
    with pytest.raises(VerificationError) as exc:
        verify(world, **kw)
    assert any(match in p for p in exc.value.problems), exc.value.problems


# ---- the required cases ------------------------------------------------------


def test_valid_signed_artifact(world):
    sign(world)
    receipt = verify(world)
    assert receipt.signer == "mirror-test"
    assert receipt.artifact["revision"] == REV
    assert set(receipt.files) == {p.name for p in world["model"].iterdir()}
    assert len(receipt.manifest_sha256) == 64


def test_altered_file(world):
    sign(world)
    (world["model"] / "model-00001-of-00002.safetensors").write_bytes(os.urandom(4096))
    refused(world, "signature not valid")


def test_missing_signature(world):
    refused(world, "signature missing")


def test_corrupted_signature(world):
    sign(world)
    bundle = json.loads(world["sig"].read_text())
    sig = bytearray(base64.b64decode(bundle["dsseEnvelope"]["signatures"][0]["sig"]))
    sig[-1] ^= 0x01
    bundle["dsseEnvelope"]["signatures"][0]["sig"] = base64.b64encode(bytes(sig)).decode()
    world["sig"].write_text(json.dumps(bundle))
    refused(world, "signature not valid")


def test_rewritten_payload_with_valid_hashes_is_refused(world):
    """An attacker who edits the statement (here: drops a file) breaks the DSSE signature."""
    sign(world)
    bundle = json.loads(world["sig"].read_text())
    payload = json.loads(base64.b64decode(bundle["dsseEnvelope"]["payload"]))
    payload["predicate"]["resources"] = payload["predicate"]["resources"][:-1]
    bundle["dsseEnvelope"]["payload"] = base64.b64encode(json.dumps(payload).encode()).decode()
    world["sig"].write_text(json.dumps(bundle))
    refused(world, "signature not valid")


def test_unauthorized_signer_key_is_not_even_tried(world):
    sign(world, key="rogue")
    refused(world, "not a trusted signer", pub=world["rogue"][1])


def test_signature_by_unauthorized_signer_fails_with_trusted_key(world):
    sign(world, key="rogue")
    refused(world, "signature not valid")


def test_wrong_revision(world):
    # Signed as another commit; the deploy policy pins REV.
    other = write_policy(
        world["tmp"] / "other.json", policy_doc(world["trusted"][1], revision=OTHER_REV, source=f"file://{world['model']}/")
    )
    sign(world, policy=other)
    refused(world, "revision does not match")


def test_wrong_source_uri(world):
    other = write_policy(world["tmp"] / "other.json", policy_doc(world["trusted"][1], source="gs://elsewhere/model/"))
    sign(world, policy=other)
    refused(world, "source_uri does not match")


def test_adapter_base_model_binding(world):
    adapter = world["tmp"] / "adapter"
    adapter.mkdir()
    (adapter / "adapter_config.json").write_text("{}")
    (adapter / "adapter_model.safetensors").write_bytes(os.urandom(512))
    good = write_policy(world["tmp"] / "adapter.json", policy_doc(world["trusted"][1], kind="adapter"))
    sign(world, policy=good, model=adapter)
    verify(world, policy=good, model=adapter)

    other_base = write_policy(
        world["tmp"] / "adapter-other-base.json",
        policy_doc(world["trusted"][1], kind="adapter", base={"id": "Qwen/Qwen3.6-27B-FP8", "revision": OTHER_REV}),
    )
    refused(world, "base_model does not match", policy=other_base, model=adapter)


def test_mutation_after_verification(world, tmp_path):
    sign(world)
    receipt = verify(world).to_json()
    check_receipt(receipt, world["model"])  # unchanged passes
    target = world["model"] / "tokenizer_config.json"
    target.write_text('{"chat_template": "changed"}')
    with pytest.raises(VerificationError, match="changed after verification"):
        check_receipt(receipt, world["model"])
    (world["model"] / "new.safetensors").write_bytes(b"x")
    with pytest.raises(VerificationError, match="file set changed"):
        check_receipt(receipt, world["model"])


# ---- policy rules beyond model-signing -------------------------------------


def test_unsigned_dotfile_is_refused_although_model_signing_ignores_it(world):
    sign(world)
    (world["model"] / ".gitattributes").write_text("* filter=lfs\n")
    # model-signing alone accepts the tree: .gitattributes is in its default ignore list.
    model_signing.verifying.Config().use_elliptic_key_verifier(public_key=world["trusted"][1]).verify(
        world["model"], world["sig"]
    )
    refused(world, "unsafe path")


def test_pickle_weights_refused_even_when_signed(world):
    (world["model"] / "pytorch_model.bin").write_bytes(b"\x80\x04pickle")
    sign(world)
    refused(world, "forbidden file type")


def test_symlink_refused(world):
    sign(world)
    os.symlink("/etc/hosts", world["model"] / "hosts")
    refused(world, "symlink not allowed")


def test_missing_required_file(world):
    (world["model"] / "tokenizer.json").unlink()
    sign(world)
    refused(world, "required file missing: tokenizer.json")


def test_signature_inside_tree_refused(world):
    sign(world)
    inside = world["model"] / "model.sig"
    world["sig"].rename(inside)
    world["sig"] = inside
    refused(world, "outside the model tree")


def test_policy_validation():
    with pytest.raises(PolicyError, match="full 40-character commit"):
        parse_policy(
            {
                "schema_version": 1,
                "artifact": {"kind": "model", "id": "a/b", "revision": "main", "source_uri": "gs://x/y/"},
                "trusted_signers": [{"name": "k", "public_key_sha256": "0" * 64}],
                "required_files": [],
                "max_files": 1,
                "max_total_bytes": 1,
            }
        )
    with pytest.raises(PolicyError, match="adapter needs base_model"):
        parse_policy(
            {
                "schema_version": 1,
                "artifact": {"kind": "adapter", "id": "a/b", "revision": REV, "source_uri": "gs://x/y/"},
                "trusted_signers": [{"name": "k", "public_key_sha256": "0" * 64}],
                "required_files": [],
                "max_files": 1,
                "max_total_bytes": 1,
            }
        )


# ---- the init-container flow -------------------------------------------------


def fetch_args(world, root: Path):
    return [
        "fetch-and-verify",
        "--policy",
        str(world["policy"]),
        "--volume-root",
        str(root),
        "--signature-uri",
        f"file://{world['sig']}",
        "--public-key",
        str(world["trusted"][1]),
        "--receipt",
        str(root / "receipt.json"),
    ]


def test_fetch_and_verify_moves_seals_and_reverifies_on_restart(world, capsys):
    sign(world)
    root = world["tmp"] / "volume"
    root.mkdir()
    assert main(fetch_args(world, root)) == 0
    dest = root / "model"
    assert {p.name for p in dest.iterdir()} == {p.name for p in world["model"].iterdir()}
    for p in [dest, *dest.iterdir()]:
        assert not os.stat(p).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH), p
    receipt = json.loads((root / "receipt.json").read_text())
    check_receipt(receipt, dest)
    # A container restart re-runs the init container against the kept emptyDir.
    assert main(fetch_args(world, root)) == 0
    assert '"reused": true' in capsys.readouterr().out


def test_fetch_and_verify_refuses_tampered_source_and_leaves_no_tree(world):
    sign(world)
    (world["model"] / "config.json").write_text('{"architectures": ["Evil"]}')
    root = world["tmp"] / "volume"
    root.mkdir()
    assert main(fetch_args(world, root)) == 1
    assert not (root / "model").exists()
    assert not (root / "receipt.json").exists()


def test_fetch_and_verify_refuses_mutated_tree_after_restart(world):
    sign(world)
    root = world["tmp"] / "volume"
    root.mkdir()
    assert main(fetch_args(world, root)) == 0
    target = root / "model" / "config.json"
    os.chmod(root / "model", 0o755)
    os.chmod(target, 0o644)
    target.write_text('{"architectures": ["Evil"]}')
    assert main(fetch_args(world, root)) == 1


def test_policy_error_exit_code(world, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text('{"schema_version": 2}')
    args = fetch_args(world, tmp_path)
    args[2] = str(bad)
    assert main(args) == 2


# ---- gs:// downloader against a local fake of the JSON API ------------------


class FakeGCS(BaseHTTPRequestHandler):
    objects: dict[str, bytes] = {}

    def log_message(self, *args):  # silence
        pass

    def do_GET(self):  # noqa: N802
        if self.headers.get("Authorization") != "Bearer test-token":
            self.send_response(401)
            self.end_headers()
            return
        url = urlparse(self.path)
        parts = url.path.split("/o")
        if url.path.endswith("/o"):
            prefix = parse_qs(url.query)["prefix"][0]
            body = json.dumps({"items": [{"name": n} for n in self.objects if n.startswith(prefix)]}).encode()
        else:
            name = unquote(parts[1].lstrip("/"))
            body = self.objects.get(name)
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def fake_gcs():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGCS)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/storage/v1"
    server.shutdown()


def test_gcs_download_and_traversal_refusal(fake_gcs, tmp_path):
    FakeGCS.objects = {"m/rev/config.json": b"{}", "m/rev/sub/w.safetensors": b"w"}
    staging = tmp_path / "s1"
    fetch_tree("gs://bucket/m/rev/", staging, 1 << 20, gcs_api=fake_gcs, token="test-token")
    assert (staging / "config.json").read_bytes() == b"{}"
    assert (staging / "sub" / "w.safetensors").read_bytes() == b"w"

    FakeGCS.objects = {"m/rev/../../etc/passwd": b"x"}
    with pytest.raises(FetchError, match="unsafe object name"):
        fetch_tree("gs://bucket/m/rev/", tmp_path / "s2", 1 << 20, gcs_api=fake_gcs, token="test-token")

    FakeGCS.objects = {"m/rev/big.safetensors": b"x" * 100}
    with pytest.raises(FetchError, match="size limit"):
        fetch_tree("gs://bucket/m/rev/", tmp_path / "s3", 10, gcs_api=fake_gcs, token="test-token")


def test_shipped_example_policy_parses():
    example = Path(__file__).parent.parent / "examples" / "qwen3.6-27b-fp8.policy.json"
    doc = json.loads(example.read_text())
    with pytest.raises(PolicyError, match="public_key_sha256"):
        # The example carries a placeholder fingerprint on purpose: it must be
        # replaced with the real mirror key's before it can be used.
        parse_policy(doc)
    doc["trusted_signers"][0]["public_key_sha256"] = "0" * 64
    assert parse_policy(doc).artifact.revision == REV


def test_make_tree_helper_is_deterministic_in_shape(tmp_path):
    t = make_tree(tmp_path / "t")
    assert sorted(p.name for p in t.iterdir())[0] == "config.json"
