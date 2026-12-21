# `ygo-goat-ai` System Architecture

## 1. Mission & Design Principles

`ygo-goat-ai` is an AI research and engineering monorepo for **Yu-Gi-Oh! 2005.04 TCG GOAT Format** combining a deterministic C++17 rule-engine harness (`core/`) with parallel RL, LLM reasoning, deck evolution, and evaluation tracks.

Five non-negotiable architectural invariants govern the repository:

1. **Never rewrite the Yu-Gi-Oh! rule engine.** All game mechanics, chain resolution, timing windows, and Pre-Errata card scripts execute inside pinned `edo9300/ygopro-core` (v11.0+, modern pure-C `OCG_*` API) paired with ProjectIgnis GOAT assets (`BabelCDB`, `CardScripts`, `LFLists`).
2. **Strict `core/` boundary (state + legal actions only).** `core/` emits only canonical `PlayerState` (`PlayerView` / `GodView`) and `LegalAction[0..K-1]`. It NEVER constructs LLM prompts, natural-language action strings, PyTorch tensors, or model-specific features.
3. **Zero information leakage (`PlayerView` vs `GodView`).** Hidden opponent cards (unrevealed hand, face-down field cards, deck order, opponent Fusion Deck contents) are strictly redacted (`card_id == 0`, `official_passcode == 0`, `is_public == false`) in `PlayerView`. `GodView` is reserved for critic conditioning, replay analysis, and verification.
4. **Frozen schema contract before parallel branching.** `core/schema/` (JSON Schema Draft 2020-12, `core/include/ygo_goat/schema.hpp`, and `core/src/ygo_goat_core/schema/types.py`) is locked in Phase 0-A before creating downstream Git worktrees (`track_nn/`, `track_llm/`, `deck_evo/`, `arena/`).
5. **Deterministic, reproducible rollouts.** Every duel is uniquely reproducible from `(core_commit_sha, assets_manifest_hash, duel_flags_hex, rng_seed[4], decks, starting_player, commands[])` using `edo9300/ygopro-core`'s 256-bit Xoshiro256 PRNG (`OCG_DuelOptions.seed[4]`).

---

## 2. Monorepo Layout & Dependency Isolation

```text
ygo-goat-ai/
├── core/                  # Shared C++17 / pybind11 harness, schemas, GOAT configs & asset tools
│   ├── configs/           # goat_2005_04.yaml, assets_manifest.yaml
│   ├── embeddings/        # Shared ~1,700 GOAT card embedding cache (model-agnostic)
│   ├── include/ygo_goat/  # C++17 schema.hpp & harness headers
│   ├── schema/            # Frozen JSON Schemas (player_state, legal_action, replay, deck, embedding_index)
│   ├── scripts/           # fetch_goat_assets.py (stdlib-only asset fetch & ID-map builder)
│   ├── src/ygo_goat_core/ # Python schema types, serializers, validators, DuelHarness ABC
│   ├── tests/             # Contract, privacy, validator, and Phase 0-B GOAT smoke tests
│   └── assets/            # Git-ignored pinned ygopro-core build artifacts, CDBs, Lua scripts, ID map
├── docs/                  # Architecture & Phase 0 technical specifications
├── track_nn/              # Track A: PPO + Set/Transformer + Dynamic Pointer + LSTM policy
├── track_llm/             # Track B: Standalone uv env (vLLM + Dr.GRPO LoRA); EXCLUDED from root uv workspace
├── deck_evo/              # Track C: GOAT decklist evolution & matchup meta search
├── arena/                 # Elo/Bradley-Terry evaluation, replay adjudication & regression suite
└── scripts/               # WSL2 migration & operational helper scripts
```

- **Workspace isolation:** Root `pyproject.toml` registers `uv` workspace members `["core", "track_nn", "deck_evo", "arena"]`. `track_llm/` is intentionally excluded with its own standalone `pyproject.toml` (separating `vllm` and `trainer` dependency groups) so heavy CUDA/vLLM/training stacks never pollute CPU-only workers (such as `lsc-home-server`) or `core/` testing.

---

## 3. End-to-End Roadmap (Phases 0-A through 4)

