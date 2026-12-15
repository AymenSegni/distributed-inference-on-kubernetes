# Benchmarks

The benchmark procedures from Parts 5 to 7, with the inference-perf configurations, the PromQL queries, and empty templates for your own results; and Part 13's cost worksheet and recording rules.

## No results are published here

This repository contains no benchmark results, and neither does the series. Your GPUs, your model build and your traffic decide the values, and the only numbers worth comparing are the ones you measure before and after each change. The files in [results-template/](results-template/) are empty on purpose, and CI fails if any of their cells holds a number.

The articles cite a few numbers reported by upstream projects, such as OpenRL's legal-agent pass rates in Part 8. Those stay attributed to their source and appear only in the articles and in [post-training/README.md](../post-training/README.md). None of them is a measurement made for this series.

## Files

| File | Used in | Form |
| --- | --- | --- |
| [configs/chat-baseline.yml](configs/chat-baseline.yml) | Part 5 baseline, Part 5 1.8x test, Part 6 benchmark 1 | As published |
| [configs/documents-baseline.yml](configs/documents-baseline.yml) | Part 5 baseline (documents alone, and mixed) | Composed: the article describes this profile in prose only |
| [configs/chat-many-prefixes.yml](configs/chat-many-prefixes.yml) | Part 6 benchmark 2 | Composed: `chat-baseline.yml` with `num_groups: 8` |
| [configs/chat-sessions.yml](configs/chat-sessions.yml) | Part 6 benchmark 3 | As published |
| [queries/prefix-cache-hit-rate.promql](queries/prefix-cache-hit-rate.promql) | Parts 3, 5 and 6 | As published |
| [queries/prefill-decode-ratio.promql](queries/prefill-decode-ratio.promql) | Part 7, Step 1 | As published |
| [scripts/compute_effects.py](scripts/compute_effects.py) | Part 6, the 2x2 effects | Composed |
| [queries/finops-rules.yaml](queries/finops-rules.yaml) | Part 13, GPU idle cost | Derived: the article's rules, corrected so missing telemetry is unknown, never zero |
| [queries/tests/](queries/tests/) | Part 13 | Composed: promtool unit tests for the corrected rules, and tests that reproduce the published rules' defects |
| [finops/](finops/) | Part 13, cost per successful inference | Composed: versioned worksheet, calculator, input and output schemas, synthetic examples in XTS |
| [results-template/](results-template/) | Parts 5 to 8 | Empty templates |

Every configuration targets inference-perf v0.7.1 and loads in its strict config loader; see [docs/validation-status.md](../docs/validation-status.md).

The cost examples in [finops/](finops/) are synthetic test inputs in `XTS`, the ISO 4217 code reserved for testing. They are not prices and not measurements, and CI's empty-template check does not apply to them. [queries/README.md](queries/README.md) and [finops/README.md](finops/README.md) describe both, and `scripts/test-finops.sh` runs their tests.

## Install inference-perf

inference-perf v0.7.1 needs Python 3.12 or later. Installs it into a virtual environment in the current directory:

```bash
python3.12 -m venv .venv
.venv/bin/pip install inference-perf==0.7.1
```

All configurations send requests to `http://localhost:8001/support/support-assistant`, the port-forward from Part 5, Step 4. Change `server.base_url` if you reach the gateway another way.

## SLO thresholds

Every chat configuration reports goodput against `ttft: 1.0` seconds and `tpot: 0.05` seconds per output token. These are the article's examples. Replace them with your own targets before you compare runs, and keep them identical across every run you compare. The documents profile uses a TTFT-only example target of 30 seconds, chosen for this repository; set your own.

vLLM defines TPOT per request as end-to-end latency minus TTFT, divided by output tokens minus one. Inter-token latency is measured between streamed chunks. They diverge under speculative decoding. Say which tool and which definition you quote.

## Part 5: the baseline

`chat-baseline.yml` uses inference-perf's load sweep. The sweep first sends a burst of requests to find the highest rate the server sustains, then generates five stages from 1 request per second up to that rate, `linear` as the tool's docs recommend. Three details of v0.7.1 to know:

