# Design: from an OpenRL adapter to the support assistant

Status: **Experimental / untested.** This is a design assembled from what each project documents. It is not a tested pipeline, nothing in this repository executes it, and step 3 has no documented procedure from OpenRL.

From Part 8, [Closing the loop: from adapter to production](https://aymensegni.com/posts/distributed-inference-08-openrl-day-2#closing-the-loop-from-adapter-to-production).

## The loop

| Step | What happens | Who documents it |
| --- | --- | --- |
| 1. Collect and score | Production conversations and their outcomes become prompts and a reward | You. OpenRL never sees your environment; the reward runs in your client code. |
| 2. Post-train | OpenRL trains a LoRA adapter on the same base model and saves it to its shared volume with `save_state`, addressed as a `tinker://` path | OpenRL |
| 3. Publish the adapter | Copy the adapter directory to storage KServe can read: `s3://`, `pvc://` or `hf://` | **Nobody.** OpenRL documents no export. Its own skill notes say the Tinker CLI's download and push commands are "not implemented", so you copy the files out of the API server pod or from the volume. |
| 4. Serve and measure | KServe loads the adapter, the router sends its requests to pods that have it loaded, and a canary decides whether it takes more traffic | KServe |

Each adapter is measured against the base model on live traffic before it serves more, and its conversations feed the next round of post-training.

## What fits

- OpenRL's LoRA output is a PEFT adapter directory, with its base model recorded in `adapter_config.json`.
- KServe v0.21.0's `LLMInferenceService` lists adapters under `spec.model.lora.adapters`, each with a `name` and a `uri`. The controller mounts each adapter at `/mnt/lora/<name>`, appends `--enable-lora` and `--lora-modules` to vLLM's flags, and injects `lora-affinity-scorer` into the router's default configuration. Clients select an adapter by sending its name as `"model"`. See KServe's [LoRA adapter samples](https://github.com/kserve/kserve/tree/v0.21.0/docs/samples/llmisvc/lora-adapters); the README says `oci://` is not supported for adapters.
- A canary is declared, not scripted: two `LLMInferenceService` objects with the same `router.route.group` share one route, split by `weight`. [operations/failure-modes.md](../operations/failure-modes.md#a-new-adapter-underperforms) describes the rollback exercise.

## What is unproven

- **The copy in step 3.** No project documents it. Its shape (which files, which permissions, where the base model reference must match) has to be worked out and tested.
- **Model size.** OpenRL's roadmap says it has been tested with dense models "up to the 10B range". Its legal-agent write-up shows Gemma-4-31B trained on four B200 GPUs. The support assistant's Qwen3.6-27B sits at the edge of that range. Prove the loop on a smaller model from the same family first.
- **Adapter rank.** The adapter's rank has to fit vLLM's `--max-lora-rank`, which is 16 by default unless you set `spec.model.lora.maxRank`.
- **Base model identity.** The adapter must be trained on the same checkpoint the support assistant serves. The manifests in this repository reference `hf://Qwen/Qwen3.6-27B-FP8` without a revision; see [docs/compatibility-matrix.md](../docs/compatibility-matrix.md#models).

When any part of this loop has run end to end, record the environment and the evidence in [docs/validation-status.md](../docs/validation-status.md) before changing this status.
