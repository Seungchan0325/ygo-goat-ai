# CLAUDE.md

Canonical engineering rules for `ygo-goat-ai` live in **`AGENTS.md`** — read `AGENTS.md` first before making any changes.

## Non-Negotiable Rules (Mirror of `AGENTS.md`)

1. **Never rewrite Yu-Gi-Oh! rules**: Use `edo9300/ygopro-core` (modern pure-C `OCG_*` API v11.0+, C++17, Premake5, bundled Lua 5.4.7). Never use legacy Fluorohydride APIs.
2. **Strict `core/` boundary**: `core/` emits only `PlayerState` + `LegalAction[]` (`0..K-1`). Zero LLM prompt strings and zero PyTorch tensors inside `core/`.
3. **Strict `PlayerView` vs `GodView`**: Agents only see `PlayerView` (`view_mode == "player"`). Hidden opponent hand, face-down field cards, opponent Fusion Deck, and deck orders must never leak (`card_id == 0`, `official_passcode == 0`, `is_public == false`).
4. **Frozen schema contract**: `core/schema/` (JSON Schemas), `core/include/ygo_goat/schema.hpp`, and `core/src/ygo_goat_core/schema/` must match 1:1 and remain frozen before branching `track_nn/`, `track_llm/`, `deck_evo/`, `arena/` Git worktrees.
5. **Workspace & hardware policy**:
   - `track_llm/` is intentionally excluded from the root `uv` workspace.
   - Phase 0-B+ builds, Lua scripts, `.cdb` files, and weights MUST live on **WSL2 ext4** (`~/projects/ygo-goat-ai`), never `/mnt/*` (`scripts/migrate_to_wsl2.sh`).
   - Local dual RTX 4080 16GB non-P2P split: **GPU 0** = vLLM, **GPU 1** = Dr.GRPO LoRA, weight sync via `/dev/shm`.
   - `lsc-home-server` jobs must be CPU/RAM capped to coexist with the Minecraft Java server.
6. **YAML-driven LLM scaling**: Local Qwen3/3.5 Dense (4B–9B) -> Cloud Qwen4 (35B-A3B class), configured strictly via `track_llm/configs/*.yaml`.

## Key Documentation

- `AGENTS.md` — Full engineering rules
- `docs/architecture.md` — System architecture across Phases 0–4
- `docs/phase0/ygopro_core_build_and_api.md` — `edo9300/ygopro-core` build & `OCG_*` C API reference
- `docs/phase0/goat_rules_and_assets.md` — `DUEL_MODE_GOAT`, Pre-Errata DB/scripts & `.ydk` ID mapping
