#!/usr/bin/env bash
# Build the lab's model mirror for the artifact case: a small model tree signed
# with the verifier's own CLI, and a copy with one byte appended after signing.
# Both trees are checked locally before setup.sh copies them onto the kind nodes.
#
# Usage: tests/security/lab/make_model.sh OUT   (OUT holds model-signing.key from make_inputs.py)
# Writes OUT/mirror/{policy.json,good/,tampered/} and OUT/model-signing.pub.
# Form: composed for DI-OPERATE-01.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
OUT="$(cd "${1:?usage: make_model.sh OUT}" && pwd)"
M="${OUT}/mirror"
verifier() { uv run --quiet --project "${ROOT}/security/artifact-verifier" di-artifact-verifier "$@"; }

rm -rf "${M}"
mkdir -p "${M}/good/tiny-model"
(
  cd "${M}/good/tiny-model"
  printf '{"architectures":["LabTiny"],"model_type":"lab-tiny"}' > config.json
  printf '{"version":"1.0","model":{"type":"BPE","vocab":{}}}' > tokenizer.json
  printf '{"model_max_length":16}' > tokenizer_config.json
  printf '{"max_new_tokens":1}' > generation_config.json
  head -c 4096 /dev/urandom > model.safetensors
)
uv run --quiet --no-project --python 3.12 --with cryptography==51.0.1 python -c '
import sys
from cryptography.hazmat.primitives import serialization as s
key = s.load_pem_private_key(open(sys.argv[1], "rb").read(), None)
open(sys.argv[2], "wb").write(key.public_key().public_bytes(s.Encoding.PEM, s.PublicFormat.SubjectPublicKeyInfo))
' "${OUT}/model-signing.key" "${OUT}/model-signing.pub"
FP="$(verifier fingerprint --public-key "${OUT}/model-signing.pub" | tail -1)"
[ "${#FP}" -eq 64 ] || { echo "unexpected fingerprint output" >&2; exit 1; }
python3 - "${FP}" "${M}/policy.json" <<'PY'
import json, secrets, sys
json.dump({
    "schema_version": 1,
    "artifact": {"kind": "model", "id": "di-lab/tiny-model", "revision": secrets.token_hex(20),
                 "source_uri": "file:///mirror/tiny-model/", "base_model": None},
    "trusted_signers": [{"name": "lab-mirror", "public_key_sha256": sys.argv[1]}],
    "required_files": ["config.json", "tokenizer.json", "tokenizer_config.json", "generation_config.json"],
    "required_suffixes": [".safetensors"],
    "max_files": 16,
    "max_total_bytes": 10000000,
}, open(sys.argv[2], "w"), indent=1)
PY
verifier prepare-and-sign --policy "${M}/policy.json" --model-dir "${M}/good/tiny-model" \
  --private-key "${OUT}/model-signing.key" --signature "${M}/good/tiny-model.sigstore.json" >/dev/null
cp -R "${M}/good" "${M}/tampered"
printf 'x' >> "${M}/tampered/tiny-model/model.safetensors"

verifier verify --policy "${M}/policy.json" --model-dir "${M}/good/tiny-model" --signature "${M}/good/tiny-model.sigstore.json" \
  --public-key "${OUT}/model-signing.pub" >/dev/null || { echo "the signed tree does not verify" >&2; exit 1; }
if verifier verify --policy "${M}/policy.json" --model-dir "${M}/tampered/tiny-model" --signature "${M}/tampered/tiny-model.sigstore.json" \
  --public-key "${OUT}/model-signing.pub" >/dev/null 2>&1; then
  echo "the tampered tree verifies; refusing to continue" >&2; exit 1
fi
echo "lab model signed; the tampered copy is refused locally"
