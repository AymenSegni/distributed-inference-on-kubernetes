# Incident response: KV integrity-risk events

Articles: Part 10 (KV transfer failures, notifications after lease expiry, prefill and decode on different versions) and Part 12. Form: composed for DI-OPERATE-01 (spec 6.1). Validation status: design. Nothing here has run; the GPU exercises it refers to (`kv-lease-expiry`, `kv-handshake-failure`, `generation-mismatch`) are procedures in [failure-contract.yaml](failure-contract.yaml) that no GPU lab has executed. Composition: B1.

## What counts as an integrity-risk event

A KV integrity-risk event is any sign that a decode pod may have used KV blocks that were not the ones computed for its request. Part 10 names two ways this can happen on the pinned stack: a KV transfer notification that arrives after the lease on those blocks expired, and prefill and decode running different generations (engine, model, tokenizer, adapter or connector configuration).

Treat the event as one of three severities, and do not downgrade without evidence:

| Severity | Meaning | Default containment |
| --- | --- | --- |
| Integrity risk | The signal occurred; no wrong output is confirmed | Contain the affected generation; investigate |
| Incorrect output observed | A response is known or very likely wrong because of the KV path | Contain; treat responses in the window as unreliable |
| Possible confidentiality exposure | Blocks may have crossed tenants (a request of one tenant decoded with KV computed for another) | Contain; involve the security owner at once; assume exposure until scope says otherwise |

A cache salt per tenant reduces cross-tenant prefix reuse in the router and in vLLM; it is not isolation. Only separate pools or fleets per tenant give process and cache separation.

## Containment

Follow [rollback-and-break-glass.md](rollback-and-break-glass.md), steps 1 to 5, with these choices:

1. Capture evidence first (below). Stopping a fleet deletes the pods and their logs.
2. Stop the affected generation's `LLMInferenceService`. If the only fleet is affected, stop it and accept the outage.
3. If confidentiality exposure is possible, route the `contract-review` tenant nowhere until scope is known: remove its authorization rule from `support-apps` by hand (break-glass) rather than send it to an unqualified path.
4. Do not "fix" the event by raising a lease or timeout. A longer lease is not proof that a race is gone; it changes when the race shows.

## Scope assessment

Record each item with its source:

- Time window: first and last signal, from pod logs and metrics.
- Pods and roles: which decode and prefill pods were involved, and their nodes.
- Generations: whether the pods shared every generation field (see version identification).
- Tenants: the router's request counter carries `fairness_id` (router v0.10.0, `llm_d_epp_request_total`), which bounds which tenants sent traffic in the window. Part 14's rules disable request logging, so individual affected requests usually cannot be listed. Say so in the report rather than estimate.
- Outputs: whether any response in the window is known to be wrong, and how that is known.

## Evidence protection

Keep, in access-controlled storage, with the incident ID:

- the pod logs captured before containment (all containers, timestamps), events, and `kubectl get -o yaml` of the `LLMInferenceService`, its Deployments and pods;
- metrics for the window from Prometheus (router counters, vLLM KV and NIXL series as the pinned versions name them);
- the Argo CD revision synced at the time, and the Git commit;
- the verifier receipt (`/work/receipt.json` written by `fetch-and-verify`) from each affected pod, if the pod still exists, or from the stopped spec's last known state.

Treat all of it as potentially containing tenant data. Do not attach it to public issues.

## Version identification

Establish exactly what ran, from the cluster, not from Git alone:

```bash
CTX=REPLACE_WITH_PRODUCTION_CONTEXT
kubectl --context "$CTX" -n support get pods -l app.kubernetes.io/name=support-assistant \
  -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.metadata.labels.llm-d\.ai/role}{"\t"}{range .status.containerStatuses[*]}{.name}={.imageID}{" "}{end}{"\n"}{end}'
```

Compare per pod: the running image ID (not the tag) of `main`, the model revision in the verifier receipt, the `--kv-transfer-config` in `VLLM_ADDITIONAL_ARGS`, and the composition lock hash of the release that deployed it. A mismatch between a prefill and a decode pod confirms a mixed-generation event.

## Reporting

- Internally: the security owner for any possible confidentiality exposure; the service and platform owners always.
- Tenants: whether and how to notify is a decision for the security owner under your contractual and regulatory obligations; record the decision and its basis.
- Upstream: if the cause is a defect in vLLM, NIXL, llm-d or KServe, report it through that project's published security process, with a reproduction that holds no tenant data.

## Before traffic returns

- Fix the cause, or prove the trigger cannot recur on the generation you restart.
- Re-run the GPU exercises `kv-lease-expiry`, `kv-handshake-failure` and `generation-mismatch` on the exact composition, and pass the release gate for production. A CPU-lab pass does not satisfy them.
- Record in the incident what was observed, what was inferred and what stayed unknown.
