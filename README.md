# ygo-goat-ai

A Yu-Gi-Oh! **2005.04 GOAT Format** AI research platform built on top of [`edo9300/ygopro-core`](https://github.com/edo9300/ygopro-core) (modern `OCG_*` C API v11.0+), featuring dual-track reinforcement learning (Neural Network PPO + LLM Dr.GRPO), evolutionary deck optimization, and an Elo tournament arena.

> Read [`AGENTS.md`](AGENTS.md) before contributing. All architectural invariants, privacy boundaries, and hardware constraints are enforced there.

---

## Monorepo Layout

```text
ygo-goat-ai/
├── AGENTS.md                   # Canonical engineering rules
├── CLAUDE.md                   # Concise mirror pointing to AGENTS.md
├── pyproject.toml              # uv workspace root: core, track_nn, deck_evo, arena
├── .python-version             # Python 3.12
├── docs/
│   ├── architecture.md         # End-to-end architecture (Phases 0-A through 4)
│   └── phase0/
│       ├── ygopro_core_build_and_api.md
│       └── goat_rules_and_assets.md
├── scripts/
│   └── migrate_to_wsl2.sh      # Phase 0-A -> 0-B migration onto native WSL2 ext4
├── core/                       # [workspace] ygopro-core C++ harness, frozen schemas, GOAT assets/configs
│   ├── schema/                 # Frozen Draft 2020-12 JSON Schemas (v0.1.0)
│   ├── include/ygo_goat/       # C++17 1:1 schema mirror
│   ├── src/ygo_goat_core/      # Python schema types, serialization, privacy validator, DuelHarness ABC
│   ├── configs/                # goat_2005_04.yaml, assets_manifest.yaml
│   ├── scripts/                # fetch_goat_assets.py (GOAT DB/scripts/ID mapping CLI)
│   ├── embeddings/             # Shared ~1,700 GOAT card embedding cache
│   └── tests/                  # Contract, privacy, mapping & (Phase 0-B) core smoke tests
├── track_nn/                   # [workspace] PPO + Set/Transformer + Dynamic Pointer + LSTM
├── track_llm/                  # [standalone] vLLM + Dr.GRPO LoRA (excluded from root uv workspace)
├── deck_evo/                   # [workspace] Evolutionary GOAT deck optimization
└── arena/                      # [workspace] Head-to-head tournament & Elo evaluation harness
```

**Why is `track_llm/` excluded from the root `uv` workspace?**
`track_llm/` depends on heavy CUDA-bound packages (`vllm`, `torch`, `peft`, `transformers`) that require separate inference (`vllm`) and training (`trainer`) dependency groups. Keeping it standalone ensures `core`, `track_nn`, `deck_evo`, `arena`, and CPU-only workers (`lsc-home-server`) stay fast, lean, and dependency-conflict-free.

---

## Phase 0-A -> Phase 0-B Quickstart (WSL2 ext4 Migration)

Phase 0-A freezes schemas, configs, docs, and package scaffolds. Before compiling `edo9300/ygopro-core` or fetching ~1,700+ GOAT Lua scripts and SQLite `.cdb` files in Phase 0-B, **migrate the repository onto native WSL2 ext4** (`~/projects/ygo-goat-ai` — never `/mnt/c/*`):

```bash
# 1. Inside WSL2 (Ubuntu), run the migration script from the Windows workspace:
bash /mnt/c/Users/seungchan/projects/ygo-goat-ai/scripts/migrate_to_wsl2.sh

# 2. Move into the native WSL2 ext4 repository:
cd ~/projects/ygo-goat-ai

# 3. Verify Phase 0-A schema, privacy, and asset-pipeline tests (no compiled core required):
uv sync
uv run pytest -m "not requires_core"

# 4. (Phase 0-B) Build edo9300/ygopro-core & compile the pybind11 harness:
#    See docs/phase0/ygopro_core_build_and_api.md
```

---

## Hardware & Scaling Overview

| Environment | Role | Policy |
| :--- | :--- | :--- |
| **WSL2 ext4** (`~/projects/ygo-goat-ai`) | All Phase 0-B+ builds, Lua scripts, `.cdb`s, weights | Never run engine I/O or builds on `/mnt/*` |
| **Local Workstation** (2x RTX 4080 16GB, non-P2P) | Track NN PPO + Track LLM local validation (Qwen3/3.5 4B–9B Dense) | GPU 0 = vLLM, GPU 1 = Dr.GRPO LoRA, `/dev/shm` adapter sync |
| **Cloud Single 80GB+ GPU** | Track LLM scale-up (Qwen4 35B-A3B class) | YAML-driven (`track_llm/configs/cloud_qwen4_single80g.yaml`) + Tailscale backup |
| **`lsc-home-server`** | CPU self-play (`arena/`, `deck_evo/`) & Tailscale checkpoint backup | CPU/RAM & bandwidth capped to coexist with Minecraft Java server |

---

## Documentation

- [`AGENTS.md`](AGENTS.md) — Canonical engineering rules & invariants
- [`docs/architecture.md`](docs/architecture.md) — Full Phase 0–4 system design
- [`docs/phase0/ygopro_core_build_and_api.md`](docs/phase0/ygopro_core_build_and_api.md) — `edo9300/ygopro-core` v11 build steps, `OCG_*` C API, and `MSG_*` decomposition
- [`docs/phase0/goat_rules_and_assets.md`](docs/phase0/goat_rules_and_assets.md) — `DUEL_MODE_GOAT` bitmask, Pre-Errata asset overrides, `.ydk` ID mapping, and smoke-test specs
