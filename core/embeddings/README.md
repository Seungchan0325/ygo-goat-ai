# Shared 2005.04 GOAT Card Embedding Cache (`core/embeddings/`)

This directory stores the **shared, model-agnostic card embedding cache** covering the ~1,700 legal 2005.04 TCG GOAT Format cards (LOB through The Lost Millennium + valid starters/structures/promos defined by `GOAT.lflist.conf`).

> **Git Ignore Policy:** Binary tensor artifacts (`*.npy`, `*.safetensors`) are git-ignored by the repository root `.gitignore`. Generate them on native WSL2 `ext4` (`~/projects/ygo-goat-ai/core/embeddings/`) during Phase 1 or pull verified caches via Tailscale from `lsc-home-server`.

---

## 1. On-Disk Contract (`core/schema/embedding_index.schema.json`)

Every embedding cache bundle consists of two files:

1. **Embedding Matrix:** `embeddings.npy` (NumPy array) or `embeddings.safetensors` (Safetensors tensor) of shape `[N, embedding_dim]` (`float32` or `float16`), where `N` is the number of indexed GOAT card IDs (plus optional reserved index `0` for redacted/unknown hidden cards).
2. **Index Metadata (`index.json`):** Strictly validated against `core/schema/embedding_index.schema.json` with the following canonical fields:
   - `schema_version` (`"0.1.0"`)
   - `format_id` (`"goat_2005_04"`)
   - `model_name` (HuggingFace / encoder identifier, e.g., configured via YAML — never hardcoded)
   - `model_revision` (pinned commit SHA or tag of the embedding model)
   - `embedding_dim` (integer vector dimension `D`)
   - `dtype` (`"float32"` or `"float16"`)
   - `file_path` (relative path to `embeddings.npy` or `embeddings.safetensors`)
   - `card_ids` (`int[]` of canonical GOAT `card_id`s aligned 1:1 with row indices `0..N-1`)
   - `sha256` (lowercase hex SHA-256 digest of the binary embedding matrix file)

---

## 2. Model-Agnostic Generation Pipeline (Phase 1)

Because `core/` remains strictly decoupled from PyTorch/Transformers dependencies, embedding generation runs as a standalone offline step once Phase 0-B assets are pinned:

1. **Extract Canonical GOAT Card Texts:** Read `core/assets/goat_id_map.json`, load `cards.cdb`, and overlay `goat-entries.cdb` so pre-errata cards (e.g., `504700118` Black Luster Soldier, `504700178` Sangan, `16226796` Night Assailant, `8131171` Sinister Serpent, `83555666` Ring of Destruction) use their exact **2005.04 Pre-Errata effect text**, not modern post-errata text.
2. **Format Structured Card Descriptions:** Serialize deterministic fields (`Name`, `Card Type`, `Attribute`, `Monster Type/Race`, `Level`, `ATK/DEF`, `Pre-Errata Text`) sorted by ascending canonical `goat_id`.
3. **Encode with Any Pluggable Encoder:** Pass the ~1,700 strings through the configured text embedding model, L2-normalize row vectors if required by the model, and write `embeddings.npy` or `embeddings.safetensors`.
4. **Emit & Verify `index.json`:** Compute the SHA-256 hash of the tensor file, write `index.json`, and validate against `core/schema/embedding_index.schema.json`.

Swapping to a newer embedding model requires only regenerating this ~1,700-row cache (seconds on a single RTX 4080) without changing any `core/` schema or C++ code.

---

## 3. Downstream Track Usage

- **`track_nn/` (PPO + Set/Transformer + Dynamic Pointer + LSTM):**
  - Maps `CardInstance.card_id` -> row index via `index.json` and loads the frozen embedding matrix as a static lookup table, concatenated with live numeric game features (`atk`, `defense`, `level`, `position`, `location`, `counters`, `can_change_position`, `effect_negated`) and projected via a learned linear adapter.
  - Redacted opponent cards (`card_id == 0`, `is_public == false`) map strictly to a dedicated learned/zero unknown-card embedding, preserving `PlayerView` privacy.
- **`deck_evo/` (GOAT Decklist Evolution):**
  - Uses cosine similarity in embedding space for semantically informed card mutation operators, decklist diversity/novelty scoring, and archetype clustering across the ~1,700-card 2005.04 GOAT pool.
