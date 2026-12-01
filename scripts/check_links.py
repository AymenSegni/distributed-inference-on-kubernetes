#!/usr/bin/env python3
"""Check relative links and heading anchors in the repository's Markdown files.

Offline and deterministic: for every Markdown link that is not an absolute URL,
the target file must exist, and a #fragment must match a heading in the target
(GitHub's anchor rules: lowercase, punctuation dropped, spaces to hyphens).
External links are checked separately by lychee in CI.

Links that only resolve on github.com after publication (the issue forms at
../../issues/new) are reported as "deferred", not as failures.

Usage: python3 scripts/check_links.py
"""

from __future__ import annotations

import os
import re
import sys
from typing import Dict, List, Set

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {".git", ".schemas", ".schemas-src", "node_modules", ".venv", ".tools"}
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE = re.compile(r"^```")
GITHUB_ONLY = ("../../issues/", "../../security/", "../../discussions")


def slug(text: str) -> str:
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = text.strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(path: str, cache: Dict[str, Set[str]]) -> Set[str]:
    if path in cache:
        return cache[path]
    found: Set[str] = set()
    counts: Dict[str, int] = {}
    inside = False
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if FENCE.match(line):
                inside = not inside
                continue
            match = None if inside else HEADING.match(line)
            if match:
                base = slug(match.group(2))
                number = counts.get(base, 0)
                found.add(base if number == 0 else f"{base}-{number}")
                counts[base] = number + 1
    cache[path] = found
    return found


def markdown_files() -> List[str]:
    paths = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        paths.extend(os.path.join(dirpath, f) for f in sorted(filenames) if f.endswith(".md"))
    return paths


def main() -> int:
    cache: Dict[str, Set[str]] = {}
    problems, deferred, checked = [], [], 0
    for path in markdown_files():
        rel = os.path.relpath(path, ROOT)
        inside = False
        with open(path, encoding="utf-8") as handle:
            lines = handle.readlines()
        for number, line in enumerate(lines, start=1):
            if FENCE.match(line):
                inside = not inside
                continue
            if inside:
                continue
            for target in LINK.findall(line):
                if re.match(r"^[a-z][a-z0-9+.-]*:", target):
                    continue  # absolute URL or mailto: lychee checks these
                checked += 1
                if target.startswith(GITHUB_ONLY):
                    deferred.append(f"{rel}:{number}: {target}")
                    continue
                file_part, _, fragment = target.partition("#")
                file_part = file_part.split("?")[0]
                resolved = os.path.normpath(os.path.join(os.path.dirname(path), file_part)) if file_part else path
                if not os.path.exists(resolved):
                    problems.append(f"{rel}:{number}: missing target {target}")
                    continue
                if fragment and resolved.endswith(".md") and fragment not in anchors(resolved, cache):
                    problems.append(f"{rel}:{number}: no heading for #{fragment} in {os.path.relpath(resolved, ROOT)}")
    for item in problems:
        print(item)
    for item in deferred:
        print(f"deferred (resolves only on github.com): {item}")
    print(f"relative links checked: {checked}, problems: {len(problems)}, deferred: {len(deferred)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
