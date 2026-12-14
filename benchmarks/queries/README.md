# PromQL queries and recording rules

The queries from Parts 3, 5 and 7, and the corrected Part 13 recording rules with their unit tests.

| File | Used in | Form |
| --- | --- | --- |
| [prefix-cache-hit-rate.promql](prefix-cache-hit-rate.promql) | Parts 3, 5 and 6 | As published |
| [prefill-decode-ratio.promql](prefill-decode-ratio.promql) | Part 7, Step 1 | As published |
| [finops-rules.yaml](finops-rules.yaml) | Part 13, GPU idle cost | Derived: corrected (see its header) |
| [tests/finops-rules.test.yaml](tests/finops-rules.test.yaml) | promtool unit tests for the corrected rules | Composed |
| [tests/part13-as-published.test.yaml](tests/part13-as-published.test.yaml) | Tests that reproduce the published rules' defects | Composed |
| [tests/fixtures/part13-finops-rules.as-published.yaml](tests/fixtures/part13-finops-rules.as-published.yaml) | The published rules, kept as a regression fixture; never deploy | As published |

## What changed in the Part 13 rules

The published `support:vllm_idle_replicas` and `support:gpu_not_serving` end in `or vector(0)`, so a broken scrape reads as zero idle replicas, and every billed GPU as not serving. The tests in `part13-as-published.test.yaml` show this, plus three counting errors: duplicate kube-state-metrics replicas double `support:gpu_billed`, a tensor-parallel engine counts one GPU instead of two, and OpenRL's pool is counted as the support assistant's bill.

The corrected rules count GPUs from each pod's GPU request, restrict capacity to the support pool, collapse duplicate scrapes, require fresh telemetry and at least 48 samples over 15 minutes before calling a replica idle, and publish `support:finops_telemetry_state{state="ok"|"unknown"}`. When the state is unknown, `support:vllm_idle_replicas`, `support:vllm_idle_gpus` and `support:gpu_not_serving` are absent, and `support:finops_telemetry_problem` says why. The same missing-data rule applies to the Part 10 and Part 11 queries; those live in `operations/`.

Before deploying, check the deployment-specific values in the rule file's header: kube-state-metrics needs `metricLabelsAllowlist` for the node-pool label (the chart default is empty), and the pool name, job label and scrape interval must match your cluster.

## Run the tests

```bash
scripts/test-finops.sh
```

It uses `$PROMTOOL` if set. Otherwise it downloads the Prometheus 3.16.0 release archive once into `.tools/prometheus-3.16.0/`, checks its SHA-256 against the value published in the release's `sha256sums.txt` (Linux amd64 and macOS arm64 are pinned), and extracts only `promtool`. `.tools/` is already in `.gitignore`. Delete it to clean up.

Validation status: static-validated with promtool 3.16.0. Nothing here has run against a live Prometheus.
