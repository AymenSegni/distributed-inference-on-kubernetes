# DI-OPERATE-01 baseline (discovery gate M0)

Recorded on 14 December 2026, before any change for this mission.

## Repositories

| Repository | Local path used | Branch | Baseline commit | Notes |
| --- | --- | --- | --- | --- |
| Companion `AymenSegni/distributed-inference-on-kubernetes` | a new worktree, `worktrees/dik8s-operate-closure` | `feat/operate-closure`, from `origin/main` | `589ca2307ae2e5a9315f8c11d02252432a1cfadf` (merge of release v0.1.1) | The main clone's `main` was two commits behind `origin/main` and is left untouched, as are the `claude/di-launch-02-corrections` and `docs/readme-series-link` worktrees. Tags: `v0.1.0`, `v0.1.1`. |
| Blog source (private repository) | a local worktree | `feat/distributed-inference-production` | `cc384a929b95fd2cb685a0818c8a693f1e2a082c` | Open as a pull request. Its base is `main` at `8824841`; `main` has moved on without touching any file this branch changes. |

Instructions followed: the companion repository's `CONTRIBUTING.md` (provenance header on every artifact, `scripts/validate.sh` before a pull request, no functional-looking scaffolding, every pin recorded in `docs/compatibility-matrix.md`) and the blog's existing build checks (`npm run verify`).

## Article snapshots against current sources

The review snapshots in the mission specification match the blog branch byte for byte:

| Part | File | Lines | SHA-256 prefix |
| --- | --- | ---: | --- |
| 08 | `distributed-inference-08-openrl-day-2.mdx` | 475 | `38ad13be34d5` |
| 09 | `distributed-inference-09-security-multi-tenancy.mdx` | 811 | `6c750368a24d` |
| 10 | `distributed-inference-10-failure-mode-analysis.mdx` | 541 | `86ba0d629a35` |
| 11 | `distributed-inference-11-failure-injection-tests.mdx` | 668 | `17b40cf358b8` |
| 12 | `distributed-inference-12-gitops-release-engineering.mdx` | 480 | `d1a88db7ed05` |
| 13 | `distributed-inference-13-finops.mdx` | 579 | `a7fab83bf7f4` |
| 14 | `distributed-inference-14-data-governance.mdx` | 354 | `e61c7a447a06` |
| 15 | `distributed-inference-15-model-quality.mdx` | 678 | `40bfbd91b3d0` |

There are no newer edits to reconcile. Parts 9 to 15 use `draft: false` and exist only on the unmerged branch; production serves Parts 1 to 8.

## Blog publication mechanics

- `src/utils/content.ts` hides a post when `draft: true` (unless the dev server runs with `SHOW_DRAFTS=true`) or when `published` is in the future. Vercel preview deployments are production builds, so they hide drafts too.
- `src/components/dai/series-content.ts` fails the build when a registered part is not visible. Hiding Parts 9 to 15 therefore needs the series registry to follow visibility (F31).
- `npm run verify` runs format, `astro check`, Biome lint, the build with Pagefind, `check:site` and `share-links:check`.

## Companion checks before any change

`scripts/validate.sh` (non-strict) at `589ca23`: 10 passed, 0 failed, 4 skipped because the tool is not installed on this machine (markdownlint-cli2, lychee, inference-perf in the default Python, promtool). CI runs the same script with `--strict` and pinned tools. Existing tests: `tests/test_compute_effects.py` (unit) and `tests/kserve-v0.21.0/` (Go envtest regressions, run by hand, not in CI).

## Versions that matter for the compositions (looked up 14 December 2026)

| Item | Finding | Source |
| --- | --- | --- |
| KServe | v0.21.0 is the latest stable release; v0.22.0-rc1 (9 December) is a pre-release | GitHub releases |
| KServe v0.22.0-rc1 BOM | Envoy Gateway **v1.8.1**, Envoy AI Gateway v1.3.0, Gateway API v1.6.2, GIE v1.6.2, LWS v1.0.0, llm-d router v1.0.0, KEDA 2.20.2, cert-manager v1.17.0, kube-prometheus-stack chart 83.4.0 | `kserve-deps.env` at tag `v0.22.0-rc1` |
| Agent Router (Envoy AI Gateway) v1.3.0 | Weighted routing across several InferencePools "needs Envoy Gateway v1.11 or later. On Envoy Gateway v1.10, a rule with more than one InferencePool returns 500." Its upgrade guide moves Envoy Gateway to v1.10.0; v1.11 support is listed under "What's Next" | Release notes for v1.3.0 (18 November) |
| Envoy Gateway | Latest release v1.10.1 (10 December). No v1.11 release exists, so no released Envoy Gateway supports weighted multi-InferencePool routing | GitHub releases |
| vLLM | Latest release v0.35.0 (8 December); `vllm/vllm-openai:v0.35.0` index digest `sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56` | GitHub releases; `crane digest` |
| llm-d inference simulator | v1.1.0 (3 December); `ghcr.io/llm-d/llm-d-inference-sim:v1.1.0` digest `sha256:d7d53cae99338eee030d79dd511ad1874916e0700d14b9860c39c7dfe7c7f617` | GitHub releases; `crane digest` |

## Execution capability

| Capability | State |
| --- | --- |
| Container runtime | Rancher Desktop (moby) installed, configured for 10 CPUs and 24 GB; **stopped** at baseline. Starting it is needed for the CPU tier. |
| kind / kubectl / helm | kind v0.30.0, kubectl v1.37.2, helm v4.3.1 |
| Static tools | yamllint 1.37.1, shellcheck, actionlint 1.7.12, gitleaks 8.30.1, kubeconform v0.8.0, crane 0.22.1, yq 4.50.1, jq 1.7.1 |
| Missing | promtool, cosign, markdownlint-cli2, lychee |
| Python | uv 0.9.16 with CPython 3.12, 3.13 and 3.14 |
| Go | 1.26.4 |
| GPU, cloud | None available or authorized. GPU and cloud tests stay unexecuted procedures. |
