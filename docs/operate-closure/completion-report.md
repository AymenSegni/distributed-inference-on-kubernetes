# DI-OPERATE-01 completion report

Mission: close the Operate chapter (Parts 9 to 15) of "Distributed AI Inference on Kubernetes", correct Parts 1 to 8, and complete this companion repository. Report written on 15 December 2026. It states what ran and what did not; nothing here is a production certification.

## 1. Repositories and commits

| Repository | Branch | Baseline | Final | Pull request |
| --- | --- | --- | --- | --- |
| Companion `AymenSegni/distributed-inference-on-kubernetes` | `feat/operate-closure` | `589ca23` | see the pull request | opened with this report |
| Blog source (private repository) | `feat/distributed-inference-production` | `cc384a9` | `6d4a7e6` | open in the private repository |

Discovery records: [baseline.md](baseline.md). The review snapshots matched the blog branch byte for byte, so the findings apply to exactly that text.

Changed in the companion repository:

- `compositions/` and `schemas/`: the composition registry and locks, and the evidence and evaluation schemas.
- `operations/`: the failure contract, runner and exercises, the CPU lab, GPU procedures, change classes, the release policy and gate, and the rollback, break-glass and incident procedures.
- `security/` and `tests/security/`, `benchmarks/finops/` and `benchmarks/queries/`, `governance/`, `quality/`.
- `manifests/09-security`, `12-gitops`, `14-governance` and `15-quality`, and the pinned model revision in the Build manifests.
- `scripts/` (one test script per package, `validate.sh`, `fetch-schemas.sh`) and `.github/workflows/`.
- The shared docs: README, CHANGELOG, compatibility matrix, validation status, corrections, provenance, article map, cost and cleanup, SECURITY, THIRD_PARTY_NOTICES.

Changed in the blog:

- Parts 9 to 15, corrected, then set to `draft: true`.
- Parts 3 to 8: corrections with dated notes and `updated: 2026-12-14`.
- The series registry and components, so that visibility follows draft status; the post layout, which adds `noindex` to drafts.
- `scripts/share-links.mjs`, and a new `scripts/check-series-visibility.mjs` that `npm run verify` runs.

## 2. Findings

[traceability.yaml](traceability.yaml) holds one row per finding with artifacts, tests, evidence scope and limitations: 60 findings (F01 to F53 from the reviews, F54 to F60 found here). 46 resolved, 11 blocked, 3 open.

| Status | Findings |
| --- | --- |
| Blocked (evidence still missing, named per row) | F02, F04, F12, F13, F15, F16, F23, F41, F44, F49, F50 |
| Open (owner decision) | F24 external graders, F29 field notes, F53 field-note decision (its CSV migration is done) |
| Resolved | all others |

New findings, all observed in the CPU lab on 14 December 2026:

- **F54.** KServe v0.21.0's one-shot installer installs LeaderWorkerSet v0.10.0; `kserve-deps.env` and Part 5 said v0.8.0.
- **F55.** The installer asset (built 24 September 2026, sha256 `a81ad8b2…acaec47`) ships a `kserve-config-sglang-template` preset using `.Spec.TrustRemoteCode`; the v0.21.0 webhook rejects it and the script exits non-zero.
- **F56.** The installer installs GIE's `v1-manifests.yaml` only. The v0.21.0 decode preset starts the routing sidecar with `--pool-group=inference.networking.x-k8s.io`, so without that group's InferencePool CRD the sidecar never becomes ready and a prefill/decode service never reaches Ready. Applying that one CRD from the tag's `config/llmisvc/gateway-inference-extension.yaml` fixes it.

New findings from the Part 9 security cases on 15 December 2026:

