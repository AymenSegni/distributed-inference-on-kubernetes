# Evidence records

Each directory is one run of the failure runner, copied unchanged from `results/`. Records are immutable: to check that none has changed, run this inside a run's exercise directory:

```bash
shasum -a 256 -c MANIFEST.sha256
```

| Run | Exercise | Verdict | Contract |
| --- | --- | --- | --- |
| `20261214T230157Z-e07cd2` | `picker-unavailable`, B1, CPU tier | FAIL (A2, A3, A4) | 1.0.0, now stale |
| `20261214T231926Z-17fd28` | `picker-unavailable`, B1, CPU tier, on a lab rebuilt from the scripts alone | FAIL (A2, A4) | 1.1.0, current |

## Which code ran

Both records give `source_commit` `c97998a` with `source_dirty: true`. The runs used that commit plus the CPU lab and adapter changes, which were committed afterwards. Before this branch was first pushed, its history was rewritten to remove a private repository's name from one line of `docs/operate-closure/baseline.md`. That changed every commit hash on the branch: `c97998a` is now `b5c4dbb`, and the two trees differ only in that line.

The records do not depend on the commit hash. Each one also stores SHA-256 hashes of the runner source, the exercise adapter, the composition lock and the failure contract. For the second run, all four match the files committed on this branch (checked on 15 December 2026), so the code that produced it is the committed code. The first run used an earlier runner and adapter, and contract 1.0.0.