```mermaid
flowchart LR
    P0A["Phase 0-A: Spec, Schemas & Scaffolding"] --> P0B["Phase 0-B: WSL2 Build, pybind11 & 6 GOAT Smoke Tests"]
    P0B --> P1["Phase 1: Frozen Core, Parallel Pool & Shared Card Embeddings"]
    P1 --> P2["Phase 2: Parallel Tracks (track_nn PPO & track_llm Local Dr.GRPO)"]
    P2 --> P3["Phase 3: Qwen4 Cloud Scale-Up & Deck Evolution (deck_evo)"]
    P3 --> P4["Phase 4: Unified Arena, Cross-Track Elo & Regression Benchmarks"]
```

| Phase | Scope & Key Deliverables | Exit Gate |
| :--- | :--- | :--- |
| **Phase 0-A** | Repository bootstrap, architecture & API docs, GOAT rules/flags config, frozen `core/schema/` (JSON Schema + C++17 `schema.hpp` + Python dataclasses/validators), `fetch_goat_assets.py`, downstream worktree scaffolds. | Schema round-trip, privacy redaction, deck validator, and `fetch_goat_assets.py` unit tests pass offline. |
| **Phase 0-B** | Migrate workspace to WSL2 ext4 (`~/projects/ygo-goat-ai`), pin & compile `edo9300/ygopro-core` (v11.0+, Premake5 + bundled Lua 5.4.7), fetch ProjectIgnis GOAT assets + build `goat_id_map.json`, implement C++ `OCG_*` wrapper + `pybind11` module `_ygo_goat_core`. | All 6 GOAT Pre-Errata smoke tests pass deterministically; zero `MSG_RETRY`; deterministic replay hash match. |
| **Phase 1** | Productionize `pybind11` + `multiprocessing` (`spawn`) worker pool, `K=1` auto-resolve & sequential atomic decomposition for all `MSG_SELECT_*` / `MSG_ANNOUNCE_*` / `MSG_SORT_*` prompts, generate shared ~1,700 GOAT card embedding cache (`core/embeddings/`), baseline random/heuristic bots in `arena/`. | Throughput benchmark meets target; 10,000+ random-vs-random GOAT duels complete with zero crashes, memory leaks, or privacy violations. |
| **Phase 2** | Branch Git worktrees for parallel development: `track_nn/` (PPO + Set/Transformer + Dynamic Pointer + LSTM with `random_cb_prob` curriculum) and `track_llm/` (dual RTX 4080 local validation on Qwen3/3.5 4B–9B Dense using GPU 0 vLLM + GPU 1 Dr.GRPO LoRA). | Both tracks defeat heuristic baselines in `arena/`; `track_llm/` passes local Go/No-Go checklist before cloud spend. |
| **Phase 3** | Scale `track_llm/` to cloud single-80GB+ GPU for Qwen4 (35B-A3B class) with Tailscale checkpoint sync to `lsc-home-server`; launch `deck_evo/` evolutionary search over legal 2005.04 GOAT decks using shared embeddings and `arena/` evaluations. | Converged neural & LLM agents evaluated across diverse evolved GOAT archetypes (Goat Control, Chaos Turbo, Warrior, Burn, Aggro). |
| **Phase 4** | Unified `arena/` tournament ladder (Elo / Bradley-Terry ratings across `track_nn`, `track_llm`, heuristics, and historical checkpoints), full replay auditing, and frozen benchmark suite. | Reproducible tournament report and archived checkpoints/replays. |

---

## 4. Core Engine Boundary & Execution Model

### 4.1 `pybind11` + `multiprocessing` (`spawn`) Hybrid Pool

`edo9300/ygopro-core` isolates per-duel Lua VM state and callbacks (`void* payload` inside `OCG_DuelOptions`), removing the global singleton bottleneck of legacy Fluorohydride cores. However:
- A single `OCG_Duel` instance is **not** thread-safe.
- Calling `fork()` after initializing Lua VMs or C++ threads risks deadlocks and corrupted state.

Therefore, `core/` uses a **hybrid concurrency model**:
- **Inside each worker process:** A C++17 `pybind11` extension (`_ygo_goat_core`) parses `MSG_*` binary packets in C++ (never Python), holds a read-only shared in-memory card DB + Lua script cache, and releases the Python GIL during `OCG_DuelProcess` loops.
- **Across CPU cores:** Python uses `multiprocessing` with the **`spawn`** start method (portable across WSL2 Linux and Windows MSVC) so each worker process owns independent `OCG_Duel` instances with clean process isolation and watchdog/crash containment against infinite Lua loops.

