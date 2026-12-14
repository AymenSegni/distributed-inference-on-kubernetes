# spot-node-interruption (GPU only, cloud action)

> **Provenance.** Form: composed for DI-OPERATE-01 (M5) from Part 11, Test 5. Source: [failure contract](../failure-contract.yaml) `spot-node-interruption`; Google Cloud, Simulate a host maintenance event and Spot VMs on GKE, as cited in Parts 10 and 11 (read 13 December 2026). Validation status: design; never run.

Read [README.md](README.md) first. This procedure acts on a cloud VM. It needs explicit owner approval for each run and never runs from CI.

## What it can and cannot prove

`gcloud compute instances simulate-maintenance-event` forces a Spot VM to preempt. Google's documentation does not say that a simulated event delivers the same notice and shutdown as a real reclaim, so a pass is a strong hint, not proof of real-reclaim behavior. A cloud interruption cannot be undone by restoring a Kubernetes object: the "restore" is the fleet's own recovery.

## Prerequisites

- Owner approval naming the project, zone, node pool and the maximum number of interruptions.
- The target verified before acting: the node belongs to the lab cluster, is labelled Spot, and runs exactly one serving Pod of the role under test. Record the node name, instance name, zone and Pod placement.
- `minReplicas` of 2 for the role, and the node shutdown setting recorded (default: 30 s total, 15 s for regular Pods; up to 120 s where GKE allows). Those are allowances, not guarantees.

## Procedure

Set the placeholders from the verified target; they are never defaulted:

```bash
PROJECT_ID="${PROJECT_ID:?set the approved lab project}"
ZONE="${ZONE:?set the zone of the verified node}"
INSTANCE="${INSTANCE:?set the instance name of the verified node}"

gcloud compute instances describe "${INSTANCE}" --project="${PROJECT_ID}" --zone="${ZONE}" \
  --format="value(scheduling.provisioningModel,labels)"
```

Continue only if the provisioning model is `SPOT` and the labels identify the lab cluster. Then, under load, with the request recorder running:

```bash
gcloud compute instances simulate-maintenance-event "${INSTANCE}" --project="${PROJECT_ID}" --zone="${ZONE}"
```

Record the provider operation, the node becoming NotReady or deleted, the Pod's termination, whether vLLM logged its drain before the node went away, the streams cut (classified per request), the replacement Pod's start and readiness, and the time until goodput meets Part 10's recovery rule.

## Pass and fail

- **Pass:** cut streams are no more than the streams in flight on that node; no cut stream is counted as success; both roles keep serving with the replica floor; goodput recovers within the declared objective.
- **Fail:** a role emptied, or goodput not recovered within the objective. With the default node shutdown, expect vLLM not to drain (Part 10, source-derived); record what happens.

## Teardown

Confirm the replacement node and Pods are Ready and no orphaned disks or addresses remain, then the common teardown in [README.md](README.md).
