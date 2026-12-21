"""Deterministic dict/JSON round-trip serialization for canonical schema types.

Uses Python 3.11+ standard library only.
"""

from __future__ import annotations

import json
from dataclasses import fields, is_dataclass
from enum import Enum
from typing import Any, TypeVar

from ygo_goat_core.schema.types import (
    ActionKind,
    CardInstance,
    ChainLink,
    DeckList,
    DuelEvent,
    DuelResult,
    DuelResultReason,
    EmbeddingIndex,
    LegalAction,
    Location,
    Phase,
    PlayerBoardState,
    PlayerState,
    Position,
    PromptContext,
    PromptType,
    Replay,
    ReplayCommand,
    RevealedCard,
    ViewMode,
)

T = TypeVar("T")


def _serialize_value(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _serialize_value(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, list):
        return [_serialize_value(item) for item in value]
    if isinstance(value, tuple):
        return [_serialize_value(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _serialize_value(v) for k, v in value.items()}
    return value


def to_dict(obj: Any) -> dict[str, Any]:
    """Convert any canonical schema dataclass into a JSON-compatible dictionary."""
    if not is_dataclass(obj) or isinstance(obj, type):
        raise TypeError(f"to_dict expects a schema dataclass instance, got {type(obj).__name__}")
    result = _serialize_value(obj)
    assert isinstance(result, dict)
    return result


def to_json(obj: Any, *, indent: int | None = None, sort_keys: bool = False) -> str:
    """Serialize a canonical schema dataclass to a JSON string."""
    return json.dumps(to_dict(obj), indent=indent, sort_keys=sort_keys)


def _require_mapping(data: Any, name: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise TypeError(f"{name} must be a dict, got {type(data).__name__}")
    return data


def _check_keys(
    data: dict[str, Any],
    expected_keys: set[str],
    optional_keys: set[str],
    name: str,
) -> None:
    required_keys = expected_keys - optional_keys
    missing = required_keys - data.keys()
    if missing:
        raise ValueError(f"{name} missing required fields: {sorted(missing)}")
    unknown = data.keys() - expected_keys
    if unknown:
        raise ValueError(f"{name} contains unknown fields: {sorted(unknown)}")


def _as_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field_name} must be an int, got {type(value).__name__}")
    return value


def _as_opt_int(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    return _as_int(value, field_name)


def _as_bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"{field_name} must be a bool, got {type(value).__name__}")
    return value


def _as_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a str, got {type(value).__name__}")
    return value


def _as_int_list(value: Any, field_name: str) -> list[int]:
    if not isinstance(value, list):
        raise TypeError(f"{field_name} must be a list, got {type(value).__name__}")
    return [_as_int(item, f"{field_name}[{idx}]") for idx, item in enumerate(value)]


def _parse_card_instance(data: Any) -> CardInstance:
    d = _require_mapping(data, "CardInstance")
    _check_keys(d, {f.name for f in fields(CardInstance)}, set(), "CardInstance")
    counters_raw = d["counters"]
    if not isinstance(counters_raw, dict):
        raise TypeError("CardInstance.counters must be a dict")
    counters = {
        _as_str(k, "CardInstance.counters key"): _as_int(v, f"CardInstance.counters[{k!r}]")
        for k, v in counters_raw.items()
    }
    return CardInstance(
        instance_id=_as_int(d["instance_id"], "CardInstance.instance_id"),
        card_id=_as_int(d["card_id"], "CardInstance.card_id"),
        official_passcode=_as_int(d["official_passcode"], "CardInstance.official_passcode"),
        controller=_as_int(d["controller"], "CardInstance.controller"),
        owner=_as_int(d["owner"], "CardInstance.owner"),
        location=Location(d["location"]),
        sequence=_as_int(d["sequence"], "CardInstance.sequence"),
        position=Position(d["position"]),
        is_public=_as_bool(d["is_public"], "CardInstance.is_public"),
        is_token=_as_bool(d["is_token"], "CardInstance.is_token"),
        atk=_as_int(d["atk"], "CardInstance.atk"),
        defense=_as_int(d["defense"], "CardInstance.defense"),
        level=_as_int(d["level"], "CardInstance.level"),
        attribute=_as_int(d["attribute"], "CardInstance.attribute"),
        race=_as_int(d["race"], "CardInstance.race"),
        card_type=_as_int(d["card_type"], "CardInstance.card_type"),
        counters=counters,
        equip_target_id=_as_opt_int(d["equip_target_id"], "CardInstance.equip_target_id"),
        turn_set_or_summoned=_as_int(d["turn_set_or_summoned"], "CardInstance.turn_set_or_summoned"),
        attacked_this_turn=_as_bool(d["attacked_this_turn"], "CardInstance.attacked_this_turn"),
        can_change_position=_as_bool(d["can_change_position"], "CardInstance.can_change_position"),
        effect_negated=_as_bool(d["effect_negated"], "CardInstance.effect_negated"),
    )


def _parse_nullable_card_list(value: Any, field_name: str) -> list[CardInstance | None]:
    if not isinstance(value, list):
        raise TypeError(f"{field_name} must be a list, got {type(value).__name__}")
    return [None if item is None else _parse_card_instance(item) for item in value]


def _parse_card_list(value: Any, field_name: str) -> list[CardInstance]:
    if not isinstance(value, list):
        raise TypeError(f"{field_name} must be a list, got {type(value).__name__}")
    return [_parse_card_instance(item) for item in value]


def _parse_player_board_state(data: Any) -> PlayerBoardState:
    d = _require_mapping(data, "PlayerBoardState")
    _check_keys(d, {f.name for f in fields(PlayerBoardState)}, set(), "PlayerBoardState")
    return PlayerBoardState(
        lp=_as_int(d["lp"], "PlayerBoardState.lp"),
        deck_count=_as_int(d["deck_count"], "PlayerBoardState.deck_count"),
        fusion_deck_count=_as_int(d["fusion_deck_count"], "PlayerBoardState.fusion_deck_count"),
        hand_count=_as_int(d["hand_count"], "PlayerBoardState.hand_count"),
        has_priority=_as_bool(d["has_priority"], "PlayerBoardState.has_priority"),
        monster_zones=_parse_nullable_card_list(
            d["monster_zones"], "PlayerBoardState.monster_zones"
        ),
        spell_trap_zones=_parse_nullable_card_list(
            d["spell_trap_zones"], "PlayerBoardState.spell_trap_zones"
        ),
        field_zone=None if d["field_zone"] is None else _parse_card_instance(d["field_zone"]),
        hand=_parse_card_list(d["hand"], "PlayerBoardState.hand"),
        graveyard=_parse_card_list(d["graveyard"], "PlayerBoardState.graveyard"),
        banished=_parse_card_list(d["banished"], "PlayerBoardState.banished"),
        fusion_deck=_parse_card_list(d["fusion_deck"], "PlayerBoardState.fusion_deck"),
        deck=_parse_card_list(d["deck"], "PlayerBoardState.deck"),
    )


def _parse_chain_link(data: Any) -> ChainLink:
    d = _require_mapping(data, "ChainLink")
    _check_keys(d, {f.name for f in fields(ChainLink)}, set(), "ChainLink")
    return ChainLink(
        chain_index=_as_int(d["chain_index"], "ChainLink.chain_index"),
        triggering_player=_as_int(d["triggering_player"], "ChainLink.triggering_player"),
        instance_id=_as_opt_int(d["instance_id"], "ChainLink.instance_id"),
        card_id=_as_int(d["card_id"], "ChainLink.card_id"),
        official_passcode=_as_int(d["official_passcode"], "ChainLink.official_passcode"),
        effect_desc_id=_as_int(d["effect_desc_id"], "ChainLink.effect_desc_id"),
        location=Location(d["location"]),
        sequence=_as_int(d["sequence"], "ChainLink.sequence"),
        target_instance_ids=_as_int_list(
            d["target_instance_ids"], "ChainLink.target_instance_ids"
        ),
        negated=_as_bool(d["negated"], "ChainLink.negated"),
    )


def _parse_revealed_card(data: Any) -> RevealedCard:
    d = _require_mapping(data, "RevealedCard")
    _check_keys(d, {f.name for f in fields(RevealedCard)}, set(), "RevealedCard")
    return RevealedCard(
        card_id=_as_int(d["card_id"], "RevealedCard.card_id"),
        official_passcode=_as_int(d["official_passcode"], "RevealedCard.official_passcode"),
        revealed_turn=_as_int(d["revealed_turn"], "RevealedCard.revealed_turn"),
        reason=_as_str(d["reason"], "RevealedCard.reason"),
    )


def _parse_duel_event(data: Any) -> DuelEvent:
    d = _require_mapping(data, "DuelEvent")
    _check_keys(d, {f.name for f in fields(DuelEvent)}, set(), "DuelEvent")
    return DuelEvent(
        event_type=_as_str(d["event_type"], "DuelEvent.event_type"),
        turn_count=_as_int(d["turn_count"], "DuelEvent.turn_count"),
        phase=Phase(d["phase"]),
        player=_as_int(d["player"], "DuelEvent.player"),
        card_id=_as_int(d["card_id"], "DuelEvent.card_id"),
        instance_id=_as_opt_int(d["instance_id"], "DuelEvent.instance_id"),
        from_location=Location(d["from_location"]),
        to_location=Location(d["to_location"]),
        value=_as_int(d["value"], "DuelEvent.value"),
    )


def _parse_prompt_context(data: Any) -> PromptContext:
    d = _require_mapping(data, "PromptContext")
    _check_keys(d, {f.name for f in fields(PromptContext)}, set(), "PromptContext")
    return PromptContext(
        prompt_type=PromptType(d["prompt_type"]),
        acting_player=_as_int(d["acting_player"], "PromptContext.acting_player"),
        reason_card_id=_as_int(d["reason_card_id"], "PromptContext.reason_card_id"),
        reason_desc_id=_as_int(d["reason_desc_id"], "PromptContext.reason_desc_id"),
        substep_index=_as_int(d["substep_index"], "PromptContext.substep_index"),
        min_select=_as_int(d["min_select"], "PromptContext.min_select"),
        max_select=_as_int(d["max_select"], "PromptContext.max_select"),
        selected_instance_ids=_as_int_list(
            d["selected_instance_ids"], "PromptContext.selected_instance_ids"
        ),
        can_finish=_as_bool(d["can_finish"], "PromptContext.can_finish"),
        can_cancel=_as_bool(d["can_cancel"], "PromptContext.can_cancel"),
    )


def _parse_player_state(data: Any) -> PlayerState:
    d = _require_mapping(data, "PlayerState")
    _check_keys(d, {f.name for f in fields(PlayerState)}, set(), "PlayerState")
    chain_raw = d["chain_stack"]
    if not isinstance(chain_raw, list):
        raise TypeError("PlayerState.chain_stack must be a list")
    known_raw = d["known_opponent_hand"]
    if not isinstance(known_raw, list):
        raise TypeError("PlayerState.known_opponent_hand must be a list")
    events_raw = d["recent_events"]
    if not isinstance(events_raw, list):
        raise TypeError("PlayerState.recent_events must be a list")
    return PlayerState(
        schema_version=_as_str(d["schema_version"], "PlayerState.schema_version"),
        view_mode=ViewMode(d["view_mode"]),
        duel_id=_as_str(d["duel_id"], "PlayerState.duel_id"),
        step_index=_as_int(d["step_index"], "PlayerState.step_index"),
        perspective_player=_as_int(d["perspective_player"], "PlayerState.perspective_player"),
        turn_player=_as_int(d["turn_player"], "PlayerState.turn_player"),
        turn_count=_as_int(d["turn_count"], "PlayerState.turn_count"),
        phase=Phase(d["phase"]),
        is_first_turn=_as_bool(d["is_first_turn"], "PlayerState.is_first_turn"),
        normal_summon_remaining=_as_int(
            d["normal_summon_remaining"], "PlayerState.normal_summon_remaining"
        ),
        self_state=_parse_player_board_state(d["self_state"]),
        opponent_state=_parse_player_board_state(d["opponent_state"]),
        chain_stack=[_parse_chain_link(item) for item in chain_raw],
        used_opt_card_ids=_as_int_list(d["used_opt_card_ids"], "PlayerState.used_opt_card_ids"),
        known_opponent_hand=[_parse_revealed_card(item) for item in known_raw],
        unknown_hand_count=_as_int(d["unknown_hand_count"], "PlayerState.unknown_hand_count"),
        recent_events=[_parse_duel_event(item) for item in events_raw],
        prompt=None if d["prompt"] is None else _parse_prompt_context(d["prompt"]),
    )


def _parse_legal_action(data: Any) -> LegalAction:
    d = _require_mapping(data, "LegalAction")
    _check_keys(d, {f.name for f in fields(LegalAction)}, set(), "LegalAction")
    return LegalAction(
        action_index=_as_int(d["action_index"], "LegalAction.action_index"),
        kind=ActionKind(d["kind"]),
        source_instance_id=_as_opt_int(d["source_instance_id"], "LegalAction.source_instance_id"),
        source_card_id=_as_int(d["source_card_id"], "LegalAction.source_card_id"),
        source_location=Location(d["source_location"]),
        source_sequence=_as_int(d["source_sequence"], "LegalAction.source_sequence"),
        target_instance_id=_as_opt_int(d["target_instance_id"], "LegalAction.target_instance_id"),
        target_zone=_as_opt_int(d["target_zone"], "LegalAction.target_zone"),
        effect_desc_id=_as_int(d["effect_desc_id"], "LegalAction.effect_desc_id"),
        position_value=Position(d["position_value"]),
        phase_target=None if d["phase_target"] is None else Phase(d["phase_target"]),
        announce_value=_as_int(d["announce_value"], "LegalAction.announce_value"),
        engine_raw_code=_as_int(d["engine_raw_code"], "LegalAction.engine_raw_code"),
    )


def _parse_deck_list(data: Any) -> DeckList:
    d = _require_mapping(data, "DeckList")
    _check_keys(d, {f.name for f in fields(DeckList)}, {"source_ydk_passcodes"}, "DeckList")
    raw_passcodes = d.get("source_ydk_passcodes")
    passcodes: dict[str, list[int]] | None
    if raw_passcodes is None:
        passcodes = None
    else:
        if not isinstance(raw_passcodes, dict):
            raise TypeError("DeckList.source_ydk_passcodes must be a dict or None")
        passcodes = {
            _as_str(k, "DeckList.source_ydk_passcodes key"): _as_int_list(
                v, f"DeckList.source_ydk_passcodes[{k!r}]"
            )
            for k, v in raw_passcodes.items()
        }
    return DeckList(
        name=_as_str(d["name"], "DeckList.name"),
        format_id=_as_str(d["format_id"], "DeckList.format_id"),
        main_deck=_as_int_list(d["main_deck"], "DeckList.main_deck"),
        fusion_deck=_as_int_list(d["fusion_deck"], "DeckList.fusion_deck"),
        side_deck=_as_int_list(d["side_deck"], "DeckList.side_deck"),
        source_ydk_passcodes=passcodes,
    )


def _parse_replay_command(data: Any) -> ReplayCommand:
    d = _require_mapping(data, "ReplayCommand")
    _check_keys(d, {f.name for f in fields(ReplayCommand)}, set(), "ReplayCommand")
    return ReplayCommand(
        step_index=_as_int(d["step_index"], "ReplayCommand.step_index"),
        player=_as_int(d["player"], "ReplayCommand.player"),
        action_index=_as_int(d["action_index"], "ReplayCommand.action_index"),
        prompt_type=PromptType(d["prompt_type"]),
        auto_resolved=_as_bool(d["auto_resolved"], "ReplayCommand.auto_resolved"),
        state_hash=_as_str(d["state_hash"], "ReplayCommand.state_hash"),
    )


def _parse_duel_result(data: Any) -> DuelResult:
    d = _require_mapping(data, "DuelResult")
    _check_keys(d, {f.name for f in fields(DuelResult)}, set(), "DuelResult")
    return DuelResult(
        winner=_as_opt_int(d["winner"], "DuelResult.winner"),
        reason=DuelResultReason(d["reason"]),
        total_turns=_as_int(d["total_turns"], "DuelResult.total_turns"),
        total_agent_steps=_as_int(d["total_agent_steps"], "DuelResult.total_agent_steps"),
        final_lp=_as_int_list(d["final_lp"], "DuelResult.final_lp"),
    )


def _parse_replay(data: Any) -> Replay:
    d = _require_mapping(data, "Replay")
    _check_keys(d, {f.name for f in fields(Replay)}, set(), "Replay")
    decks_raw = d["decks"]
    if not isinstance(decks_raw, list):
        raise TypeError("Replay.decks must be a list")
    commands_raw = d["commands"]
    if not isinstance(commands_raw, list):
        raise TypeError("Replay.commands must be a list")
    return Replay(
        schema_version=_as_str(d["schema_version"], "Replay.schema_version"),
        duel_format=_as_str(d["duel_format"], "Replay.duel_format"),
        core_commit_sha=_as_str(d["core_commit_sha"], "Replay.core_commit_sha"),
        assets_manifest_hash=_as_str(d["assets_manifest_hash"], "Replay.assets_manifest_hash"),
        duel_flags_hex=_as_str(d["duel_flags_hex"], "Replay.duel_flags_hex"),
        rng_seed=_as_int_list(d["rng_seed"], "Replay.rng_seed"),
        decks=[_parse_deck_list(item) for item in decks_raw],
        starting_player=_as_int(d["starting_player"], "Replay.starting_player"),
        commands=[_parse_replay_command(item) for item in commands_raw],
        result=_parse_duel_result(d["result"]),
    )


def _parse_embedding_index(data: Any) -> EmbeddingIndex:
    d = _require_mapping(data, "EmbeddingIndex")
    _check_keys(d, {f.name for f in fields(EmbeddingIndex)}, set(), "EmbeddingIndex")
    return EmbeddingIndex(
        schema_version=_as_str(d["schema_version"], "EmbeddingIndex.schema_version"),
        format_id=_as_str(d["format_id"], "EmbeddingIndex.format_id"),
        model_name=_as_str(d["model_name"], "EmbeddingIndex.model_name"),
        model_revision=_as_str(d["model_revision"], "EmbeddingIndex.model_revision"),
        embedding_dim=_as_int(d["embedding_dim"], "EmbeddingIndex.embedding_dim"),
        dtype=_as_str(d["dtype"], "EmbeddingIndex.dtype"),
        file_path=_as_str(d["file_path"], "EmbeddingIndex.file_path"),
        card_ids=_as_int_list(d["card_ids"], "EmbeddingIndex.card_ids"),
        sha256=_as_str(d["sha256"], "EmbeddingIndex.sha256"),
    )


_PARSERS: dict[type[Any], Any] = {
    CardInstance: _parse_card_instance,
    PlayerBoardState: _parse_player_board_state,
    ChainLink: _parse_chain_link,
    RevealedCard: _parse_revealed_card,
    DuelEvent: _parse_duel_event,
    PromptContext: _parse_prompt_context,
    PlayerState: _parse_player_state,
    LegalAction: _parse_legal_action,
    DeckList: _parse_deck_list,
    ReplayCommand: _parse_replay_command,
    DuelResult: _parse_duel_result,
    Replay: _parse_replay,
    EmbeddingIndex: _parse_embedding_index,
}


def from_dict(cls: type[T], data: dict[str, Any]) -> T:
    """Deserialize a dictionary into the target canonical schema dataclass."""
    parser = _PARSERS.get(cls)
    if parser is None:
        raise TypeError(f"Unsupported schema type for from_dict: {cls!r}")
    return parser(data)


def from_json(cls: type[T], raw: str) -> T:
    """Deserialize a JSON string into the target canonical schema dataclass."""
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise TypeError(f"Expected JSON object for {cls.__name__}, got {type(parsed).__name__}")
    return from_dict(cls, parsed)
