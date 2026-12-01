#!/usr/bin/env python3
"""Maintainer check: compare "as published" files with the series source.

The blog's source repository is private, so CI cannot run this. A maintainer
with a checkout runs it to confirm that every file marked "Form: as published"
still matches the code block in the article at a given series revision.

Usage:
    python3 scripts/check_against_series.py /path/to/blog-checkout 6807b4c1aa64

For each mapped file, the article's code block must appear byte for byte at the
end of the repository file (the file may only add a provenance header above it).
"""

from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# repository file, article slug, DaiTerminal title
AS_PUBLISHED = [
    ("manifests/05-baseline/support-assistant-baseline.yaml", "distributed-inference-05-platform-baseline", "support-assistant-baseline.yaml"),
    ("manifests/05-baseline/servicemonitor.yaml", "distributed-inference-05-platform-baseline", "servicemonitor.yaml"),
    ("manifests/06-routing-cache/cells/cell-d-routing-cpu-tier.yaml", "distributed-inference-06-routing-kv-cache", "support-assistant-routed.yaml"),
    ("manifests/07-disaggregation-autoscaling/support-assistant-pd.yaml", "distributed-inference-07-disaggregation-autoscaling", "support-assistant-pd.yaml"),
    ("manifests/07-disaggregation-autoscaling/objectives.yaml", "distributed-inference-07-disaggregation-autoscaling", "objectives.yaml"),
    ("benchmarks/configs/chat-baseline.yml", "distributed-inference-05-platform-baseline", "chat-baseline.yml"),
    ("benchmarks/configs/chat-sessions.yml", "distributed-inference-06-routing-kv-cache", "chat-sessions.yml"),
    ("benchmarks/queries/prefill-decode-ratio.promql", "distributed-inference-07-disaggregation-autoscaling", "prefill-decode-ratio.promql"),
    ("benchmarks/queries/prefix-cache-hit-rate.promql", "distributed-inference-03-kv-cache", "prefix-cache-hit-rate.promql"),
    ("design/support-assistant.yaml", "distributed-inference-04-topology-blueprints", "design-sheet.yaml"),
    ("design/support-assistant.build-status.yaml", "distributed-inference-07-disaggregation-autoscaling", "design-sheet.yaml (build status)"),
]


def article_block(blog: str, revision: str, slug: str, title: str) -> str:
    source = subprocess.run(
        ["git", "-C", blog, "show", f"{revision}:src/content/posts/{slug}.mdx"],
        capture_output=True, text=True, check=True,
    ).stdout
    marker = f'<DaiTerminal title="{title}"'
    start = source.index(marker)
    fence = source.index("\n```", start) + 1
    body_start = source.index("\n", fence) + 1
    body_end = source.index("\n```", body_start) + 1
    return source[body_start:body_end]


def main(argv) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    blog, revision = argv
    failures = 0
    for path, slug, title in AS_PUBLISHED:
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            text = handle.read()
        block = article_block(blog, revision, slug, title)
        if text.endswith(block):
            print(f"match    {path}")
        else:
            failures += 1
            print(f"MISMATCH {path} (article {slug}, block {title!r})")
    print(f"{len(AS_PUBLISHED)} files compared with series revision {revision}: {failures} mismatches")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
