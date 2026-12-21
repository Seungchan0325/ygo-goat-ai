# AGENTS.md — Canonical Engineering Rules for `ygo-goat-ai`

This file is the canonical engineering specification for all human contributors and AI agents working in `ygo-goat-ai`. `CLAUDE.md` mirrors and points here.

---

## 1. Rule Engine Policy (Never Rewrite Yu-Gi-Oh! Rules)

- **NEVER re-implement Yu-Gi-Oh! card effects, chain resolution, SEGOC, Damage Step substeps, or rule state machines** in Python or custom C++.
- **ALWAYS use [`edo9300/ygopro-core`](https://github.com/edo9300/ygopro-core)** via its modern pure-C `OCG_*` API (v11.0+, C++17, Premake5, bundled Lua 5.4.7 submodule):
  - Required entrypoints: `OCG_CreateDuel`, `OCG_DestroyDuel`, `OCG_DuelNewCard`, `OCG_StartDuel`, `OCG_DuelProcess`, `OCG_DuelGetMessage`, `OCG_DuelSetResponse`, `OCG_DuelQuery*`, `OCG_LoadScript`.
  - **DO NOT** use or write bindings against the legacy Fluorohydride API (`create_duel`, `get_message`, `set_responsei`, global `set_card_reader` / `set_script_reader`).
- **GOAT Format fidelity (`2005.04 TCG`)**:
  - Bind the 17-flag `DUEL_MODE_GOAT` (`0x7F80D072CULL`) bitmask symbolically from pinned `ocgapi_constants.h` and `core/configs/goat_2005_04.yaml`.
  - Card DB overlay order: `ProjectIgnis/BabelCDB` `cards.cdb` -> `goat-entries.cdb`.
  - Script search order: `ProjectIgnis/CardScripts` `goat/` -> `official/` -> `unofficial/` -> root (`c<id>.lua` before `c<alias>.lua`).
  - Whitelist banlist: `ProjectIgnis/LFLists` `GOAT.lflist.conf` (`!2005.4 GOAT $whitelist`). Unlimited Fusion Deck (`>= 0`, no 15-card cap).
- **Engine safety invariants**:
  - Always `memcpy` buffers returned by `OCG_DuelGetMessage` and `OCG_DuelQuery*` immediately; pointers are invalidated on the next core call.
  - Treat `MSG_RETRY` as a fatal harness error (assert/abort); never retry silently in a loop.
  - Enforce turn, per-turn step, and chain-repeat caps (`core/configs/goat_2005_04.yaml`) to guard against Lua script or legal infinite loops.
  - Never `fork()` after initializing duels/threads; use C++ thread pools or `multiprocessing` `spawn` workers.

---

## 2. Strict `core/` Boundary

- `core/` is a **pure simulation & schema layer**. It emits **ONLY** structured `PlayerState` and uniform `LegalAction[]` (`action_index` in `0..K-1`, sequential atomic step decomposition with `K=1` auto-resolve).
- **ZERO natural-language LLM prompt strings** inside `core/`. Prompt serialization belongs exclusively in `track_llm/`.
- **ZERO PyTorch tensors, CUDA code, or ML framework dependencies** inside `core/`. Tensor featurization belongs exclusively in `track_nn/` (reading shared static card embeddings from `core/embeddings/`).
- `core/src/ygo_goat_core/schema/` types must stay importable with Python 3.11+ stdlib only.

---

## 3. Strict `PlayerView` vs `GodView` Separation

- Policies, rollouts, and training pipelines MUST **ONLY** consume `PlayerState` with `view_mode == "player"` (`PlayerView`).
- **Zero hidden information leakage**:
  - In `PlayerView`, opponent's hidden hand cards, face-down field cards, opponent Fusion Deck, and both players' Deck orders MUST NOT be exposed.
  - Every hidden `CardInstance` MUST satisfy `card_id == 0`, `official_passcode == 0`, and `is_public == false`.
  - Opponent `deck` and `fusion_deck` lists MUST be empty in `PlayerView`; revealed opponent hand cards are tracked deterministically in `known_opponent_hand`.
- `GodView` (`view_mode == "god"`) is strictly restricted to debugging, replay verification, and unit/fuzz testing. Never pass `GodView` to an agent.

---

## 4. Frozen Schema Contract & Git Worktree Discipline

- `core/schema/` (5 JSON Schemas, Draft 2020-12), `core/include/ygo_goat/schema.hpp` (C++17), and `core/src/ygo_goat_core/schema/` (Python) define the **frozen cross-language contract** (`schema_version = "0.1.0"`).
- Enum names, enum string values, and struct/field names MUST remain 100% identical across JSON Schema, C++17, and Python.
- **Freeze before branching**: Do NOT branch parallel Git worktrees for `track_nn/`, `track_llm/`, `deck_evo/`, or `arena/` until `core/schema/` is frozen and contract/privacy tests pass.
- **Workspace isolation**: The root `uv` workspace includes `["core", "track_nn", "deck_evo", "arena"]` and **intentionally excludes `track_llm/`** so heavy `vLLM`/`torch`/TRL GPU dependencies stay isolated from CPU workers and core tests.

---

## 5. Storage, WSL2 & Hardware Topology Policy

- **WSL2 ext4 mandatory for Phase 0-B+**:
  - Phase 0-A scaffolding may originate on Windows (`C:\Users\seungchan\projects\ygo-goat-ai`), but **all Phase 0-B+ C++ builds, Lua scripts (`CardScripts/`), SQLite `.cdb` databases, replay stores, and model weights MUST live on native WSL2 ext4 (`~/projects/ygo-goat-ai`)**, NEVER on `/mnt/c/*`.
  - Use `scripts/migrate_to_wsl2.sh` to migrate the repo onto WSL2 ext4 before building `ygopro-core` or downloading assets.
- **Local Dual RTX 4080 16GB (Non-P2P Split)**:
  - The local workstation has 2x RTX 4080 16GB (RTX 4080 + RTX 4080 SUPER) with **no NVLink / P2P**.
  - Pin **GPU 0** to `vLLM` rollout inference and **GPU 1** to Dr.GRPO LoRA training.
  - Synchronize updated LoRA adapter weights via `/dev/shm` (RAM tmpfs) — never use cross-GPU tensor parallelism or slow disk round-trips for step-level LoRA refresh.
- **`lsc-home-server` Coexistence Policy**:
  - `lsc-home-server` runs a live Minecraft Java server.
  - Any `ygo-goat-ai` CPU self-play workers (`arena/`, `deck_evo/`) or Tailscale checkpoint backup jobs running on `lsc-home-server` MUST enforce strict CPU-core and RAM caps (and rsync bandwidth caps) so they never starve or OOM the Minecraft Java server.

---

## 6. LLM Family & YAML-Driven Scaling Policy

- **Two-stage model progression**:
  1. **Local validation (Dual RTX 4080 16GB)**: **Qwen3 / Qwen3.5 Dense (4B–9B)** with LoRA + Dr.GRPO (`track_llm/configs/local_qwen3_dual4080.yaml`).
  2. **Cloud scale-up (Single 80GB+ GPU)**: **Qwen4 (35B-A3B class)** (`track_llm/configs/cloud_qwen4_single80g.yaml`) with automated Tailscale checkpoint backups to `lsc-home-server`.
- **100% YAML-driven**: Never hardcode model names, GPU indices, `/dev/shm` paths, LoRA ranks, or Dr.GRPO hyperparameters in Python source files. All experiment knobs live under `*/configs/*.yaml`.

---

## 7. Quick Reference Links

- Architecture overview: `docs/architecture.md`
- `edo9300/ygopro-core` build & C API guide: `docs/phase0/ygopro_core_build_and_api.md`
- GOAT Format rules, flags & Pre-Errata asset pipeline: `docs/phase0/goat_rules_and_assets.md`
- WSL2 ext4 migration script: `scripts/migrate_to_wsl2.sh`
