# track_nn (`ygo-goat-nn`)

Neural Network reinforcement learning track for `ygo-goat-ai` (2005.04 GOAT Format).

## Architecture Overview

- **Algorithm**: PPO with GAE over parallel `core/` `DuelHarness` workers (`multiprocessing` spawn pool, `PlayerView` only, `K=1` auto-resolve enabled).
- **Entity Encoder**: Set / Transformer encoder over visible `CardInstance` entities (hand, 5+5 board zones, Field Spell, Graveyard, Banished, Fusion Deck, Chain Stack, and `known_opponent_hand`).
- **Action Head**: Dynamic Pointer head scoring each variable-length `LegalAction` (`0..K-1`) with explicit action masking — zero fixed action-space explosion.
- **Partial Observability**: Recurrent LSTM over turn/decision history to infer hidden backrow and opponent hand probabilities without violating `PlayerView`.
- **Card Embeddings & Cold-Start Generalization**: Consumes the shared frozen GOAT card embedding table (`core/embeddings/index.json`) with configurable `random_cb_prob` random card-block dropout so policies generalize across evolved `deck_evo/` lists.

## Boundary Rules

- Reads ONLY structured `PlayerState` (`view_mode == "player"`) and `LegalAction[]` from `ygo-goat-core`.
- Tensor featurization lives here (`track_nn/`); never add PyTorch or tensor logic to `core/`.
- Configuration lives in `configs/default.yaml`.
