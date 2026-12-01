# Contributing

Corrections and reproduction reports make this repository and the series better. The most useful report names the article and section, the version you used, what you expected, what you saw, and a source or a minimal reproduction.

## Before you post anything

Issues and pull requests are public. Do not include:

- credentials of any kind: API keys, tokens, kubeconfig files, cloud service account keys, Hugging Face tokens,
- private prompts, conversation logs or model outputs from real users,
- customer data or anything covered by an NDA,
- internal hostnames, IP addresses, cluster names or other details of your infrastructure.

Replace them with placeholders such as `CLUSTER_NAME` or `REDACTED` before you paste a log or a manifest. Security problems go through [SECURITY.md](SECURITY.md), never through a public issue.

## Where to report what

| You found | Use |
| --- | --- |
| A technical error, a version mismatch, an ambiguous claim, or a broken link in an article or in this repository | The [technical correction form](https://github.com/AymenSegni/distributed-inference-on-kubernetes/issues/new?template=technical-correction.yml) |
| An artifact that does not work as described when you apply or run it | The [implementation issue form](https://github.com/AymenSegni/distributed-inference-on-kubernetes/issues/new?template=implementation-issue.yml) |
| A security problem | [SECURITY.md](SECURITY.md) |
| A question about KServe, llm-d, vLLM, inference-perf or OpenRL themselves | That project's own issue tracker or community channels |

## How reports are handled

The maintainer handles reports in this order, on a best-effort basis:

1. **Triage.** Check that the report has enough to act on: article and section, version, expected and observed behaviour. If something is missing, ask for it on the issue. Label it `correction`, `implementation` or `question`.
2. **Verify.** Check the claim against the upstream source at the pinned release tag, never against memory or the latest `main`. A correction is accepted when an upstream file, a documented behaviour or a reproducible run supports it. If upstream documentation and code disagree, say so and cite both, as Part 8 does for the P/D sidecar.
3. **Correct.** Fix the article, this repository, or both. Keep the distinction between documentation-derived, static-validated, runtime-validated and experimental artifacts intact; a correction never upgrades a status without new evidence.
4. **Log.** Record substantive corrections in [docs/corrections.md](docs/corrections.md) with the date, the article and section, the correction and the evidence. Update [docs/validation-status.md](docs/validation-status.md) if a status changes.
5. **Acknowledge.** Reply on the issue with what changed and where. Credit the reporter in the corrections log only if they agree to it.

Reports that cannot be verified stay open with a note on what evidence would settle them.

## Pull requests

Small, focused pull requests are welcome. Before you open one:

- Run `scripts/validate.sh` and include its summary in the description. It needs no cloud account and no GPU.
- Keep the provenance header at the top of every artifact accurate. If you change an "as published" file, it is no longer as published: change its form to "derived" and say what changed.
- Do not add benchmark numbers to the result templates. If you have measured results you want to share, open an issue first so that we can agree on how to record the environment and the evidence.
- Do not add files that look functional but are not, such as empty scaffolding or untested manifests without an "experimental" status.
- Pin every new version, image, action or chart, and add it to [docs/compatibility-matrix.md](docs/compatibility-matrix.md).

## What CI checks

The `validate` workflow runs on every pull request: YAML and JSON parsing, shell syntax and lint (scripts and the `bash` blocks in Markdown), Markdown lint, link checks, kubeconform against the pinned CRD schemas, inference-perf's config loader, PromQL parsing, a check that the result templates hold no numbers, workflow lint and secret scanning. [docs/validation-status.md](docs/validation-status.md) describes each check and what it does not cover.