### 4.2 Sequential Atomic Step Decomposition & `K=1` Auto-Resolve

Yu-Gi-Oh! prompts include combinatorial multi-selection opcodes (`MSG_SELECT_CARD`, `MSG_SELECT_TRIBUTE`, `MSG_SELECT_SUM`, `MSG_SORT_CARD`, `MSG_SORT_CHAIN`, `MSG_SELECT_COUNTER`). Rather than exploding the action space into combinatorial subsets:

1. **Sequential atomic decomposition:** The C++ harness decomposes multi-pick prompts into single-item atomic decisions (`SELECT_CARD`, `UNSELECT_CARD`, `FINISH_SELECTION`, `CANCEL_SELECTION`), tracking `substep_index` and `selected_instance_ids` inside `PromptContext`. Once the final atomic decision completes the selection, the C++ harness serializes the exact binary response buffer and submits it once to `OCG_DuelSetResponse`.
2. **Uniform `0..K-1` interface:** Every agent decision exposes `LegalAction[]` with contiguous `action_index` `0..K-1`. Both `track_nn` (dynamic pointer network over action embeddings) and `track_llm` (adapter rendering structured actions into model tokens) consume the exact same action indices.
3. **`K=1` auto-resolve:** When `auto_resolve_single_action: true` (default in `core/configs/goat_2005_04.yaml`) and a prompt has exactly one legal choice (`K == 1`), the harness automatically executes `action_index = 0`, records the step with `auto_resolved: true` in `ReplayCommand`, and advances without invoking the policy/LLM. This eliminates trivial forced steps (mandatory triggers, single-option chain passes) and prevents degenerate `G`-group variance in Dr.GRPO.
4. **`MSG_RETRY` fatal-error guard:** Receiving `MSG_RETRY` (`1`) from `ygopro-core` indicates a harness encoder bug. The harness immediately aborts the episode with `DuelResultReason.ENGINE_ERROR` instead of looping.

### 4.3 Information Boundaries (`PlayerView` vs `GodView`)

| Field / Zone | `PlayerView` (`view_mode: "player"`) | `GodView` (`view_mode: "god"`) |
| :--- | :--- | :--- |
| `self_state.hand`, `self_state.fusion_deck` | Full card IDs & attributes visible | Full card IDs & attributes visible |
| `self_state.deck` | Empty array (`deck_count` only; order hidden) | Full ordered deck visible |
| `opponent_state.deck`, `opponent_state.fusion_deck` | Empty arrays (`*_count` only) | Full contents visible |
| `opponent_state.hand` | Hidden slots redacted (`card_id=0`, `official_passcode=0`, `is_public=false`); revealed cards tracked in `known_opponent_hand` | Full hand visible |
| `opponent_state` face-down Monster / S&T zones | Redacted (`card_id=0`, `official_passcode=0`, `is_public=false`) | Full card identity visible |
| `chain_stack`, `graveyard`, `banished`, face-up zones | Publicly visible | Publicly visible |

Deterministic harness trackers (`chain_stack`, `used_opt_card_ids`, `known_opponent_hand`, `recent_events`) are maintained inside `core/` so every downstream track receives identical, bug-free memory of publicly revealed information (e.g., Trap Dustshoot, Confiscation, Mind Crush, Sangan search reveals).

---

## 5. Hardware, Storage & Cluster Topology

### 5.1 Local Workstation (Verified Environment)

- **Host OS & CPU:** Windows 11 (`NT 10.0.26300.0`), 24 logical CPUs.
- **GPUs (Dual RTX 4080 16GB class, driver `621.47`, non-P2P split):**
  - `GPU 0`: `NVIDIA GeForce RTX 4080` (16,376 MiB)
  - `GPU 1`: `NVIDIA GeForce RTX 4080 SUPER` (16,376 MiB)
- **Local Toolchains:** Visual Studio 18 Community (MSVC `14.52.37025`, bundled CMake & Ninja), `git 2.56.1`, `uv 0.13.13`, `wsl.exe`.

### 5.2 WSL2 Native `ext4` Storage Policy

- **Phase 0-A** documentation, schemas, and scaffolds are authored in `C:\Users\seungchan\projects\ygo-goat-ai`.
- **Phase 0-B onward MUST live on native WSL2 ext4 (`~/projects/ygo-goat-ai`)**, never on `/mnt/c/...`. Crossing the WSL2 9p filesystem bridge severely degrades `ygopro-core` compilation, SQLite `.cdb` reads, thousands of small `.lua` script loads, and PyTorch/vLLM checkpoint I/O.
- Migration is handled by `scripts/migrate_to_wsl2.sh`.