- The docs ([loadgen.md](https://github.com/kubernetes-sigs/inference-perf/blob/v0.7.1/docs/loadgen.md)) describe the saturation burst as 1,000 concurrent requests. The code ([`SweepConfig.num_requests`](https://github.com/kubernetes-sigs/inference-perf/blob/v0.7.1/inference_perf/config/loadgen/config.py)) defaults to 2,000 requests. `chat-baseline.yml` and `chat-many-prefixes.yml` set `num_requests: 2000`. That is the load the code would send anyway, and it no longer depends on the default. Keep one value across every run you compare.
- The code ([`preprocess`](https://github.com/kubernetes-sigs/inference-perf/blob/v0.7.1/inference_perf/loadgen/load_generator.py)) schedules the burst over 5 seconds, so 2,000 requests arrive at 400 per second. `timeout` limits how long it waits for them; it is not a duration of steady load. Every half second, the code samples how fast the number of in-flight requests falls. The saturation point is the `saturation_percentile` of those rates.
- In-flight requests are capped at `num_workers * worker_max_concurrency`. `num_workers` follows the CPUs available to the load generator. A small machine may not reach saturation.

Runs the chat baseline. Sends real load to your service:

```bash
.venv/bin/inference-perf --config_file benchmarks/configs/chat-baseline.yml
```

Then the documents profile, once alone and once at the same time as the chat profile. The article asks for both runs; how to run them together is this repository's suggestion, untested: start the documents run in the background, run the chat sweep in the foreground, and stop the documents run when the sweep ends.

```bash
.venv/bin/inference-perf --config_file benchmarks/configs/documents-baseline.yml

.venv/bin/inference-perf --config_file benchmarks/configs/documents-baseline.yml &
DOCS_PID=$!
.venv/bin/inference-perf --config_file benchmarks/configs/chat-baseline.yml
kill "$DOCS_PID"
```

Record each run in a copy of [results-template/baseline-record.csv](results-template/baseline-record.csv). The Prometheus columns come from `vllm:kv_cache_usage_perc`, the prefix cache queries, `vllm:num_preemptions` and `vllm:num_requests_waiting`.

## Part 5: the 1.8x test

Scales the baseline to two replicas, which needs a second GPU node, and runs the same chat load. The article says to scale the node pool first or let the cluster autoscaler add a node; the `resize` line below is this repository's command for the first option. The second node bills until you resize the pool down or delete it:

```bash
gcloud container clusters resize CLUSTER_NAME \
  --location CONTROL_PLANE_LOCATION \
  --node-pool h100-pool \
  --num-nodes 2

kubectl patch llmisvc support-assistant -n support --type merge -p '{"spec":{"replicas":2}}'
kubectl rollout status deployment/support-assistant-kserve -n support

.venv/bin/inference-perf --config_file benchmarks/configs/chat-baseline.yml
```

Compare the highest rate that meets both targets with one replica and with two. If two replicas give less than about 1.8 times the goodput of one, the next rung is routing. Confirm that the cache is the reason first: compare the prefix cache hit rate between the two runs.

## Part 6: the 2x2 measurement

Apply each cell from [manifests/06-routing-cache/cells/](../manifests/06-routing-cache/cells/) in turn, two replicas throughout, and run all three benchmarks in every cell:

| Benchmark | Configuration | What it shows |
| --- | --- | --- |
| Same load | `chat-baseline.yml` | Cell B against cell A is the 1.8x test again, with routing |
| Many prefixes | `chat-many-prefixes.yml` | Eight system prompts compete for the cache |
| The gap between turns | `chat-sessions.yml` | Conversations with a 60-second gap between turns, which pushes blocks out of HBM |

Record the results in a copy of [results-template/routing-offload-2x2.csv](results-template/routing-offload-2x2.csv), then compute each effect twice and the interaction:

```text
routing effect   = B - A,  and again as D - C
CPU tier effect  = C - A,  and again as D - B
interaction      = (D - C) - (B - A)
```

```bash
cp benchmarks/results-template/routing-offload-2x2.csv my-2x2.csv
# fill in my-2x2.csv with your own measurements, then:
python3 benchmarks/scripts/compute_effects.py my-2x2.csv --metric goodput_rps
```

The script only does arithmetic on the numbers you enter, and refuses to report an effect while any of the four cells for a benchmark is empty. If the two readings of an effect disagree, the changes interact.

### Cache state between runs

The article does not prescribe how to reset the cache between runs. This repository suggests one control, untested: start every run from cold caches, so that no cell inherits blocks from the previous one. Applying a cell that changes the pods' configuration restarts them anyway. When it does not, for example moving from cell A to cell B, restart the vLLM pods yourself before the run:

```bash
kubectl rollout restart deployment/support-assistant-kserve -n support
kubectl rollout status deployment/support-assistant-kserve -n support
```

A restart reloads the model, which takes minutes. Whichever control you choose, apply it to every cell, and write it down with the results.

### Read the router side

vLLM reports what each replica served; the Endpoint Picker reports what it decided, on port 9090 of its Service. The commands are in [manifests/06-routing-cache/README.md](../manifests/06-routing-cache/README.md#read-the-routers-metrics). Metric names changed with the 2026 renames, so list the families your router version exposes instead of relying on a list.

## Part 7: measure again

Re-run the chat, documents and mixed benchmarks from Part 5 against the disaggregated service. Before you apply it, run [queries/prefill-decode-ratio.promql](queries/prefill-decode-ratio.promql) on the mixed benchmark or on a day of real traffic. Record the article's Step 6 questions in [results-template/disaggregation-record.csv](results-template/disaggregation-record.csv). Expect one regression on purpose: with `always-disagg-pd-decider`, every chat turn pays for a remote prefill and a KV transfer it does not need.
