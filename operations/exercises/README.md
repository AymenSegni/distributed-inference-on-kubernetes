# Failure exercise adapters

> **Provenance.** Form: composed for DI-OPERATE-01 (M5). Each adapter implements one exercise of [operations/failure-contract.yaml](../failure-contract.yaml) and replaces the corresponding shell exercise published in Part 11. Object names, labels and lease names come from KServe v0.21.0 and llm-d-router v0.10.0 source, re-read on 14 December 2026. They are cited in each file and in `failure_runner/workload.py`. Validation status: **static-validated**: each adapter runs its whole lifecycle in simulated time against a fake cluster ([tests/test_adapters.py](../failure-runner/tests/test_adapters.py), [tests/test_lifecycle.py](../failure-runner/tests/test_lifecycle.py)). None has run on a cluster.

Entry point: these modules are not run directly. `failure-runner run` loads only the module the contract names for an exercise, only from this directory, and records the module's SHA-256 with the result. See [operations/failure-runner/README.md](../failure-runner/README.md).

## Implemented for the CPU tier

| Adapter | Fault | Independent proof | Needs in the lab |
| --- | --- | --- | --- |
| [picker_unavailable.py](picker_unavailable.py) | Picker Deployment scaled to 0 | Zero ready picker Pods and zero ready endpoints on the Service the InferencePool names, in every sample | `spec.router.scheduler.replicas` unset, so the scale-down persists |
| [picker_leader_loss.py](picker_leader_loss.py) | Lease-holding picker Pod deleted | Holder Pod terminating, then another live Pod holding the lease | `scheduler.replicas` of 2 or more, `--ha-enable-leader-election` |
| [prometheus_unavailable.py](prometheus_unavailable.py) | Prometheus resource patched to 0 replicas | No Prometheus Pod, and the Prometheus API not answering the runner's own client | KEDA and the service's ScaledObjects, one Prometheus resource, `PROMETHEUS_URL` |
| [stream_interrupted.py](stream_interrupted.py) | Serving Pod with active streams deleted with a 1 s grace period | Victim chosen from streams actually in flight; Pod terminating or gone by UID | 2 or more workload replicas, `POD_NAME` in the simulator container, streams of at least 10 s |
| [pod_drain.py](pod_drain.py) | Serving Pod with active streams deleted with its own grace period | As above; the drain lifecycle is timed from observed events | As above |

When a prerequisite is missing, the adapter reports NOT_RUN and gives the reason. That holds the gate for a required exercise. It never reports a pass it could not test.

## Declared but not implemented

Every other exercise in the contract carries a status and a reason: `not-implemented` (CPU tier, no adapter yet), `procedure` (GPU tier, in [operations/gpu-qualification/](../gpu-qualification/README.md)), `blocked` (no qualified gateway supports it), or `not-applicable` (no composition has the dependency). Run `failure-runner plan --composition B1 --tier cpu` for the current list. On 14 December 2026, 20 required CPU exercises have no adapter: `prometheus-metric-missing`, `candidate-stop-service`, `storage-invalid-revision` and the hardened-stack exercises, among others. Each of them produces NOT_RUN.

## Writing a new adapter

Subclass `failure_runner.adapter.Adapter`, set `exercise_id`, expose it as `ADAPTER`, and declare it in the contract as `status: implemented` with its profile and assertions. The runner checks that:

- the adapter registers a compensation before each mutation, or the mutation is refused;
- mutations go through `ctx.kube.operate` with a typed operation;
- it returns exactly one result per declared assertion other than the runner's recovery and RTO assertions. A missing or undeclared result is an ERROR.

Use the fakes in `operations/failure-runner/tests/fakes.py` to cover the normal path and at least one failing path before the adapter is marked implemented.

## Cost and cleanup

Reading or testing the adapters costs nothing. They mutate only an allowlisted disposable cluster. Each one restores what it changed, or verifies that the controller has replaced what it deleted, and the record says whether that cleanup was verified.
