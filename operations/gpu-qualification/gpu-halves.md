# GPU halves of the CPU-tier exercises

> **Provenance.** Form: composed for DI-OPERATE-01 (M5). Source: [failure contract](../failure-contract.yaml), the `gpu` tier of each exercise below. Validation status: design; never run.

Read [README.md](README.md) first. Each exercise below has a CPU-tier adapter or contract entry; its GPU half re-runs the same fault on the exact B1 GPU composition, adds what only hardware shows, and is recorded separately (`environment.kind: gpu-lab`). The CPU adapters' assertions apply unchanged unless a line below adds to them. The CPU runner refuses the GPU tier today, so an operator follows the adapter's phases by hand and records the same evidence files.

| Exercise | Adds on GPU |
| --- | --- |
| `picker-unavailable` | Part 9's gateway in front (authenticated synthetic tenant); the client-visible status on the production route type. |
| `picker-leader-loss` | Leader and follower on different nodes and zones; placement recorded; switchover under real load. |
| `picker-index-cold` | Prefix-cache hit rate, `rate(vllm:prefix_cache_hits_total[1m]) / rate(vllm:prefix_cache_queries_total[1m])`, read with the typed client, and its recovery time: Part 10's empty lower bound. |
| `picker-events-interrupted` | Hit-rate impact under precise routing; no assumed decline. |
| `prefill-active-loss` | Decode health after the replacement prefill Pod is Ready: 50 documents with zero errors and zero decode restarts (Part 11). On the preset image expect the stale NIXL agent hazard. |
| `generation-mismatch` | KV transfer isolation between generations; same-generation transfers succeed; cutover and rollback with zero cross-generation pairings. |
| `prometheus-unavailable` | Load-driven replica counts, so `currentReplicasIfHigher` is exercised above the fallback count. |
| `prometheus-metric-missing` | As the CPU contract, with real vLLM series. |
| `stream-interrupted` | vLLM's own error framing (error event, then `[DONE]`) when its drain times out. |
| `pod-drain` | vLLM's `--shutdown-timeout` drain inside the preset's 60 s grace period. |
| `rolling-drain` | Surge capacity on GPU nodes and generation isolation during the rollout. |

## Evidence specific to the GPU tier

- Effective image IDs of both roles and the NIXL and driver versions inside them.
- For state correctness: request and transfer correlation, cache ownership and connector observations. Temperature zero alone is neither proof of equivalence nor evidence of corruption, and identical outputs do not prove identical state.

## Teardown

As in [README.md](README.md).
