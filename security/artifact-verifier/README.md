# artifact-verifier: download, verify, then start the engine

Part 9, Step 8, and Part 12, Step 2, ask that the model the engine loads is the signed, pinned one. KServe v0.21.0 has no verification hook, and its storage-initializer runs after any init container in the template. This package is the replacement: an init container that downloads, verifies and seals the model tree before vLLM starts, in both roles.

## What it checks

`di-artifact-verifier fetch-and-verify` (the init container) and `verify` (a local tree) refuse unless all of these hold:

1. The signature is a regular file outside the model tree.
2. The tree holds only regular files with safe, visible relative paths: no symlinks, no special files, no dot-files. It has every required file (model config and tokenizer files), at least one `.safetensors` file, nothing with a pickle or code suffix (`.bin`, `.pt`, `.pth`, `.pkl`, `.pickle`, `.ckpt`, `.py`, `.so`, `.sh`), and stays within the policy's file and byte limits.
3. Every public key offered is a trusted signer of the policy, pinned by the SHA-256 of its SubjectPublicKeyInfo. An unknown key is refused before it is tried.
4. `model_signing` 1.1.1 verifies the Sigstore bundle with a trusted key and every file hash.
5. The files on disk are exactly the files the signed statement lists. model-signing reads its ignore list from the signature itself and ignores `.git*` files by default; this check closes that gap (`test_unsigned_dotfile_is_refused_although_model_signing_ignores_it`).
6. The signed `provenance.json` inside the tree matches the policy: upstream ID, full 40-character commit, source URI and, for an adapter, the base model and its commit. model-signing names only the directory in its statement, so this file is the revision binding.

`fetch-and-verify` then renames the verified staging tree into place on the same volume, re-hashes it against the receipt, removes write permission, and writes `receipt.json` (signer, signature digest, per-file digests, manifest digest). On a pod restart it re-verifies the kept tree in full. Any refusal exits 1, so the engine never starts. The main container mounts the tree read-only.

Sources: `file://` (tests, mounted mirrors) and `gs://` through the Cloud Storage JSON API with a Workload Identity token from the metadata server (standard library; tested only against a local fake of the two API calls, unverified against Cloud Storage). The downloader is not trusted for integrity, only to keep object names inside the staging directory.

## Rendered order in KServe

[kserve-render/](kserve-render/) runs KServe v0.21.0's own merge and `attachModelArtifacts` on [manifests/09-security/90-support-assistant-hardened.yaml](../../manifests/09-security/90-support-assistant-hardened.yaml). With `storageInitializer.enabled: false`, no role gets a storage-initializer and `fetch-and-verify` is the only writer of the model volume; with the initializer left on, KServe appends it after `fetch-and-verify` in both roles. Both tests pass at KServe `d1482554`.

## Signing (mirror pipeline)

`prepare-and-sign` writes `provenance.json` from a policy and signs the tree with an elliptic-curve private key. Keys are never committed: the tests generate disposable keys, and production keys belong to the mirror pipeline's key management. `fingerprint` prints the value a policy pins. [examples/qwen3.6-27b-fp8.policy.json](examples/qwen3.6-27b-fp8.policy.json) is the B1 model's policy with a placeholder fingerprint that the loader refuses until replaced; its required file list is unverified against the repository at that commit.

## Test

```bash
# shellcheck disable=SC2164 # '|| exit' would close an interactive shell
cd security/artifact-verifier
uv sync --frozen
uv run pytest -q
```

Pins: Python 3.12, `model-signing` 1.1.1, `cryptography` 51.0.1, `certifi` 2026.11.20 and `pyopenssl` 26.5.1 (model-signing 1.1.1 imports both without declaring them; with sigstore 4.6.0 the import fails without them), `pytest` 9.2.0, `hatchling` 1.33.0; the rest in `uv.lock`. [Dockerfile](Dockerfile) bases: `python:3.12.16-slim-bookworm` and `ghcr.io/astral-sh/uv:0.9.16`, by digest; the image has not been built.

Validation status: static-validated, 24 tests (valid, altered file, missing, corrupted and rewritten signatures, unauthorized signer, wrong revision, wrong source, wrong base model, mutation after verification, unsigned dot-file, pickle file, symlink, missing required file, signature inside the tree, the init-container flow including restart and tampered source, the `gs://` downloader against a local fake). On the CPU lab on 15 December 2026 it ran as the init container of two pods: the signed tree verified and the main container started, and a copy tampered after signing exited 1 while the main container never started. Not run on a GPU; whether vLLM loads exactly the verified bytes is not observable here. Cost: none. Cleanup: delete `.venv`.