- **F57 (P0, fixed in the companion).** A `POST` to a path that matches no route reached the Endpoint Picker before authentication, authorization and quotas, on both listeners and with any `Host` header. Envoy AI Gateway v1.1.0 adds the picker's ext_proc filter to the whole listener and disables it only on routes that do not use the pool; Agent Router v1.3.0's code does the same. `manifests/09-security/45-endpoint-picker-per-route.yaml` inserts the filter disabled and enables it on the inference route; with it, such requests get 404 without reaching the picker and eight of the nine cases pass. It copies generated configuration, so it must be rechecked after every upgrade. Part 9 describes the gap and the patch.
- **F58 (P1, fixed).** Envoy Gateway's default 32 KiB connection buffer refused every request body of 32 KiB or more, far below the processor's 4 MiB limit. `connection.bufferLimit: 4Mi` fixes it; measured before and after.
- **F59 (P2, fixed with the owner's approval).** The credentials case's forged token had no audience, so Envoy answered 403, not the 401 the case expected; with the right audience it gets 401. The corrected case sends it with the right audience and checks a token signed for another audience separately (403).
- **F60 (P2, fixed).** The tenant-salt image had never built: its Dockerfile ran `go test` without `testdata/`.

Two further facts the run established: llm-d inference simulator v1.1.0 rejects `--force-dummy-tokenizer`, which Part 11's manifest used (exit on start); and the picker outage behaves as in section 4.

## 3. Compositions

[compositions/registry.yaml](../../compositions/registry.yaml): **B0** historical Build baseline; **B1** hardened operating target, *proposed*, vLLM v0.35.0 by digest in both roles; **B2 does not exist** and no record may claim it; **B3** the KServe v0.22.0-rc1 candidate. B3 cannot do weighted routing across InferencePools: Agent Router v1.3.0 needs Envoy Gateway v1.11 or later, the latest Envoy Gateway release is v1.10.1, and rc1 pins v1.8.1.

## 4. Test ledger by scope

| Scope | What | Result |
| --- | --- | --- |
| Unit and static | failure runner 201, tenant-salt 77 (`go test -race`), request recorder 4, artifact verifier 24, tests/security 37 (9 lab cases skipped), release gate 42, FinOps 78 plus promtool 3.16.0 rule tests, governance 71, quality 203 | all pass |
| Static, repository | `scripts/validate.sh`: kubeconform 82 resources against pinned schemas and 14 negative fixtures rejected, yamllint, shellcheck, actionlint, links, secret scan, every package suite | 16 passed, 0 failed, 4 skipped (markdownlint, lychee, inference-perf, promtool not installed locally; CI installs them) |
| API server render | KServe v0.21.0 render test in a fresh clone of the tag (`d1482554`): verification init container before any storage initializer, both roles | 4 of 4 subtests pass |
| CPU integration | Lab bootstrap and readiness (API, webhook, Ready, a streaming request through the Gateway, kindnet enforcing a deny policy), twice: once finished by hand after F55 and F56 stopped the installer, once from the scripts alone after a verified teardown | 5 of 5 checks pass, both times |
| CPU integration | `picker-unavailable` on B1's CPU tier, run `20261214T230157Z-e07cd2`, contract 1.0.0 | **FAIL**: A2, A3, A4 fail; A1, A5, A6, A7 pass; cleanup verified; recovery 92.9 s against a 120 s target. Now stale against contract 1.1.0 |
| CPU integration | the same exercise on the rebuilt lab, run `20261214T231926Z-17fd28`, contract 1.1.0 (current) | **FAIL**: A2, A4 fail; A1, A3, A5, A6, A7 pass; cleanup verified; recovery 98.1 s against a 120 s target |
| CPU integration | The nine Part 9 security cases on B1's CPU tier, run `20261215T101307Z-05468d`, after baseline probes with no policy applied | **7 PASS, 2 FAIL**: credentials (F59), route allowlist (F57). Passing: valid identities, identity and entitlement denials, malformed and oversized bodies, the rewritten body at a recording backend, per-tenant quotas, NetworkPolicy probes, tampered model blocks the engine (with a positive control) |
| CPU integration | The same cases on the manifests as first written, run `20261215T100226Z-65bf29`, and body-size measurements | Same verdicts; bodies of 32 KiB and more refused until `bufferLimit: 4Mi` (F58) |
| CPU integration | The nine cases on a lab rebuilt by the scripts, with the picker patch and the corrected credentials case, run `20261215T143243Z-cbe651` | **9 PASS** |
| CPU integration | The same cases with `45-endpoint-picker-per-route.yaml`, run `20261215T115122Z-25c8a2`, and picker calls with and without it | **8 PASS, 1 FAIL**: credentials (F59). Unrouted requests: 404 and no picker call with the patch, 400 from the picker without it; routed requests reach the picker either way |
| GPU and workload | none | not run; procedures in `operations/gpu-qualification/` |
| Blog, production build | `npm run verify`: Prettier, `astro check`, Biome lint, build, built-site check (119 pages, 4,987 local references), share links, visibility (8 released parts built, 7 drafts absent from 589 files) | all pass |
| Blog, drafts build | `SHOW_DRAFTS_IN_BUILD=true npm run build`: all 15 parts compile, Parts 9 to 15 carry `noindex, nofollow`, the landing page reads 15 parts | pass |
| CI | workflows written and linted | never run on GitHub |

What both runs show: for 30 s after the picker is scaled to zero, the terminating picker keeps answering Envoy's open ext_proc streams (router v0.10.0's `--drain-timeout` defaults to 30 s; in both runs the last request served was submitted 30 s after the scale to zero). After that, every request fails with HTTP 500 until the picker returns, after a median of 8.7 s in the first run and 10.5 s in the second, and up to 20 s in both. The first run's HTTP-error assertion failed only because one stream was cut when the old picker stopped; the second run had none. Each run took just over 5 minutes, and the scripted bootstrap took 5 minutes with images already cached. The gateway is fail-closed once the picker is gone, as the code analysis said, but rejection is slow. Evidence: [evidence/](evidence/), each run with a verifying `MANIFEST.sha256`; [evidence/README.md](evidence/README.md) explains why the records cite a commit hash from before the branch's history was rewritten, and shows that the second run's code is the committed code. The verdicts stay FAIL: the proposed contract change (a draining phase and an absent phase) waits for the owner, as the specification requires. The contract's `observed_behavior` names only the first run: recording an observation in the contract changes its hash and would make the current run stale, so the second run is recorded in [validation-status.md](../validation-status.md) instead. Moving observations to a file of their own would remove that coupling.

