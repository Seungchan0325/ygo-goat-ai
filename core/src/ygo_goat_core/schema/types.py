"""Canonical Python dataclasses and enums mirroring core/include/ygo_goat/schema.hpp
and core/schema/*.schema.json 1:1.

Uses Python 3.11+ standard library only (zero external runtime dependencies).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

SCHEMA_VERSION: str = "0.1.0"
DEFAULT_FORMAT_ID: str = "goat_2005_04"
MONSTER_ZONE_COUNT: int = 5
SPELL_TRAP_ZONE_COUNT: int = 5


class ViewMode(StrEnum):
    PLAYER = "player"
    GOD = "god"


class Phase(StrEnum):
    DP = "DP"
    SP = "SP"
    M1 = "M1"
    BP_START = "BP_START"
    BP_STEP = "BP_STEP"
    BP_DAMAGE = "BP_DAMAGE"
    BP_DAMAGE_CAL = "BP_DAMAGE_CAL"
    BP_END = "BP_END"
    M2 = "M2"
    EP = "EP"


class Location(StrEnum):
    DECK = "DECK"
    HAND = "HAND"
    MONSTER_ZONE = "MONSTER_ZONE"
    SPELL_TRAP_ZONE = "SPELL_TRAP_ZONE"
    FIELD_ZONE = "FIELD_ZONE"
    GRAVEYARD = "GRAVEYARD"
    BANISHED = "BANISHED"
    FUSION_DECK = "FUSION_DECK"
    UNKNOWN = "UNKNOWN"


class Position(StrEnum):
    NONE = "NONE"
    FACEUP_ATTACK = "FACEUP_ATTACK"
    FACEDOWN_ATTACK = "FACEDOWN_ATTACK"
    FACEUP_DEFENSE = "FACEUP_DEFENSE"
    FACEDOWN_DEFENSE = "FACEDOWN_DEFENSE"


class PromptType(StrEnum):
    IDLE_CMD = "IDLE_CMD"
    BATTLE_CMD = "BATTLE_CMD"
    SELECT_CHAIN = "SELECT_CHAIN"
    SELECT_CARD = "SELECT_CARD"
    SELECT_TRIBUTE = "SELECT_TRIBUTE"
    SELECT_SUM = "SELECT_SUM"
    SELECT_UNSELECT_CARD = "SELECT_UNSELECT_CARD"
    SELECT_PLACE = "SELECT_PLACE"
    SELECT_DISFIELD = "SELECT_DISFIELD"
    SELECT_POSITION = "SELECT_POSITION"
    SELECT_EFFECT_YN = "SELECT_EFFECT_YN"
    SELECT_YES_NO = "SELECT_YES_NO"
    SELECT_OPTION = "SELECT_OPTION"
    SORT_CHAIN = "SORT_CHAIN"
    SORT_CARD = "SORT_CARD"
    SELECT_COUNTER = "SELECT_COUNTER"
    ANNOUNCE_RACE = "ANNOUNCE_RACE"
    ANNOUNCE_ATTRIB = "ANNOUNCE_ATTRIB"
    ANNOUNCE_CARD = "ANNOUNCE_CARD"
    ANNOUNCE_NUMBER = "ANNOUNCE_NUMBER"
    ROCK_PAPER_SCISSORS = "ROCK_PAPER_SCISSORS"
    NONE = "NONE"


class ActionKind(StrEnum):
    SUMMON = "SUMMON"
    SET_MONSTER = "SET_MONSTER"
    SPECIAL_SUMMON = "SPECIAL_SUMMON"
    REPOSITION = "REPOSITION"
    SET_SPELL_TRAP = "SET_SPELL_TRAP"
    ACTIVATE_EFFECT = "ACTIVATE_EFFECT"
    ATTACK = "ATTACK"
    DIRECT_ATTACK = "DIRECT_ATTACK"
    CHANGE_PHASE = "CHANGE_PHASE"
    PASS_CHAIN = "PASS_CHAIN"
    CHAIN_ACTIVATE = "CHAIN_ACTIVATE"
    SELECT_CARD = "SELECT_CARD"
    UNSELECT_CARD = "UNSELECT_CARD"
    FINISH_SELECTION = "FINISH_SELECTION"
    CANCEL_SELECTION = "CANCEL_SELECTION"
    SELECT_YES = "SELECT_YES"
    SELECT_NO = "SELECT_NO"
    SELECT_OPTION = "SELECT_OPTION"
    SELECT_POSITION = "SELECT_POSITION"
    SELECT_ZONE = "SELECT_ZONE"
    SELECT_ATTRIBUTE = "SELECT_ATTRIBUTE"
    SELECT_RACE = "SELECT_RACE"
    SELECT_NUMBER = "SELECT_NUMBER"
    SELECT_CARD_NAME = "SELECT_CARD_NAME"
    RPS_ROCK = "RPS_ROCK"
    RPS_PAPER = "RPS_PAPER"
    RPS_SCISSORS = "RPS_SCISSORS"


class DuelResultReason(StrEnum):
    LP_ZERO = "LP_ZERO"
    DECK_OUT = "DECK_OUT"
    EXODIA = "EXODIA"
    DRAW_SIMULTANEOUS = "DRAW_SIMULTANEOUS"
    TURN_LIMIT = "TURN_LIMIT"
    STEP_LIMIT = "STEP_LIMIT"
    LOOP_GUARD = "LOOP_GUARD"
    ENGINE_ERROR = "ENGINE_ERROR"
    IN_PROGRESS = "IN_PROGRESS"


def _empty_monster_zones() -> list[CardInstance | None]:
    return [None] * MONSTER_ZONE_COUNT


def _empty_spell_trap_zones() -> list[CardInstance | None]:
    return [None] * SPELL_TRAP_ZONE_COUNT


def _default_final_lp() -> list[int]:
    return [8000, 8000]


def _default_rng_seed() -> list[int]:
    return [0, 0, 0, 0]


@dataclass
class CardInstance:
    instance_id: int = 0
    card_id: int = 0
    official_passcode: int = 0
    controller: int = 0
    owner: int = 0
    location: Location = Location.UNKNOWN
    sequence: int = -1
    position: Position = Position.NONE
    is_public: bool = False
    is_token: bool = False
    atk: int = 0
    defense: int = 0
    level: int = 0
    attribute: int = 0
    race: int = 0
    card_type: int = 0
    counters: dict[str, int] = field(default_factory=dict)
    equip_target_id: int | None = None
    turn_set_or_summoned: int = 0
    attacked_this_turn: bool = False
    can_change_position: bool = False
    effect_negated: bool = False


@dataclass
class PlayerBoardState:
    lp: int = 8000
    deck_count: int = 0
    fusion_deck_count: int = 0
    hand_count: int = 0
    has_priority: bool = False
    monster_zones: list[CardInstance | None] = field(default_factory=_empty_monster_zones)
    spell_trap_zones: list[CardInstance | None] = field(default_factory=_empty_spell_trap_zones)
    field_zone: CardInstance | None = None
    hand: list[CardInstance] = field(default_factory=list)
    graveyard: list[CardInstance] = field(default_factory=list)
    banished: list[CardInstance] = field(default_factory=list)
    fusion_deck: list[CardInstance] = field(default_factory=list)
    deck: list[CardInstance] = field(default_factory=list)


@dataclass
class ChainLink:
    chain_index: int = 1
    triggering_player: int = 0
    instance_id: int | None = None
    card_id: int = 0
    official_passcode: int = 0
    effect_desc_id: int = 0
    location: Location = Location.UNKNOWN
    sequence: int = -1
    target_instance_ids: list[int] = field(default_factory=list)
    negated: bool = False


@dataclass
class RevealedCard:
    card_id: int = 0
    official_passcode: int = 0
    revealed_turn: int = 0
    reason: str = ""


@dataclass
class DuelEvent:
    event_type: str = ""
    turn_count: int = 0
    phase: Phase = Phase.DP
    player: int = 0
    card_id: int = 0
    instance_id: int | None = None
    from_location: Location = Location.UNKNOWN
    to_location: Location = Location.UNKNOWN
    value: int = 0


@dataclass
class PromptContext:
    prompt_type: PromptType = PromptType.NONE
    acting_player: int = 0
    reason_card_id: int = 0
    reason_desc_id: int = 0
    substep_index: int = 0
    min_select: int = 0
    max_select: int = 0
    selected_instance_ids: list[int] = field(default_factory=list)
    can_finish: bool = False
    can_cancel: bool = False


@dataclass
class PlayerState:
    schema_version: str = SCHEMA_VERSION
    view_mode: ViewMode = ViewMode.PLAYER
    duel_id: str = ""
    step_index: int = 0
    perspective_player: int = 0
    turn_player: int = 0
    turn_count: int = 1
    phase: Phase = Phase.DP
    is_first_turn: bool = True
    normal_summon_remaining: int = 1
    self_state: PlayerBoardState = field(default_factory=PlayerBoardState)
    opponent_state: PlayerBoardState = field(default_factory=PlayerBoardState)
    chain_stack: list[ChainLink] = field(default_factory=list)
    used_opt_card_ids: list[int] = field(default_factory=list)
    known_opponent_hand: list[RevealedCard] = field(default_factory=list)
    unknown_hand_count: int = 0
    recent_events: list[DuelEvent] = field(default_factory=list)
    prompt: PromptContext | None = None


@dataclass
class LegalAction:
    action_index: int = 0
    kind: ActionKind = ActionKind.PASS_CHAIN
    source_instance_id: int | None = None
    source_card_id: int = 0
    source_location: Location = Location.UNKNOWN
    source_sequence: int = -1
    target_instance_id: int | None = None
    target_zone: int | None = None
    effect_desc_id: int = 0
    position_value: Position = Position.NONE
    phase_target: Phase | None = None
    announce_value: int = 0
    engine_raw_code: int = 0


@dataclass
class DeckList:
    name: str = ""
    format_id: str = DEFAULT_FORMAT_ID
    main_deck: list[int] = field(default_factory=list)
    fusion_deck: list[int] = field(default_factory=list)
    side_deck: list[int] = field(default_factory=list)
    source_ydk_passcodes: dict[str, list[int]] | None = None


@dataclass
class ReplayCommand:
    step_index: int = 0
    player: int = 0
    action_index: int = 0
    prompt_type: PromptType = PromptType.NONE
    auto_resolved: bool = False
    state_hash: str = ""


@dataclass
class DuelResult:
    winner: int | None = None
    reason: DuelResultReason = DuelResultReason.IN_PROGRESS
    total_turns: int = 0
    total_agent_steps: int = 0
    final_lp: list[int] = field(default_factory=_default_final_lp)


def _default_decks() -> list[DeckList]:
    return [DeckList(), DeckList()]


@dataclass
class Replay:
    schema_version: str = SCHEMA_VERSION
    duel_format: str = DEFAULT_FORMAT_ID
    core_commit_sha: str = ""
    assets_manifest_hash: str = ""
    duel_flags_hex: str = "0x7f80d072c"
    rng_seed: list[int] = field(default_factory=_default_rng_seed)
    decks: list[DeckList] = field(default_factory=_default_decks)
    starting_player: int = 0
    commands: list[ReplayCommand] = field(default_factory=list)
    result: DuelResult = field(default_factory=DuelResult)


@dataclass
class EmbeddingIndex:
    schema_version: str = SCHEMA_VERSION
    format_id: str = DEFAULT_FORMAT_ID
    model_name: str = ""
    model_revision: str = ""
    embedding_dim: int = 0
    dtype: str = "float32"
    file_path: str = ""
    card_ids: list[int] = field(default_factory=list)
    sha256: str = ""
