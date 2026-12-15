"""Command line for the artifact verifier.

Exit codes: 0 verified, 1 refused (verification or download failed), 2 usage
or policy error. An init container that exits non-zero keeps the pod's main
container from starting, so any refusal blocks the engine.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import sys
from pathlib import Path

from .fetch import FetchError, fetch_file, fetch_tree
from .policy import PROVENANCE_FILE, PolicyError, load_policy, provenance_for
from .verify import VerificationError, check_receipt, public_key_sha256, seal, verify_tree, write_json_atomic

MAX_SIGNATURE_BYTES = 1 << 20


def _emit(result: str, **extra) -> None:
    print(json.dumps({"result": result, **extra}, sort_keys=True))


def _force_remove(path: Path) -> None:
    def onexc(func, p, _exc):
        os.chmod(p, stat.S_IRWXU)
        func(p)

    for dirpath, _dirs, _files in os.walk(path):
        os.chmod(dirpath, stat.S_IRWXU)
    shutil.rmtree(path, onexc=onexc)


def cmd_verify(args) -> int:
    policy = load_policy(args.policy)
    receipt = verify_tree(policy, args.model_dir, args.signature, args.public_key)
    if args.receipt:
        write_json_atomic(args.receipt, receipt.to_json())
    _emit("verified", manifest_sha256=receipt.manifest_sha256, signer=receipt.signer)
    return 0


def cmd_fetch_and_verify(args) -> int:
    policy = load_policy(args.policy)
    root = Path(args.volume_root)
    dest = root / args.dest_name
    staging = root / ".incoming"
    signature = root / ".signature.sigstore.json"
    receipt_path = Path(args.receipt)
    for leftover in (staging,):
        if leftover.exists():
            _force_remove(leftover)
    if signature.exists():
        signature.unlink()
    fetch_file(args.signature_uri, signature, MAX_SIGNATURE_BYTES)

    if dest.exists():
        # A restarted pod keeps its emptyDir: verify what is there in full,
        # never trust an earlier receipt alone.
        receipt = verify_tree(policy, dest, signature, args.public_key)
        write_json_atomic(receipt_path, receipt.to_json())
        _emit("verified", reused=True, manifest_sha256=receipt.manifest_sha256, signer=receipt.signer)
        return 0

    fetch_tree(policy.artifact.source_uri, staging, policy.max_total_bytes)
    receipt = verify_tree(policy, staging, signature, args.public_key)
    os.rename(staging, dest)  # same filesystem: atomic, the verified bytes move as they are
    check_receipt(receipt.to_json(), dest)
    seal(dest)
    write_json_atomic(receipt_path, receipt.to_json())
    _emit("verified", reused=False, manifest_sha256=receipt.manifest_sha256, signer=receipt.signer)
    return 0


def cmd_check_receipt(args) -> int:
    receipt = json.loads(Path(args.receipt).read_text(encoding="utf-8"))
    check_receipt(receipt, args.model_dir)
    _emit("unchanged", manifest_sha256=receipt.get("manifest_sha256"))
    return 0


def cmd_prepare_and_sign(args) -> int:
    """For the mirror pipeline: write provenance.json, then sign the tree."""
    import model_signing

    policy = load_policy(args.policy)
    model_dir = Path(args.model_dir)
    (model_dir / PROVENANCE_FILE).write_text(json.dumps(provenance_for(policy.artifact), indent=2, sort_keys=True) + "\n")
    model_signing.signing.Config().use_elliptic_key_signer(private_key=args.private_key).sign(model_dir, args.signature)
    _emit("signed", signature=str(args.signature))
    return 0


def cmd_fingerprint(args) -> int:
    print(public_key_sha256(Path(args.public_key).read_bytes()))
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="di-artifact-verifier", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("verify", help="verify a local tree")
    v.add_argument("--policy", type=Path, required=True)
    v.add_argument("--model-dir", type=Path, required=True)
    v.add_argument("--signature", type=Path, required=True)
    v.add_argument("--public-key", type=Path, action="append", required=True)
    v.add_argument("--receipt", type=Path)
    v.set_defaults(func=cmd_verify)

    f = sub.add_parser("fetch-and-verify", help="download, verify, move into place, seal (init container)")
    f.add_argument("--policy", type=Path, required=True)
    f.add_argument("--volume-root", type=Path, required=True)
    f.add_argument("--dest-name", default="model")
    f.add_argument("--signature-uri", required=True)
    f.add_argument("--public-key", type=Path, action="append", required=True)
    f.add_argument("--receipt", type=Path, required=True)
    f.set_defaults(func=cmd_fetch_and_verify)

    c = sub.add_parser("check-receipt", help="re-hash a tree against a receipt")
    c.add_argument("--receipt", type=Path, required=True)
    c.add_argument("--model-dir", type=Path, required=True)
    c.set_defaults(func=cmd_check_receipt)

    s = sub.add_parser("prepare-and-sign", help="mirror pipeline: add provenance.json and sign")
    s.add_argument("--policy", type=Path, required=True)
    s.add_argument("--model-dir", type=Path, required=True)
    s.add_argument("--private-key", type=Path, required=True)
    s.add_argument("--signature", type=Path, required=True)
    s.set_defaults(func=cmd_prepare_and_sign)

    k = sub.add_parser("fingerprint", help="print the SPKI SHA-256 a policy pins")
    k.add_argument("--public-key", type=Path, required=True)
    k.set_defaults(func=cmd_fingerprint)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except PolicyError as exc:
        _emit("error", problems=[str(exc)])
        return 2
    except (VerificationError, FetchError) as exc:
        problems = exc.problems if isinstance(exc, VerificationError) else [str(exc)]
        _emit("refused", problems=problems)
        return 1
    except OSError as exc:
        _emit("refused", problems=[f"{type(exc).__name__}: {exc.strerror or exc}"])
        return 1


if __name__ == "__main__":
    sys.exit(main())
