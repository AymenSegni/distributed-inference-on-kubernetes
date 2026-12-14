"""Immutable per-run evidence: results/<run-id>/<composition-id>/<exercise-id>/.

Part 11 wrote into a shared `results/current`, deleted it at the start of each
run, and appended one CSV row only when an exercise got far enough. Failed and
interrupted runs left nothing (F46).

Here each exercise of each run gets a new directory that must not exist yet.
Files are created exclusively (never overwritten), events and observations
are appended as they happen so an interrupted run keeps them, and finalize()
writes the result record last, lists every file with its SHA-256 in the
record and in MANIFEST.sha256, and makes the files read-only.

Nothing raw is stored: no prompts, no generated text, no tokens. `sanitize`
replaces the value of any key that looks like a credential, and URLs are
stored without user info or query strings.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import secrets
import stat
from pathlib import Path
from typing import Any, Iterable

from .clock import iso

# A key is sensitive when it names a credential. "token" only counts as a whole
# name or with a credential prefix or a file/path suffix, so "max_tokens" or
# "prompt_tokens" (counts, not credentials) stay readable.
SENSITIVE_KEY = re.compile(
    r"(secret|password|passwd|authorization|api[-_]?key|credential|cookie|private[-_]?key"
    r"|^((access|auth|bearer|refresh|id|session|api)[-_]?)?tokens?([-_](file|path))?$)",
    re.I,
)
RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{5,79}$")
PATH_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def new_run_id(now: dt.datetime) -> str:
    return now.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)


def sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("REDACTED" if SENSITIVE_KEY.search(str(k)) else sanitize(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    return value


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_paths(paths: Iterable[Path], root: Path) -> str:
    """One digest over several files, order-independent, path-aware."""
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(str(path.relative_to(root)).encode())
        digest.update(b"\0")
        digest.update(sha256_file(path).encode())
    return digest.hexdigest()


class EvidenceDir:
    def __init__(self, results_root: Path, run_id: str, composition_id: str, exercise_id: str) -> None:
        for label, value, pattern in (("run id", run_id, RUN_ID), ("composition", composition_id, PATH_ID), ("exercise", exercise_id, PATH_ID)):
            if not pattern.match(value):
                raise ValueError(f"invalid {label}: {value!r}")
        self.root = results_root
        self.relative = Path(run_id) / composition_id / exercise_id
        self.path = results_root / self.relative
        self.path.mkdir(parents=True, exist_ok=False)  # immutability: a second write is an error
        self._streams: dict[str, Any] = {}
        self.finalized = False

    def _target(self, name: str) -> Path:
        if "/" in name or name.startswith("."):
            raise ValueError(f"invalid evidence file name {name!r}")
        return self.path / name

    def write_json(self, name: str, data: Any) -> Path:
        path = self._target(name)
        with path.open("x", encoding="utf-8") as handle:
            json.dump(sanitize(data), handle, indent=2, sort_keys=True, default=str)
            handle.write("\n")
        return path

    def append(self, stream: str, data: dict[str, Any]) -> None:
        """Append one JSON line to <stream>.jsonl, flushed at once."""
        handle = self._streams.get(stream)
        if handle is None:
            handle = self._target(f"{stream}.jsonl").open("x", encoding="utf-8")
            self._streams[stream] = handle
        handle.write(json.dumps(sanitize(data), sort_keys=True, default=str) + "\n")
        handle.flush()

    def write_jsonl(self, name: str, rows: Iterable[dict[str, Any]]) -> Path:
        path = self._target(name)
        with path.open("x", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(sanitize(row), sort_keys=True, default=str) + "\n")
        return path

    def close_streams(self) -> None:
        for handle in self._streams.values():
            handle.close()
        self._streams.clear()

    def artifacts(self) -> list[dict[str, str]]:
        files = sorted(p for p in self.path.iterdir() if p.is_file() and p.name not in ("result.json", "MANIFEST.sha256"))
        return [{"path": str(self.relative / p.name), "sha256": sha256_file(p)} for p in files]

    def finalize(self, result: dict[str, Any]) -> Path:
        """Write result.json and MANIFEST.sha256, then make every file read-only."""
        if self.finalized:
            raise RuntimeError("evidence already finalized")
        self.close_streams()
        result_path = self.write_json("result.json", result)
        lines = [f"{sha256_file(p)}  {p.name}" for p in sorted(self.path.iterdir()) if p.is_file()]
        manifest = self._target("MANIFEST.sha256")
        with manifest.open("x", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        for p in self.path.iterdir():
            if p.is_file():
                os.chmod(p, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        self.finalized = True
        return result_path


def utc_stamp(now: dt.datetime) -> str:
    return iso(now)
