# track_llm (`ygo-goat-llm`)

LLM reasoning RL track for `ygo-goat-ai` (2005.04 GOAT Format) using **Dr.GRPO** + **LoRA** with step-level decision decomposition.

## Standalone Environment (Excluded from Root `uv` Workspace)

`track_llm/` is **intentionally excluded** from the root `uv` workspace (`pyproject.toml`) so heavy GPU stacks (`vLLM`, `torch`, `transformers`, `peft`, `bitsandbytes`) stay isolated and CPU workers (including `lsc-home-server`) stay clean.

Install inference and trainer extras separately inside `track_llm/`:

```bash
cd track_llm

# Rollout / vLLM server environment (GPU 0 locally):
uv sync --extra vllm

# Dr.GRPO LoRA trainer environment (GPU 1 locally):
uv sync --extra trainer
```

## Hardware & Model Progression (100% YAML-Driven)

1. **Local Validation — Dual RTX 4080 16GB (non-P2P)**: `configs/local_qwen3_dual4080.yaml`
   - **GPU 0**: `vLLM` inference serving **Qwen3 / Qwen3.5 Dense (4B–9B)** with hot-reloaded LoRA adapters.
   - **GPU 1**: Dr.GRPO LoRA trainer (`r=32`, `alpha=64`, `all-linear`, `clip_low=0.2`, `clip_high=0.28`, `kl_beta=0.02`, `max_think_tokens=384`, `batch_prompts=8`, `G=8`, step-level decomposition, `response_mask=1`).
   - **Weight Sync**: `/dev/shm` RAM tmpfs adapter handoff (no NVLink / P2P required).
2. **Cloud Scale-Up — Single 80GB+ GPU**: `configs/cloud_qwen4_single80g.yaml`
   - Scales to **Qwen4 (35B-A3B class)** on a single 80GB+ GPU with automated Tailscale checkpoint backup to `lsc-home-server`.

## Boundary Rules

- Prompt serialization from `PlayerState` (`view_mode == "player"`) + `LegalAction[]` lives exclusively in `track_llm/`.
- Never add natural-language prompts to `core/`, and never expose `GodView` to the LLM.
