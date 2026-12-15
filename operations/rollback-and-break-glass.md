# Rollback and break-glass for the support assistant

Article: Part 12, Steps 6 and 7. Form: composed for DI-OPERATE-01 (spec 9.3, finding F15). Validation status: design. No step below has run on a cluster; the CPU-lab exercise that covers the containment step is `candidate-stop-service` in [failure-contract.yaml](failure-contract.yaml). Composition: B1 ([registry](../compositions/registry.yaml)).

Part 12 says rollback is a Git revert or a committed stop annotation. That holds for planned changes. It does not hold in two situations this page covers: a change whose effects a revert cannot undo, and an emergency where waiting for a reviewed commit, or for Git itself, is not acceptable.

## Who may do what

| Action | Who | Authorization | Record |
| --- | --- | --- | --- |
| Declare a break-glass incident | On-call service owner or platform owner | Their on-call role; a second person is told before step 2 | Incident record (below), opened first |
| Suspend Argo CD automation for the `support` layer | Platform owner on call | The declared incident | Command, time, actor in the incident record |
| Stop a fleet or change the route by hand | Service owner on call, with the platform owner informed | The declared incident | Same |
| Commit the corrected desired state | Anyone, through normal review | Normal review, marked with the incident ID | The pull request |
| Resume automation | Platform owner | The merged pull request and a clean diff | Same |

The audit trail is the incident record plus the Kubernetes audit log for the `argocd` and `support` namespaces. Do not turn the audit log off during an incident.

## Classify the rollback before you start

A Git revert restores the desired state. Whether it restores the service depends on what the change touched:

| What changed | Rollback is | Why |
| --- | --- | --- |
| Route, weight, stop annotation (class `route-only`) | Reversible | Only the HTTPRoute changes, and the known-good fleet still runs |
| Role resources, scaling bounds, non-generation env (class `in-place`) | Reversible | A rolling update back; needs the same spare GPU as the forward change |
| Picker configuration (class `picker-recreate`) | Reversible, with an outage | The revert recreates the picker again |
| Engine image, model or tokenizer revision, adapter, connector configuration | Rebuild-required | The old generation must be started as its own fleet, or stopped, replaced and started; caches start cold |
| Adding or removing `spec.prefill` (class `stop-apply-start`) | Rebuild-required | Stop, apply, start again, with the declared downtime |
| CRD version change, storage version migration, controller upgrade | Possibly destructive | A revert may not convert stored objects back; qualify the way back in staging first (Part 12, worked example, step 6) |
| Data written by the service (a filesystem KV tier, if one is ever added) | Destructive to undo | Invalidate or delete it explicitly; B1 has none |

If the change is rebuild-required or possibly destructive, the fastest safe rollback is usually to move traffic back to the known-good generation, not to revert. That is why generation-changing releases keep the old fleet until the new one is accepted ([change-classes.yaml](change-classes.yaml), class `route-only`).

## Emergency containment

Use this when a release is serving wrong or unsafe output, or when a security control failed open, and a reviewed commit cannot land fast enough. The steps need the Kubernetes API, not Git, so they work during a Git or Argo CD repository outage.

Set the context and names first. The commands read them from variables:

```bash
# shellcheck disable=SC2034 # read by the commands in the steps below
CTX=REPLACE_WITH_PRODUCTION_CONTEXT
UNSAFE=support-assistant-NEW_GENERATION   # the LLMInferenceService to remove from traffic
INCIDENT=REPLACE_WITH_INCIDENT_ID
```

### 1. Open the incident record

Write down the incident ID, who declared it, the time, the symptom and the generation suspected. Every later step appends to it.

### 2. Suspend reconciliation, scoped to the support layer

Self-heal would undo any manual change within seconds, and the app of apps would undo a change to a child Application. Suspend the bootstrapped root first, then the `support` layer. Other layers keep reconciling:

```bash
kubectl --context "$CTX" -n argocd patch application platform-root --type merge \
  -p '{"spec":{"syncPolicy":{"automated":null}}}'
kubectl --context "$CTX" -n argocd patch application support --type merge \
  -p '{"spec":{"syncPolicy":{"automated":null}}}'
kubectl --context "$CTX" -n argocd annotate application support \
  "break-glass.example.com/incident=$INCIDENT" --overwrite
```

### 3. Capture evidence before you remove anything

Stopping a fleet deletes its pods and their logs. Save them first, into access-controlled storage, because logs may hold request metadata:

```bash
OUT="incident-$INCIDENT"
mkdir -p "$OUT"
kubectl --context "$CTX" -n support get llminferenceservice "$UNSAFE" -o yaml > "$OUT/llmisvc.yaml"
kubectl --context "$CTX" -n support get pods -l "app.kubernetes.io/name=$UNSAFE" -o yaml > "$OUT/pods.yaml"
for pod in $(kubectl --context "$CTX" -n support get pods -l "app.kubernetes.io/name=$UNSAFE" -o name); do
  kubectl --context "$CTX" -n support logs "$pod" --all-containers --timestamps > "$OUT/${pod#pod/}.log"
done
kubectl --context "$CTX" -n support get events --sort-by=.lastTimestamp > "$OUT/events.txt"
```

[incident-response.md](incident-response.md) lists what else to keep when the cause may be a KV integrity problem.

### 4. Remove the unsafe generation from traffic

With generation-isolated fleets, stop the unsafe member. KServe v0.21.0 omits a stopped member from the route and deletes its workloads:

```bash
kubectl --context "$CTX" -n support annotate llminferenceservice "$UNSAFE" \
  serving.kserve.io/stop=true --overwrite
```

Never set a weight to 0 instead: KServe's own code stops members because a weight-0 backend still leaks traffic on Envoy Gateway. If there is no known-good fleet to fall back to, stop the only service and accept the outage; serving known-wrong output is worse.

### 5. Verify containment

- The stopped service's pods are gone: `kubectl --context "$CTX" -n support get pods -l "app.kubernetes.io/name=$UNSAFE"` returns nothing.
- The route no longer references the stopped member's InferencePool.
- Requests through the gateway succeed from the known-good fleet, or fail cleanly if none exists.

### 6. Make Git agree, then resume

Commit the same change you made by hand (the stop annotation, the route), referencing the incident ID, through normal review. When it is merged, check that Argo CD shows no diff for `support`, then resume automation, child first:

```bash
kubectl --context "$CTX" -n argocd patch application support --type merge \
  -p '{"spec":{"syncPolicy":{"automated":{"prune":false,"selfHeal":true}}}}'
kubectl --context "$CTX" -n argocd patch application platform-root --type merge \
  -p '{"spec":{"syncPolicy":{"automated":{"prune":false,"selfHeal":true}}}}'
```

Close the incident record with the pull request link and the time automation resumed.

## After the incident

- Keep the known-good generation and its evidence until the cause is understood.
- Do not delete the stopped `LLMInferenceService`; its spec is evidence of what ran.
- Before the fixed generation takes traffic again, it goes through the release gate like any change: `operations/release-gate` must answer PROMOTE_ELIGIBLE for its classes, with fresh evidence on the new lock.
- Test this procedure in the CPU lab before relying on it: suspend, stop a candidate fleet, verify, commit, resume, and record what did not behave as written here.
