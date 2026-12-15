# kv-handshake-failure (GPU only)

> **Provenance.** Form: composed for DI-OPERATE-01 (M5) from Part 11, Test 3 injection A, and Part 8's NetworkPolicy exercise, split into its own fault. Source: [failure contract](../failure-contract.yaml) `kv-handshake-failure`. Validation status: design; never run.

Read [README.md](README.md) first: approval, disposable lab, sandbox identity, cost controls and teardown apply.

## What it proves

A new NIXL handshake from a decode Pod to a prefill Pod's side channel (TCP 5600) is blocked while HTTP on 8000 stays open, and the decode side either recomputes (B1, `kv_load_failure_policy: recompute`) or returns an explicit error (B0, `fail`). It does not prove anything about RDMA fabrics: a NetworkPolicy filters only the pod network.

## Prerequisites

- An enforcing CNI, verified on this cluster (Part 8's check: Dataplane V2 or Calico enabled for nodes and control plane). An accepted NetworkPolicy proves nothing on its own.
- The **effective** policy set analysed first. NetworkPolicies are additive: Part 8's `block-nixl.yaml` cannot revoke a broader allow from Part 9 that selects the same Pods. If any policy allows 5600 to the prefill Pods, this exercise needs a lab-only variant of that policy, never an edit of the production one.
- P/D on the exact B1 image in both roles, NIXL confirmed loaded in the image (`nixl_in_image` is `unverified` in the B1 lock).

## Procedure

1. Record the effective policies selecting the prefill Pods and a probe from a decode Pod to a prefill Pod on 8000 and 5600 (both open).
2. Apply a temporary, scoped policy that leaves 8000 open and does not allow 5600 from decode Pods, after confirming no other policy allows it. Label it `di-operate/run-id=<run-id>`.
3. Probe again: 8000 open, 5600 refused. Without this proof the run stops.
4. Delete one decode Pod so its replacement must perform a new handshake; wait for it to be Ready.
5. Under the documents load profile, record `vllm:nixl_num_failed_transfers` (both spellings, with and without `_total`) on the new decode Pod with the typed client: an empty result is missing, not zero.
6. Record client outcomes per request with the SSE classifier: with `fail`, expect HTTP 500 or an error event followed by `[DONE]`; with `recompute`, successful answers with higher TTFT.
7. Delete the temporary policy, probe 5600 again, and confirm transfers succeed.

## Pass, fail and what stays open

- **Pass:** proof in step 3, failed transfers observed on the new decode Pod, every client request either recomputed or reported as an explicit error, connectivity restored.
- **Fail:** a silent 200 whose output differs from a reference run, or a client failure with `recompute` configured.
- **Open:** whether `recompute` behaves the same through `MultiConnector` as through `NixlConnector` alone.

## Teardown

Delete the temporary policy by its label, verify the probe, then the common teardown in [README.md](README.md).
