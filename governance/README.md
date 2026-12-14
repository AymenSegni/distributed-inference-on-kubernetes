# Inference data governance (Part 14)

Three tools for findings F07, F22, F23 and the governance side of F24: the extended data inventory with explicit deletion semantics, the tenant placement check, and the synthetic telemetry marker harness.

Provenance: composed for DI-OPERATE-01 (M8). Validation status: static-validated by the unit tests in [tests/](tests/). Nothing here has read a running cluster, project or log bucket. This is engineering, not legal advice; legal and compliance requirements are owner decisions.

## Entry point

```bash
scripts/test-governance.sh                        # every offline test (from the repository root)
uv run --directory governance --frozen --python 3.12 python -m govtools inventory
uv run --directory governance --frozen --python 3.12 python -m govtools placement
uv run --directory governance --frozen --python 3.12 python -m govtools markers generate --plan telemetry-markers/plan.example.yaml --out markers.json
```

Exit codes: 0 PASS, 1 FAIL, 2 usage or input error, 3 INCONCLUSIVE.

## Data inventory and deletion semantics

[data-inventory.yaml](data-inventory.yaml) keeps Part 14's fifteen rows and adds Cloud Storage live objects, noncurrent versions, soft-deleted objects, locks and holds, replicated copies, disk snapshots, Backup for GKE, kubelet log files, Redis AOF and RDB files, OpenRL rollouts and checkpoints, the golden set, evaluation outputs, judge traffic, replay records, the picker index and managed metrics. Each row names an owner role, access, processing and storage location, retention policy, invalidation, deletion, the strongest assurance this stack can give, a verification step and exceptions.

The `operations` list separates what each action establishes from what it does not:

| Operation | Establishes | Does not establish |
| --- | --- | --- |
| Salt rotation | New requests stop reusing old blocks | That old blocks are gone |
| Pod replacement | Old process state is unavailable to serving | Memory sanitization, or deletion of any persistent copy |
| PVC deletion | The volume is deleted through the provider API (reclaim policy Delete) | Deletion of snapshots or backups, block erasure |
| Object deletion | The live object is unreadable | Removal of noncurrent versions or the soft-deleted copy |
| Soft-delete expiry | The provider deletes the object permanently | Erasure timing or method |
| Secure physical erasure | Nothing this stack can perform or verify | Any claim |

Cloud Storage facts come from Google's [soft delete](https://cloud.google.com/storage/docs/soft-delete) page, read 14 December 2026: soft delete is on by default for supported buckets with 7 days' retention, configurable from 3 to 90 days or 0 to disable, a changed retention applies only to later deletions, lifecycle deletions become soft-deleted (or noncurrent under versioning), and lifecycle rules do not touch soft-deleted objects. Effective settings stay `null` until an owner records them from the running project.

`python -m govtools inventory` checks the schema, the presence of every required row, that no row or operation claims physical erasure, and that the wording carries no unconditional deletion promise such as "the only purge".

## Placement

[placement/policy.yaml](placement/policy.yaml) states each tenant's requirements; [placement/routing.yaml](placement/routing.yaml) states which pool each tenant's route targets. The checker derives each pool's cache tiers and logging from its `LLMInferenceService` manifest, not from labels: only the GPU cache and `OffloadingConnector` with `CPUOffloadingSpec` count as volatile, and every other connector fails a volatile-only tenant closed. It rejects `contract-review` traffic on the shared pool (it needs a dedicated pool, has no plaintext NIXL transfer, and no API deletes one tenant's blocks from a shared cache), per-request flags used for deployment-wide properties, KV events, request or DEBUG logging, development endpoints and unreadable `valueFrom` arguments. `--httproutes FILE` reads routes labeled `governance.dik8s.io/tenant` instead of the table. KServe presets merged after admission stay outside its view, as Part 14 says.

## Telemetry marker harness

`python -m govtools markers` implements spec 11.2. `generate` writes one random test marker and one control marker per request path. `send` puts the test marker in the prompt and the control marker in the query string; it refuses to run without `--lab-confirm` and a host matched by an explicit `--allowed-host`, and has never been run. `scan` searches exported sink files (keys, values and span names) for every marker. A leak is FAIL. A missing or empty sink, no record in the window, an absent positive control or an unsent path is INCONCLUSIVE, so the check cannot pass without telemetry. Evidence records hold locations, never record content. [telemetry-markers/plan.example.yaml](telemetry-markers/plan.example.yaml) shows the export commands.

## Dependencies and pins

Python 3.12 through uv: `jsonschema==4.25.1`, `PyYAML==6.0.2`, `pytest==8.4.2`; transitive pins in [uv.lock](uv.lock). Schemas: [data-inventory](../schemas/data-inventory.schema.json), [placement-policy](../schemas/placement-policy.schema.json), [telemetry-marker-plan](../schemas/telemetry-marker-plan.schema.json).

## Cost and cleanup

None offline. `uv` creates `.venv/` here (gitignored). A lab `send` run would send synthetic requests to the gateway you name and write `markers.json`; delete that file and your exports afterwards.