## 5. Publication gates

| Gate | Status |
| --- | --- |
| G0 Discovery | Passed: [baseline.md](baseline.md) |
| G1 Technical correctness | Passed for the declared scope: every P0 instruction that was unsafe is corrected or scoped in the articles, every claim states its evidence level, all 60 findings are dispositioned |
| G2 Code and static verification | Passed: all suites, `validate.sh`, and the blog's production and drafts builds (section 4) |
| G3 CPU integration | Passed for the declared scope: two genuine disposable-cluster fault exercises with independent proof, assertions, verified restoration, measured recovery and archived records, and the nine Part 9 security cases with baseline probes and a positive control. The articles claim CPU-tier observation only for what ran; every other exercise is labeled not run |
| G4 Parity | Passed with one gap: snippet parity (`check_against_series.py`: 11 files, 0 mismatches against blog commit `6d4a7e6`), article map, validation status, production sheet statuses, visibility check. A visual review of the rewritten posts at desktop and mobile sizes has not been done since the corrections: the local preview server stalled waiting for macOS file access to the external drive, so the built pages were checked by script only |
| G5 Owner acceptance | **Pending**: section 7 |
| G6 GPU and workload qualification | **Not started**; production promotion holds |

## 6. Production promotion

`operations/release-gate` answers **HOLD** for B1 to production: required GPU, security-integration and failure evidence is absent. Future evidence needed: KV transfer and lease behavior with NIXL in the chosen image, Spot drain, generation isolation, cache isolation, quality on the paired evaluation, performance and cost on real traffic. Each has a procedure with prerequisites, cost controls and teardown in `operations/gpu-qualification/`. No cost estimate is given: the procedures name the resources, not prices.

## 7. Owner decisions

1. **The picker contract.** Accept or change `PD-picker-unavailable-phases` in `operations/failure-contract.yaml`, which would split the drain window from the outage. The runs stay FAIL until then.
2. **Releasing Parts 9 to 15.** They are `draft: true`: production builds hide them, and `npm run verify` checks that no page, link, feed, sitemap or image leaks them. Release means setting `draft: false` on all seven together and running `npm run share-links`.
3. **Previewing drafts on Vercel.** Drafts render when the build sees `VERCEL_ENV=preview` or `SHOW_DRAFTS_IN_BUILD=true`. If Vercel does not expose `VERCEL_ENV` to the build, set `SHOW_DRAFTS_IN_BUILD=true` for the Preview environment only.
4. **Merging the blog pull request publishes the corrections to Parts 3 to 8 at once**, with `updated: 2026-12-14` and dated notes, while Parts 9 to 15 stay hidden.
5. **Field notes.** Each of Parts 9 to 15 has a hidden comment where a note from your production work goes. Nothing was invented; omit or supply them.
6. **External graders.** No external grader may receive confidential data until you approve the provider, region and retention (F24).
7. **The companion release.** CHANGELOG proposes v0.2.0. Nothing is tagged.
8. **The picker patch (F57).** `45-endpoint-picker-per-route.yaml` keeps the picker off requests with no route and is tested on the CPU lab. It copies the filter Envoy AI Gateway generates, so it must be rechecked after every upgrade. Keep it, or drop it and record the risk as accepted; an upstream fix in the AI Gateway would make it unnecessary.
9. **The remaining P0 findings** (F02, F04, F41) need the evaluator route and GPU qualification. Publication can proceed with them scoped as they are; production cannot.

## 8. Reproduce and roll back

Reproduce: `scripts/validate.sh` (static and every suite), then the CPU lab in [operations/cpu-lab/README.md](../../operations/cpu-lab/README.md) (bootstrap, port-forward, verify-ready, the failure runner, cleanup), and the security cases in [tests/security/lab/README.md](../../tests/security/lab/README.md) (inputs, images, setup, run). On a desktop VM, kind's three nodes may need the inotify limits raised (512 instances, 524,288 watches).

Roll back: both changes are unmerged branches. Closing the pull requests leaves both `main` branches untouched. After a merge, revert the merge commit. In the blog, a revert also restores the published text of Parts 3 to 8. The companion links in the articles point to `main`, so merge the companion repository before the blog for those links to resolve.

## Environment changes made on the maintainer's machine

- A new worktree for the companion repository at `worktrees/dik8s-operate-closure`; the existing checkouts are untouched.
- Rancher Desktop's VM inotify limits raised to 512 instances and 524,288 watches, with the maintainer's approval; runtime-only, they reset when the VM restarts.
- The kind cluster `di-operate-cpu` was created and deleted several times and verified gone at the end; its images remain in the VM's image cache, with the lab-built `di-lab/*:dev` images and the Valkey, BusyBox and socat images. The generated lab credentials were deleted with the lab. The maintainer's `demo` cluster and registries were not touched.
