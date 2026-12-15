# GPU qualification procedures

> **Provenance.** Form: composed for DI-OPERATE-01 (M5). Source: [operations/failure-contract.yaml](../failure-contract.yaml) and the mission specification, sections 8.1 and 16 (gate G6). Validation status: design. None of these procedures has run. Nothing in this directory executes on its own, and CI never runs it.

These are read-only procedures for the failure exercises that only real hardware can settle, and for the GPU halves of exercises the CPU tier also covers. A CPU-tier PASS never satisfies one of them: the simulator has no NIXL, no real KV cache, no vLLM drain and no meaningful latency.

| File | Exercises |
| --- | --- |
| [kv-handshake-failure.md](kv-handshake-failure.md) | `kv-handshake-failure` (GPU only) |
| [kv-lease-expiry.md](kv-lease-expiry.md) | `kv-lease-expiry` (GPU only) |
| [spot-node-interruption.md](spot-node-interruption.md) | `spot-node-interruption` (GPU only, cloud action) |
| [gpu-halves.md](gpu-halves.md) | GPU halves of `picker-unavailable`, `picker-leader-loss`, `picker-index-cold`, `picker-events-interrupted`, `prefill-active-loss`, `generation-mismatch`, `prometheus-unavailable`, `prometheus-metric-missing`, `stream-interrupted`, `pod-drain`, `rolling-drain` |

## Before any GPU procedure

Every procedure here needs all of the following, recorded in the run's evidence directory before the first mutation:

1. **Owner approval.** The repository owner approves the specific run in writing: composition (B1, or B3 as a separate qualification), exercises, lab project, budget ceiling and end time. A GPU run without that approval does not happen. Approval is per run, not standing.
2. **A disposable lab.** A cluster that serves no users and holds no real prompts, created for qualification, with the exact B1 lock applied (`compositions/b1-operating-target.lock.yaml`). Part 9's production gateway and tenants are never a target.
3. **Sandbox identity.** The same markers the CPU runner checks: the `di-operate-sandbox` ConfigMap in `kube-system` with `disposable: "true"` and a `cluster-id`, and an allowlist entry with `environment_kind: gpu-lab` that names the cluster-id, the `kube-system` UID and the permitted namespaces. `failure-runner run` refuses the GPU tier today; the procedures are executed by hand by an operator.
4. **Cost controls.** A budget alert on the lab project at the approved ceiling, a node pool with a hard maximum node count, Spot where the exercise allows it, and a written end time after which the teardown runs whatever the state of the exercise.
5. **Credentials.** A short-lived identity scoped to the lab project, held by the operator, never placed in the cluster or in CI. No cloud credentials inside the cluster (Part 11's callout).
6. **Evidence.** The same layout as the runner's: `results/<run-id>/B1/<exercise-id>/` with the environment (effective image IDs, node and zone placement, driver and NIXL versions), events, proof, request outcomes, metric readings with their typed status, cleanup and the verdict. Use `schemas/evidence-result.schema.json` with `environment.kind: gpu-lab` and `validation_scope: gpu-validated` only when the exercise passed on the exact composition.

## Teardown, for every procedure

1. Undo the injection named in the procedure and verify its postcondition.
2. Delete the lab cluster and every resource the run created, by the labels the run applied.
3. Confirm in the cloud console or CLI that no node, disk, load balancer or IP address from the run remains.
4. Record the teardown time and the final cost reading in the evidence.

## Status

Every exercise in this directory is `procedure` in the failure contract. Required GPU exercises without a recorded run are NOT_RUN and hold production promotion (gate G6). They do not block a clearly scoped tutorial publication.

## Cost and cleanup

Reading these files costs nothing. Executing them creates paid GPU resources, which only an approved run may do; the teardown above is mandatory.
