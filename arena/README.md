# arena (`ygo-goat-arena`)

Head-to-head tournament, Elo / Bradley-Terry rating, and replay auditing harness for `ygo-goat-ai`.

## Scope

- Evaluates `track_nn/`, `track_llm/`, heuristic baselines, and `deck_evo/` decklists against one another on deterministic `ygo-goat-core` matches.
- Enforces `PlayerView` privacy on every evaluated policy and records canonical `Replay` artifacts conforming to `core/schema/replay.schema.json`.
- Supports resource-capped CPU worker pools for continuous evaluation on `lsc-home-server` without impacting the co-hosted Minecraft Java server.
