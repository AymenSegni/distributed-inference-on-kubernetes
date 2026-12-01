#!/usr/bin/env python3
"""Syntax-check and lint every ```bash block in the repository's Markdown files.

Each block is written to a temporary file and checked with `bash -n` and
`shellcheck --shell=bash`. Placeholders in the docs are written as shell
variables (for example "${GPU_NODE}") so that both tools can parse them.

Usage: python3 scripts/check_markdown_shell.py [path ...]
Exit status is non-zero if any block fails either check.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from typing import Iterator, List, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FENCE = re.compile(r"^```(\w+)?\s*$")
SKIP_DIRS = {".git", ".schemas", ".schemas-src", "node_modules", ".venv"}


def markdown_files(paths: List[str]) -> Iterator[str]:
    for base in paths:
        if os.path.isfile(base):
            yield base
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for name in sorted(filenames):
                if name.endswith(".md"):
                    yield os.path.join(dirpath, name)


def bash_blocks(path: str) -> Iterator[Tuple[int, str]]:
    with open(path, encoding="utf-8") as handle:
        lines = handle.readlines()
    inside, language, start, body = False, None, 0, []
    for number, line in enumerate(lines, start=1):
        match = FENCE.match(line.rstrip("\n"))
        if match and not inside:
            inside, language, start, body = True, match.group(1), number, []
        elif match and inside:
            if language in ("bash", "sh", "shell"):
                yield start, "".join(body)
            inside = False
        elif inside:
            body.append(line)


def check_block(path: str, start: int, body: str) -> List[str]:
    problems = []
    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as handle:
        handle.write("#!/usr/bin/env bash\n" + body)
        script = handle.name
    try:
        syntax = subprocess.run(["bash", "-n", script], capture_output=True, text=True)
        if syntax.returncode != 0:
            problems.append(f"{path}:{start}: bash -n failed\n{syntax.stderr.strip()}")
        lint = subprocess.run(
            ["shellcheck", "--shell=bash", "--severity=warning", script],
            capture_output=True,
            text=True,
        )
        if lint.returncode != 0:
            problems.append(f"{path}:{start}: shellcheck failed\n{lint.stdout.strip()}")
    finally:
        os.unlink(script)
    return problems


def main(argv: List[str]) -> int:
    targets = argv or [ROOT]
    checked, problems = 0, []
    for path in markdown_files(targets):
        for start, body in bash_blocks(path):
            checked += 1
            problems.extend(check_block(os.path.relpath(path, ROOT), start, body))
    for problem in problems:
        print(problem)
    print(f"checked {checked} bash blocks, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
