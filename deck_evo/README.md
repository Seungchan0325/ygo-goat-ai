# deck_evo (`ygo-goat-evo`)

Evolutionary and quality-diversity (MAP-Elites / co-evolutionary) GOAT Format deck optimization for `ygo-goat-ai`.

## Scope

- Mutates and evolves `DeckList` candidates (`core/schema/deck.schema.json`) strictly within the `2005.04 GOAT` whitelist (`ProjectIgnis/LFLists/GOAT.lflist.conf`):
  - Main Deck: 40–60 cards
  - Fusion Deck: **Unlimited** (`>= 0`, no 15-card cap)
  - Side Deck: 0–15 cards
  - Copy limits strictly enforced via `validate_deck_goat`.
- Uses shared card embeddings (`core/embeddings/`) for semantic mutation / archetype diversity descriptors.
- Evaluates candidate decks via `arena/` head-to-head matches on CPU worker pools (capped for CPU/RAM coexistence with the Minecraft Java server on `lsc-home-server`).
