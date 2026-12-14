"""Fixtures: disposable keys and a synthetic model tree, generated per test.

No key, token or model file is committed. Every key here is created at test
time in a temporary directory and discarded with it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from artifact_verifier.verify import public_key_sha256

REV = "a56219b8202864dc6d3e565be5ff1eea01f54cb4"
OTHER_REV = "0" * 40


def make_key(dirpath: Path, name: str) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    priv = dirpath / f"{name}.key"
    pub = dirpath / f"{name}.pub"
    priv.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    pub.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    return priv, pub


def make_tree(root: Path) -> Path:
    root.mkdir(parents=True)
    (root / "config.json").write_text('{"architectures": ["SyntheticForCausalLM"]}')
    (root / "tokenizer.json").write_text('{"version": "1.0"}')
    (root / "tokenizer_config.json").write_text('{"chat_template": "{{ messages }}"}')
    (root / "model-00001-of-00002.safetensors").write_bytes(os.urandom(4096))
    (root / "model-00002-of-00002.safetensors").write_bytes(os.urandom(4096))
    return root


def policy_doc(pub: Path, *, kind="model", revision=REV, base=None, source="file:///mirror/model/") -> dict:
    artifact = {"kind": kind, "id": "Qwen/Qwen3.6-27B-FP8", "revision": revision, "source_uri": source}
    if kind == "adapter":
        artifact["id"] = "example-org/support-summarizer-lora"
        artifact["base_model"] = base or {"id": "Qwen/Qwen3.6-27B-FP8", "revision": REV}
    return {
        "schema_version": 1,
        "artifact": artifact,
        "trusted_signers": [{"name": "mirror-test", "public_key_sha256": public_key_sha256(pub.read_bytes())}],
        "required_files": ["config.json", "tokenizer.json", "tokenizer_config.json"] if kind == "model" else [],
        "max_files": 64,
        "max_total_bytes": 1 << 20,
    }


def write_policy(path: Path, doc: dict) -> Path:
    path.write_text(json.dumps(doc))
    return path


@pytest.fixture
def world(tmp_path: Path):
    keys = tmp_path / "keys"
    keys.mkdir()
    trusted_priv, trusted_pub = make_key(keys, "trusted")
    rogue_priv, rogue_pub = make_key(keys, "rogue")
    model = make_tree(tmp_path / "mirror" / "model")
    policy = write_policy(tmp_path / "policy.json", policy_doc(trusted_pub, source=f"file://{model}/"))
    return {
        "tmp": tmp_path,
        "model": model,
        "policy": policy,
        "sig": tmp_path / "mirror" / "model.sigstore.json",
        "trusted": (trusted_priv, trusted_pub),
        "rogue": (rogue_priv, rogue_pub),
    }
