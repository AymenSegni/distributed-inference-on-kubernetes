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

## Security cases, 15 December 2026

| Directory | What ran | Result |
| --- | --- | --- |
| `security-20261215T100226Z-65bf29` | The nine Part 9 cases on the manifests as first written | 7 PASS, 2 FAIL (route allowlist, credentials); bodies of 32 KiB and more refused by Envoy |
| `security-20261215T101307Z-05468d` | The same cases after `connection.bufferLimit: 4Mi` was added | 7 PASS, 2 FAIL (route allowlist, credentials) |
| `security-experiments-20261215` | Body-size measurements before and after the fix, and the proxy's filter layout | See its README |
| `security-20261215T115122Z-25c8a2` | The same cases with `45-endpoint-picker-per-route.yaml` applied | 8 PASS, 1 FAIL (credentials) |
| `security-experiments-picker-patch-20261215` | The picker patch: the simple form that fails, the filter layout with the patch, and picker calls with and without it | See its README |
| `security-20261215T143243Z-cbe651` | The nine cases on a lab rebuilt by the committed scripts, with the picker patch and the corrected credentials case | 9 PASS |

Each case directory holds the case records (`records/`, one evidence record per case), the probes before and after the NetworkPolicies, the observations kept apart from the cases (`bodies.json`, `forged-tokens.json`, `artifacts.json`, `smoke-after-policies.json`, and `unrouted.json` in the later run), the lab substitutions, the environment, pytest's output and a `MANIFEST.sha256`. Generated credentials never enter a record; the records hold only the SHA-256 of each tenant salt.

Two other runs on 15 December are not kept. In the first, `kubectl port-forward` exited after the oversized-body request, so three cases ended in connection errors rather than observations; `run.sh` now reaches the gateway through a socat container and a lab NodePort. The other repeated the configuration of `security-20261215T101307Z-05468d` before two defects in `run.sh` were fixed (its manifest step and its recorder port-forward). The kept runs repeat every observation of both. `security-20261215T100226Z-65bf29` has a note on the same two defects; its manifest was written after the run.

The security runs record `source_dirty: true`: they ran before the lab scripts and the patch were committed. `security-20261215T100226Z-65bf29` ran on the manifests as first written with an earlier `run.sh`, as its NOTE.md says. `security-20261215T101307Z-05468d` ran the committed `tests/security/lab/run.sh`, `observe.py`, `gateway-access.yaml` and manifests, except that `setup.sh` applied `20-client-traffic-policies.yaml` before `bufferLimit` was added and the updated file was then applied by hand. Its lab model came from the steps `make_model.sh` now runs, carried out by hand. `security-20261215T115122Z-25c8a2` ran on a lab rebuilt by the committed scripts, `make_model.sh` included, with `45-endpoint-picker-per-route.yaml` applied by hand, as `setup.sh` now does. `security-20261215T143243Z-cbe651` ran on a lab rebuilt by the committed scripts, `setup.sh` applying the patch itself, with the corrected credentials case and the new wrong-audience token before both were committed.
