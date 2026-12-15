# kv-lease-expiry (GPU only)

> **Provenance.** Form: composed for DI-OPERATE-01 (M5) from Part 11, Test 3 injection B, split into its own fault. Source: [failure contract](../failure-contract.yaml) `kv-lease-expiry`; lease default and metric names as cited in Part 10 from vLLM v0.34.0 `docs/features/nixl_connector_usage.md` (B1 executes v0.35.0; re-check before running). Validation status: design; never run.

Read [README.md](README.md) first.

## Why this one is never automated

The injection stops the engine process (`SIGSTOP`). A stopped process stays stopped if the operator's session, the runner or the host goes away, so no EXIT trap can be trusted to resume it. This exercise runs only in a disposable lab, with an independent expiry armed **before** the stop.

## Prerequisites

- The exact B1 composition, P/D, NIXL confirmed loaded.
- An independent expiry: a Kubernetes Job in the lab namespace, created first, that sleeps for the declared hold plus a margin and then sends `SIGCONT` to the prefill container's PID 1 through `kubectl exec`, using a dedicated service account allowed only `pods/exec` on that one Pod. Record the Job's name in the evidence.
- The prefill container starts vLLM with `exec`, so PID 1 is vLLM (Part 11's note on the preset).

## Procedure

1. Record `kv_lease_duration` from the effective engine configuration (default 30 s per the v0.34.0 docs) and choose a hold longer than it.
2. Arm the expiry Job. Verify it is running.
3. Under load, stop the prefill process and record the time. After the hold, resume it (the expiry Job resumes it if the operator does not).
4. Record, with the typed client, `vllm:nixl_num_kv_expired_reqs` and `vllm:nixl_num_notifications_after_expiry` on the prefill Pod (both counter spellings). Correlate the expired requests with the requests in flight on that Pod.
5. Search the prefill logs for "Potentially invalid KV blocks".

## Reading the result

- Expired requests rising proves the expiry. It is not a failure by itself.
- **Any** notification after expiry is an integrity-risk event: treat it as an incident (contain by draining the affected generation, preserve logs and metrics, identify engine and connector versions, scope the affected requests). It is a correctness-risk signal, not a demonstrated wrong answer; do not claim corruption without evidence.
- A longer lease that makes the counter stay at zero is not proof that the race is fixed.

## Teardown

Confirm the process runs (`SIGCONT` sent, Pod Ready), delete the expiry Job and its service account, then the common teardown in [README.md](README.md).
