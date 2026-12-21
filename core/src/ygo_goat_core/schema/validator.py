"""Privacy, legal action, GOAT deck, and JSON Schema validators.

Includes a built-in Python stdlib structural validator so all checks run offline
without third-party packages, plus optional Draft 2020-12 `jsonschema` validation
when `jsonschema` is installed.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from ygo_goat_core.schema.serialization import from_dict
from ygo_goat_core.schema.types import (
    MONSTER_ZONE_COUNT,
    SCHEMA_VERSION,
    SPELL_TRAP_ZONE_COUNT,
    ActionKind,
    CardInstance,
    DeckList,
    EmbeddingIndex,
    LegalAction,
    PlayerState,
    Position,
    PromptContext,
    PromptType,
    Replay,
    ViewMode,
)

try:
    import jsonschema  # type: ignore[import-untyped]

    HAS_JSONSCHEMA = True
except ImportError:  # pragma: no cover - optional offline fallback
    jsonschema = None  # type: ignore[assignment]
    HAS_JSONSCHEMA = False

SCHEMA_DIR: Path = Path(__file__).resolve().parents[3] / "schema"

SCHEMA_FILES: dict[str, str] = {
    "player_state": "player_state.schema.json",
    "legal_action": "legal_action.schema.json",
    "replay": "replay.schema.json",
    "deck": "deck.schema.json",
    "embedding_index": "embedding_index.schema.json",
}

_FACEDOWN_POSITIONS: frozenset[Position] = frozenset(
    {Position.FACEDOWN_ATTACK, Position.FACEDOWN_DEFENSE}
)
_HEX_FLAGS_RE = re.compile(r"^0x[0-9a-fA-F]+$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_VALID_DTYPES: frozenset[str] = frozenset({"float16", "bfloat16", "float32", "float64"})
_UINT64_MAX: int = (1 << 64) - 1


def _check_hidden_card(card: CardInstance, label: str, errors: list[str]) -> None:
    if card.is_public is not False:
        errors.append(f"{label}: hidden card must have is_public == False")
    if card.card_id != 0:
        errors.append(f"{label}: hidden card leaks card_id={card.card_id} (expected 0)")
    if card.official_passcode != 0:
        errors.append(
            f"{label}: hidden card leaks official_passcode={card.official_passcode} (expected 0)"
        )


def validate_player_view_privacy(state: PlayerState) -> list[str]:
    """Verify strict PlayerView privacy guarantees.

    Returns a list of violation messages (empty list == valid).
    GodView states (`view_mode == ViewMode.GOD`) are exempt from redaction checks.
    """
    if state.view_mode != ViewMode.PLAYER:
        return []

    errors: list[str] = []

    if state.self_state.deck:
        errors.append(
            f"PlayerView leak: self_state.deck must be empty, got {len(state.self_state.deck)} cards"
        )

    opp = state.opponent_state

    if opp.deck:
        errors.append(
            f"PlayerView leak: opponent_state.deck must be empty, got {len(opp.deck)} cards"
        )

    if opp.fusion_deck:
        errors.append(
            "PlayerView leak: opponent_state.fusion_deck must be empty, "
            f"got {len(opp.fusion_deck)} cards"
        )

    for idx, card in enumerate(opp.hand):
        _check_hidden_card(card, f"opponent_state.hand[{idx}]", errors)

    if opp.hand and len(opp.hand) not in (opp.hand_count, state.unknown_hand_count):
        errors.append(
            f"opponent_state.hand length ({len(opp.hand)}) must be 0, "
            f"opponent_state.hand_count ({opp.hand_count}), or "
            f"unknown_hand_count ({state.unknown_hand_count})"
        )

    if state.unknown_hand_count < 0:
        errors.append(f"unknown_hand_count must be >= 0, got {state.unknown_hand_count}")

    expected_hand_count = len(state.known_opponent_hand) + state.unknown_hand_count
    if opp.hand_count != expected_hand_count:
        errors.append(
            f"opponent_state.hand_count ({opp.hand_count}) != "
            f"len(known_opponent_hand) ({len(state.known_opponent_hand)}) + "
            f"unknown_hand_count ({state.unknown_hand_count})"
        )

    for idx, card in enumerate(opp.monster_zones):
        if card is not None and (not card.is_public or card.position in _FACEDOWN_POSITIONS):
            _check_hidden_card(card, f"opponent_state.monster_zones[{idx}]", errors)

    for idx, card in enumerate(opp.spell_trap_zones):
        if card is not None and (not card.is_public or card.position in _FACEDOWN_POSITIONS):
            _check_hidden_card(card, f"opponent_state.spell_trap_zones[{idx}]", errors)

    if opp.field_zone is not None and (
        not opp.field_zone.is_public or opp.field_zone.position in _FACEDOWN_POSITIONS
    ):
        _check_hidden_card(opp.field_zone, "opponent_state.field_zone", errors)

    for idx, card in enumerate(opp.banished):
        if not card.is_public or card.position in _FACEDOWN_POSITIONS:
            _check_hidden_card(card, f"opponent_state.banished[{idx}]", errors)

    return errors


def validate_legal_actions(
    actions: list[LegalAction],
    prompt: PromptContext | None,
) -> list[str]:
    """Validate legal action indexing and consistency with the active PromptContext."""
    errors: list[str] = []

    if prompt is None or prompt.prompt_type == PromptType.NONE:
        if actions:
            errors.append(
                f"Expected 0 legal actions when no prompt is active, got {len(actions)}"
            )
        return errors

    if not actions:
        errors.append(
            f"Active prompt {prompt.prompt_type.value} requires at least 1 legal action"
        )
        return errors

    for expected_idx, action in enumerate(actions):
        if action.action_index != expected_idx:
            errors.append(
                f"Legal actions must have contiguous action_index 0..K-1: "
                f"expected {expected_idx}, got {action.action_index}"
            )

    has_finish = any(action.kind == ActionKind.FINISH_SELECTION for action in actions)
    if prompt.can_finish and not has_finish:
        errors.append("prompt.can_finish is True but no FINISH_SELECTION action is present")
    if not prompt.can_finish and has_finish:
        errors.append("FINISH_SELECTION action present when prompt.can_finish is False")

    has_cancel = any(action.kind == ActionKind.CANCEL_SELECTION for action in actions)
    if prompt.can_cancel and not has_cancel:
        errors.append("prompt.can_cancel is True but no CANCEL_SELECTION action is present")
    if not prompt.can_cancel and has_cancel:
        errors.append("CANCEL_SELECTION action present when prompt.can_cancel is False")

    return errors


def validate_deck_goat(
    deck: DeckList,
    banlist: dict[int, int] | None = None,
) -> list[str]:
    """Validate a DeckList against 2005.04 GOAT Format deck rules.

    - Main Deck: 40..60 cards
    - Fusion Deck: unlimited (>= 0)
    - Side Deck: 0..15 cards
    - Max 3 copies per card across Main + Fusion + Side (or exact banlist limit
      when a GOAT `$whitelist` banlist map `{card_id: limit}` is provided).
    """
    errors: list[str] = []

    main_len = len(deck.main_deck)
    if main_len < 40 or main_len > 60:
        errors.append(f"main_deck must have 40..60 cards, got {main_len}")

    side_len = len(deck.side_deck)
    if side_len > 15:
        errors.append(f"side_deck must have 0..15 cards, got {side_len}")

    for section_name, cards in (
        ("main_deck", deck.main_deck),
        ("fusion_deck", deck.fusion_deck),
        ("side_deck", deck.side_deck),
    ):
        for idx, card_id in enumerate(cards):
            if isinstance(card_id, bool) or not isinstance(card_id, int) or card_id <= 0:
                errors.append(
                    f"{section_name}[{idx}] must be a positive integer card_id, got {card_id!r}"
                )

    counts = Counter(deck.main_deck) + Counter(deck.fusion_deck) + Counter(deck.side_deck)
    for card_id, count in sorted(counts.items()):
        if isinstance(card_id, bool) or not isinstance(card_id, int) or card_id <= 0:
            continue
        if banlist is not None:
            if card_id not in banlist:
                errors.append(f"card_id {card_id} is not in the GOAT format whitelist banlist")
            else:
                limit = banlist[card_id]
                if count > limit:
                    errors.append(
                        f"card_id {card_id} has {count} copies, exceeding GOAT banlist limit {limit}"
                    )
        else:
            if count > 3:
                errors.append(f"card_id {card_id} has {count} copies, exceeding max 3 copies")

    return errors


def load_json_schema(schema_name: str) -> dict[str, Any]:
    """Load one of the five canonical JSON Schema documents from core/schema/."""
    if schema_name not in SCHEMA_FILES:
        raise ValueError(
            f"Unknown schema_name {schema_name!r}; expected one of {sorted(SCHEMA_FILES)}"
        )
    schema_path = SCHEMA_DIR / SCHEMA_FILES[schema_name]
    with schema_path.open("r", encoding="utf-8") as fh:
        loaded = json.load(fh)
    if not isinstance(loaded, dict):
        raise ValueError(f"Schema file {schema_path} did not contain a JSON object")
    return loaded


def _validate_player_state_structure(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    try:
        state = from_dict(PlayerState, data)
    except (TypeError, ValueError) as exc:
        return [str(exc)]

    if state.schema_version != SCHEMA_VERSION:
        errors.append(
            f"PlayerState.schema_version must be {SCHEMA_VERSION!r}, got {state.schema_version!r}"
        )
    if state.step_index < 0:
        errors.append("PlayerState.step_index must be >= 0")
    if state.perspective_player not in (0, 1):
        errors.append("PlayerState.perspective_player must be 0 or 1")
    if state.turn_player not in (0, 1):
        errors.append("PlayerState.turn_player must be 0 or 1")
    if state.turn_count < 0:
        errors.append("PlayerState.turn_count must be >= 0")
    if state.normal_summon_remaining not in (0, 1):
        errors.append("PlayerState.normal_summon_remaining must be 0 or 1")

    for label, board in (("self_state", state.self_state), ("opponent_state", state.opponent_state)):
        if board.lp < 0:
            errors.append(f"{label}.lp must be >= 0")
        if board.deck_count < 0:
            errors.append(f"{label}.deck_count must be >= 0")
        if board.fusion_deck_count < 0:
            errors.append(f"{label}.fusion_deck_count must be >= 0")
        if board.hand_count < 0:
            errors.append(f"{label}.hand_count must be >= 0")
        if len(board.monster_zones) != MONSTER_ZONE_COUNT:
            errors.append(
                f"{label}.monster_zones must have length {MONSTER_ZONE_COUNT}, "
                f"got {len(board.monster_zones)}"
            )
        if len(board.spell_trap_zones) != SPELL_TRAP_ZONE_COUNT:
            errors.append(
                f"{label}.spell_trap_zones must have length {SPELL_TRAP_ZONE_COUNT}, "
                f"got {len(board.spell_trap_zones)}"
            )

    if state.prompt is not None:
        if state.prompt.acting_player not in (0, 1):
            errors.append("PlayerState.prompt.acting_player must be 0 or 1")
        if state.prompt.min_select < 0 or state.prompt.max_select < 0:
            errors.append("PlayerState.prompt min_select/max_select must be >= 0")

    errors.extend(validate_player_view_privacy(state))
    return errors


def _validate_legal_action_structure(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    try:
        action = from_dict(LegalAction, data)
    except (TypeError, ValueError) as exc:
        return [str(exc)]

    if action.action_index < 0:
        errors.append("LegalAction.action_index must be >= 0")
    if action.source_card_id < 0:
        errors.append("LegalAction.source_card_id must be >= 0")
    if action.source_sequence < -1:
        errors.append("LegalAction.source_sequence must be >= -1")
    if action.target_zone is not None and action.target_zone < 0:
        errors.append("LegalAction.target_zone must be >= 0 when set")
    if action.effect_desc_id < 0:
        errors.append("LegalAction.effect_desc_id must be >= 0")
    if action.announce_value < 0:
        errors.append("LegalAction.announce_value must be >= 0")
    if action.engine_raw_code < 0:
        errors.append("LegalAction.engine_raw_code must be >= 0")
    return errors


def _validate_deck_structure(data: dict[str, Any]) -> list[str]:
    try:
        deck = from_dict(DeckList, data)
    except (TypeError, ValueError) as exc:
        return [str(exc)]
    errors: list[str] = []
    if len(deck.main_deck) < 40 or len(deck.main_deck) > 60:
        errors.append(f"DeckList.main_deck must have 40..60 cards, got {len(deck.main_deck)}")
    if len(deck.side_deck) > 15:
        errors.append(f"DeckList.side_deck must have 0..15 cards, got {len(deck.side_deck)}")
    for field_name, cards in (
        ("main_deck", deck.main_deck),
        ("fusion_deck", deck.fusion_deck),
        ("side_deck", deck.side_deck),
    ):
        for idx, cid in enumerate(cards):
            if cid < 1:
                errors.append(f"DeckList.{field_name}[{idx}] must be >= 1")
    return errors


def _validate_replay_structure(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    try:
        replay = from_dict(Replay, data)
    except (TypeError, ValueError) as exc:
        return [str(exc)]

    if replay.schema_version != SCHEMA_VERSION:
        errors.append(f"Replay.schema_version must be {SCHEMA_VERSION!r}")
    if replay.duel_format != "goat_2005_04":
        errors.append(f"Replay.duel_format must be 'goat_2005_04', got {replay.duel_format!r}")
    if not _HEX_FLAGS_RE.match(replay.duel_flags_hex):
        errors.append(f"Replay.duel_flags_hex must match ^0x[0-9a-fA-F]+$, got {replay.duel_flags_hex!r}")
    if len(replay.rng_seed) != 4:
        errors.append(f"Replay.rng_seed must have length 4 (Xoshiro256), got {len(replay.rng_seed)}")
    else:
        for idx, word in enumerate(replay.rng_seed):
            if word < 0 or word > _UINT64_MAX:
                errors.append(f"Replay.rng_seed[{idx}] out of uint64 range")
    if len(replay.decks) != 2:
        errors.append(f"Replay.decks must have length 2, got {len(replay.decks)}")
    else:
        for idx, deck in enumerate(replay.decks):
            if len(deck.main_deck) < 40 or len(deck.main_deck) > 60:
                errors.append(
                    f"Replay.decks[{idx}].main_deck must have 40..60 cards, got {len(deck.main_deck)}"
                )
            if len(deck.side_deck) > 15:
                errors.append(
                    f"Replay.decks[{idx}].side_deck must have 0..15 cards, got {len(deck.side_deck)}"
                )
    if replay.starting_player not in (0, 1):
        errors.append("Replay.starting_player must be 0 or 1")
    for idx, cmd in enumerate(replay.commands):
        if cmd.step_index < 0:
            errors.append(f"Replay.commands[{idx}].step_index must be >= 0")
        if cmd.player not in (0, 1):
            errors.append(f"Replay.commands[{idx}].player must be 0 or 1")
        if cmd.action_index < 0:
            errors.append(f"Replay.commands[{idx}].action_index must be >= 0")
    if replay.result.winner not in (0, 1, None):
        errors.append("Replay.result.winner must be 0, 1, or None")
    if len(replay.result.final_lp) != 2:
        errors.append(f"Replay.result.final_lp must have length 2, got {len(replay.result.final_lp)}")
    elif any(lp < 0 for lp in replay.result.final_lp):
        errors.append("Replay.result.final_lp entries must be >= 0")
    return errors


def _validate_embedding_index_structure(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    try:
        idx = from_dict(EmbeddingIndex, data)
    except (TypeError, ValueError) as exc:
        return [str(exc)]

    if idx.schema_version != SCHEMA_VERSION:
        errors.append(f"EmbeddingIndex.schema_version must be {SCHEMA_VERSION!r}")
    if not idx.model_name:
        errors.append("EmbeddingIndex.model_name must be non-empty")
    if idx.embedding_dim < 1:
        errors.append("EmbeddingIndex.embedding_dim must be >= 1")
    if idx.dtype not in _VALID_DTYPES:
        errors.append(f"EmbeddingIndex.dtype must be one of {sorted(_VALID_DTYPES)}, got {idx.dtype!r}")
    if not idx.file_path:
        errors.append("EmbeddingIndex.file_path must be non-empty")
    if any(cid < 1 for cid in idx.card_ids):
        errors.append("EmbeddingIndex.card_ids must contain positive integers >= 1")
    if len(set(idx.card_ids)) != len(idx.card_ids):
        errors.append("EmbeddingIndex.card_ids must not contain duplicates")
    if not _SHA256_RE.match(idx.sha256):
        errors.append("EmbeddingIndex.sha256 must be a 64-character hex string")
    return errors


_STRUCTURAL_VALIDATORS: dict[str, Any] = {
    "player_state": _validate_player_state_structure,
    "legal_action": _validate_legal_action_structure,
    "deck": _validate_deck_structure,
    "replay": _validate_replay_structure,
    "embedding_index": _validate_embedding_index_structure,
}


def validate_structure(data: dict[str, Any], schema_name: str) -> list[str]:
    """Run built-in Python stdlib structural validation for a canonical schema payload."""
    if schema_name not in _STRUCTURAL_VALIDATORS:
        raise ValueError(
            f"Unknown schema_name {schema_name!r}; expected one of {sorted(_STRUCTURAL_VALIDATORS)}"
        )
    if not isinstance(data, dict):
        return [f"{schema_name} payload must be a dict, got {type(data).__name__}"]
    return _STRUCTURAL_VALIDATORS[schema_name](data)


def validate_against_json_schema(
    data: dict[str, Any],
    schema_name: str,
    *,
    use_jsonschema: bool = True,
) -> list[str]:
    """Validate a JSON-compatible dictionary against the canonical schema.

    Uses `jsonschema.Draft202012Validator` when installed and `use_jsonschema=True`,
    and always runs the built-in stdlib structural validator so offline environments
    receive full coverage.
    """
    errors: list[str] = []
    if use_jsonschema and HAS_JSONSCHEMA and jsonschema is not None:
        schema = load_json_schema(schema_name)
        validator = jsonschema.Draft202012Validator(schema)
        for err in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path)):
            path = ".".join(str(p) for p in err.absolute_path) or "<root>"
            errors.append(f"[jsonschema] {path}: {err.message}")

    structural_errors = validate_structure(data, schema_name)
    for err_msg in structural_errors:
        if err_msg not in errors:
            errors.append(err_msg)
    return errors