### 5.3 Dual RTX 4080 16GB Non-P2P Split (`track_llm/` Local RL)

Because consumer RTX 4080 GPUs lack NVLink/P2P memory pooling and each card has 16 GiB VRAM, local LLM RL separates rollout inference and policy optimization cleanly across devices:

```mermaid
flowchart LR
    ENV["CPU Spawn Pool (core/ _ygo_goat_core)"] <-->|"LegalAction / PlayerState"| GPU0["GPU 0: RTX 4080 16GB (vLLM Rollout Server)"]
    GPU0 -->|"Rollout Trajectories"| GPU1["GPU 1: RTX 4080 SUPER 16GB (Dr.GRPO LoRA Trainer)"]
    GPU1 -->|"Atomic LoRA Adapter Sync via /dev/shm"| GPU0
```

- **`GPU 0` (Inference / Rollouts):** Runs `vLLM` serving the frozen quantized/BF16 base model (Qwen3 / Qwen3.5 4B–9B Dense) with hot-swappable LoRA adapters.
- **`GPU 1` (Training):** Runs Dr.GRPO LoRA updates (`r=32`, `alpha=64`, `all-linear`, `clip_low=0.2`, `clip_high=0.28`, `kl_beta=0.02`, `max_think_tokens=384`, `batch_prompts=8`, `G=8`, step-level decomposition, `response_mask=1`).
- **Weight Synchronization (`/dev/shm`):** After each optimizer step, `GPU 1` writes the lightweight LoRA adapter delta atomically into Linux shared memory (`/dev/shm`), and `GPU 0`'s `vLLM` engine hot-reloads the adapter without transferring full base weights or requiring PCIe P2P.

### 5.4 Local Qwen3/3.5 -> Cloud Qwen4 Go/No-Go Checklist

All LLM model identifiers, quantization flags, thinking-token budgets, and Dr.GRPO hyperparameters are YAML-driven (`track_llm/configs/local_qwen3_dual4080.yaml` -> `track_llm/configs/cloud_qwen4_single80g.yaml`) with zero hardcoded model names in source code.

Cloud spend on a single 80GB+ GPU (Qwen4 / 35B-A3B class) is **gated** on passing every item below locally on the dual RTX 4080 workstation:

- [ ] **Format & Action Validity:** >= 99.5% of rollout completions parse to a valid `action_index` in `0..K-1` with zero `MSG_RETRY` errors across 1,000 evaluation steps.
- [ ] **Reward Signal & Advantage Health:** Non-degenerate Dr.GRPO group advantages across `G=8` rollouts (fraction of zero-variance groups monitored; KL divergence stays stable near `kl_beta=0.02` without entropy collapse).
- [ ] **Thinking Budget Compliance:** Mean reasoning trace stays within `max_think_tokens=384` without truncation spikes causing illegal actions.
- [ ] **Measurable Skill Gain:** Local Qwen3/3.5 Dense LoRA checkpoint achieves statistically significant Elo gain over both base zero-shot model and heuristic GOAT baseline in `arena/`.
- [ ] **Sync & Backup Reliability:** `/dev/shm` LoRA reload latency verified; automated checkpoint backup over Tailscale to `lsc-home-server` tested end-to-end with SHA-256 verification.

### 5.5 `lsc-home-server` Role & Resource Caps

`lsc-home-server` serves two strictly resource-capped roles so it coexists cleanly with its running **Minecraft Java server**:

1. **CPU Worker (`core/` + `arena/` + `deck_evo/`):** Runs headless CPU-only `uv` workspace environments (excluding `track_llm/`) for background `arena/` tournament matches and `deck_evo/` fitness evaluation. CPU threads, worker count, and memory limits MUST be explicitly capped (via `systemd` / cgroup quotas or explicit `--workers` caps) so Minecraft server tick latency is unaffected.
2. **Tailscale Checkpoint & Replay Backup Target:** Receives periodic versioned checkpoints (`track_nn/`, `track_llm/` LoRA adapters & cloud Qwen4 checkpoints) and compressed `.json` replay archives over the private Tailscale mesh.
