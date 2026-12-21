"""Phase 0-A executable contract, parity, privacy, deck, config, and asset tests.

Runnable BOTH via `pytest` (`pytest core/tests/test_schema_contract.py`) AND via
bare Python 3.11+ stdlib `unittest` (`python core/tests/test_schema_contract.py`
or `python -m unittest discover -s core/tests`), with zero hard runtime dependency
on `pyyaml` or `jsonschema` while still exercising both whenever installed.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sqlite3
import sys
import tempfile
import unittest
from dataclasses import fields as dataclass_fields
from enum import StrEnum
from pathlib import Path
from typing import Any

# Bootstrap `core/src` and `core/tests` even without editable install
_TESTS_DIR = Path(__file__).resolve().parent
_CORE_DIR = _TESTS_DIR.parent
_CORE_SRC_DIR = _CORE_DIR / "src"
for _p in (str(_CORE_SRC_DIR), str(_TESTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from conftest import (  # noqa: E402
    CARD_BLS_GOAT,
    CARD_BLS_OFFICIAL,
    CARD_CHAOS_EMPEROR_DRAGON,
    CARD_EXILED_FORCE,
    CARD_METAMORPHOSIS,
    CARD_NIGHT_ASSAILANT_GOAT,
    CARD_RING_OF_DESTRUCTION,
    CARD_SANGAN_GOAT,
    CARD_SANGAN_OFFICIAL,
    CARD_SCAPEGOAT,
    CARD_SINISTER_SERPENT,
    CARD_THOUSAND_EYES_RESTRICT,
    DEFAULT_RNG_SEED,
    make_legal_filler_deck,
    make_unlimited_fusion_deck,
)
from ygo_goat_core import (  # noqa: E402
    DEFAULT_FORMAT_ID,
    MONSTER_ZONE_COUNT,
    SCHEMA_VERSION,
    SPELL_TRAP_ZONE_COUNT,
    ActionKind,
    CardInstance,
    ChainLink,
    CoreNotBuiltError,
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
    StubDuelHarness,
    ViewMode,
    create_default_harness,
    from_dict,
    from_json,
    load_json_schema,
    to_dict,
    to_json,
    validate_against_json_schema,
    validate_deck_goat,
    validate_legal_actions,
    validate_player_view_privacy,
    validate_structure,
)
from ygo_goat_core.schema import HAS_JSONSCHEMA, SCHEMA_DIR, SCHEMA_FILES  # noqa: E402

SCHEMA_HPP_PATH: Path = _CORE_DIR / "include" / "ygo_goat" / "schema.hpp"
GOAT_CONFIG_PATH: Path = _CORE_DIR / "configs" / "goat_2005_04.yaml"
FETCH_SCRIPT_PATH: Path = _CORE_DIR / "scripts" / "fetch_goat_assets.py"

EXPECTED_ENUMS: dict[str, type[StrEnum]] = {
    "ViewMode": ViewMode,
    "Phase": Phase,
    "Location": Location,
    "Position": Position,
    "PromptType": PromptType,
    "ActionKind": ActionKind,
    "DuelResultReason": DuelResultReason,
}

EXPECTED_STRUCTS: dict[str, type[Any]] = {
    "CardInstance": CardInstance,
    "PlayerBoardState": PlayerBoardState,
    "ChainLink": ChainLink,
    "RevealedCard": RevealedCard,
    "DuelEvent": DuelEvent,
    "PromptContext": PromptContext,
    "PlayerState": PlayerState,
    "LegalAction": LegalAction,
    "DeckList": DeckList,
    "ReplayCommand": ReplayCommand,
    "DuelResult": DuelResult,
    "Replay": Replay,
    "EmbeddingIndex": EmbeddingIndex,
}

# ---------------------------------------------------------------------------
# Helpers: C++17 schema.hpp parser & stdlib YAML parser for goat_2005_04.yaml
# ---------------------------------------------------------------------------


def _strip_cpp_line_comment(line: str) -> str:
    in_quotes = False
    for idx in range(len(line) - 1):
        ch = line[idx]
        if ch == '"' and (idx == 0 or line[idx - 1] != "\\"):
            in_quotes = not in_quotes
        elif not in_quotes and line[idx : idx + 2] == "//":
            return line[:idx]
    return line


def parse_cpp_schema_hpp(hpp_path: Path) -> dict[str, Any]:
    """Parse constants, enum classes, to_string mappings, and structs from schema.hpp."""
    text = hpp_path.read_text(encoding="utf-8")

    # 1. Constants
    constants: dict[str, Any] = {}
    for m in re.finditer(
        r'inline\s+constexpr\s+std::string_view\s+(\w+)\s*=\s*"([^"]+)"\s*;', text
    ):
        constants[m.group(1)] = m.group(2)
    for m in re.finditer(
        r"inline\s+constexpr\s+(?:std::size_t|uint64_t)\s+(\w+)\s*=\s*(0x[0-9a-fA-F]+|\d+)(?:ULL|UL|U)?\s*;",
        text,
    ):
        raw_num = m.group(2)
        constants[m.group(1)] = int(raw_num, 16) if raw_num.lower().startswith("0x") else int(raw_num)

    # 2. Enum class definitions (ordered enumerator names)
    enums: dict[str, list[str]] = {}
    for m in re.finditer(r"enum\s+class\s+(\w+)\s*:\s*\w+\s*\{([^}]*)\}\s*;", text, re.S):
        enum_name = m.group(1)
        body = m.group(2)
        members: list[str] = []
        for raw_line in body.splitlines():
            cleaned = _strip_cpp_line_comment(raw_line).strip()
            if not cleaned:
                continue
            member_match = re.match(r"(\w+)\s*(?:=[^,]+)?,?", cleaned)
            if member_match:
                members.append(member_match.group(1))
        enums[enum_name] = members

    # 3. to_string(<Enum>) string value mappings
    enum_strings: dict[str, dict[str, str]] = {}
    for m in re.finditer(
        r"to_string\((\w+)\s+\w+\)\s+noexcept\s*\{(.*?)\n\}", text, re.S
    ):
        enum_name = m.group(1)
        body = m.group(2)
        mapping: dict[str, str] = {}
        for case_m in re.finditer(
            rf'case\s+{re.escape(enum_name)}::(\w+)\s*:\s*return\s+"([^"]+)"\s*;',
            body,
        ):
            mapping[case_m.group(1)] = case_m.group(2)
        enum_strings[enum_name] = mapping

    # 4. Struct definitions (ordered field names)
    structs: dict[str, list[str]] = {}
    for m in re.finditer(r"struct\s+(\w+)\s*\{(.*?)\n\}\s*;", text, re.S):
        struct_name = m.group(1)
        body = m.group(2)
        field_names: list[str] = []
        for raw_line in body.splitlines():
            cleaned = _strip_cpp_line_comment(raw_line).strip()
            if not cleaned or not cleaned.endswith(";"):
                continue
            # Strip trailing default initializer `= ...` or `{...}`
            lhs = re.split(r"[={]", cleaned, maxsplit=1)[0].rstrip(";").strip()
            ident_match = re.search(r"(\w+)\s*$", lhs)
            if ident_match:
                field_names.append(ident_match.group(1))
        structs[struct_name] = field_names

    return {
        "constants": constants,
        "enums": enums,
        "enum_strings": enum_strings,
        "structs": structs,
    }


def _strip_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return line[:idx]
    return line


def _parse_yaml_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val or val in ("null", "~"):
        return None
    if val == "true":
        return True
    if val == "false":
        return False
    if (val.startswith('"') and val.endswith('"')) or (
        val.startswith("'") and val.endswith("'")
    ):
        return val[1:-1]
    if re.fullmatch(r"0x[0-9a-fA-F]+", val):
        return int(val, 16)
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    return val


def load_yaml_with_stdlib_fallback(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Parse a simple 2-level YAML file using stdlib, plus PyYAML when installed.

    Returns ``(parsed_primary, parsed_stdlib)`` so callers can verify both match.
    """
    text = path.read_text(encoding="utf-8")
    stdlib_parsed: dict[str, Any] = {}
    current_key: str | None = None

    for raw_line in text.splitlines():
        cleaned = _strip_yaml_comment(raw_line).rstrip()
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        stripped = cleaned.strip()

        if indent == 0:
            key, sep, val = stripped.partition(":")
            if not sep:
                continue
            key = key.strip()
            val = val.strip()
            if val:
                stdlib_parsed[key] = _parse_yaml_scalar(val)
                current_key = None
            else:
                current_key = key
                stdlib_parsed[key] = None
        elif indent > 0 and current_key is not None:
            if stripped.startswith("- "):
                if stdlib_parsed[current_key] is None:
                    stdlib_parsed[current_key] = []
                assert isinstance(stdlib_parsed[current_key], list)
                stdlib_parsed[current_key].append(_parse_yaml_scalar(stripped[2:]))
            else:
                k, sep, v = stripped.partition(":")
                if sep:
                    if stdlib_parsed[current_key] is None:
                        stdlib_parsed[current_key] = {}
                    assert isinstance(stdlib_parsed[current_key], dict)
                    stdlib_parsed[current_key][k.strip()] = _parse_yaml_scalar(v)

    try:
        import yaml  # type: ignore[import-not-found]

        primary = yaml.safe_load(text)
        assert isinstance(primary, dict)
        return primary, stdlib_parsed
    except ImportError:
        return stdlib_parsed, stdlib_parsed


def _load_fetch_goat_assets_module() -> Any:
    spec = importlib.util.spec_from_file_location("fetch_goat_assets", FETCH_SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Sample canonical payload builders for contract & privacy tests
# ---------------------------------------------------------------------------


def _make_sample_player_state(*, view_mode: ViewMode = ViewMode.PLAYER) -> PlayerState:
    self_hand_card = CardInstance(
        instance_id=101,
        card_id=CARD_BLS_GOAT,
        official_passcode=CARD_BLS_OFFICIAL,
        controller=0,
        owner=0,
        location=Location.HAND,
        sequence=0,
        position=Position.NONE,
        is_public=False,
        is_token=False,
        atk=3000,
        defense=2500,
        level=8,
        attribute=0x10,
        race=0x1,
        card_type=0x21,
        counters={},
        equip_target_id=None,
        turn_set_or_summoned=0,
        attacked_this_turn=False,
        can_change_position=False,
        effect_negated=False,
    )
    self_monster = CardInstance(
        instance_id=102,
        card_id=CARD_THOUSAND_EYES_RESTRICT,
        official_passcode=CARD_THOUSAND_EYES_RESTRICT,
        controller=0,
        owner=0,
        location=Location.MONSTER_ZONE,
        sequence=0,
        position=Position.FACEUP_ATTACK,
        is_public=True,
        is_token=False,
        atk=1800,
        defense=1000,
        level=1,
        attribute=0x20,
        race=0x2,
        card_type=0x61,
        counters={"0x1": 1},
        equip_target_id=None,
        turn_set_or_summoned=3,
        attacked_this_turn=False,
        can_change_position=True,
        effect_negated=False,
    )
    opp_faceup_monster = CardInstance(
        instance_id=201,
        card_id=CARD_EXILED_FORCE,
        official_passcode=CARD_EXILED_FORCE,
        controller=1,
        owner=1,
        location=Location.MONSTER_ZONE,
        sequence=0,
        position=Position.FACEUP_ATTACK,
        is_public=True,
        is_token=False,
        atk=1000,
        defense=1000,
        level=4,
        attribute=0x1,
        race=0x1,
        card_type=0x21,
        turn_set_or_summoned=2,
    )
    opp_facedown_trap = CardInstance(
        instance_id=202,
        card_id=0 if view_mode == ViewMode.PLAYER else 29401950,
        official_passcode=0 if view_mode == ViewMode.PLAYER else 29401950,
        controller=1,
        owner=1,
        location=Location.SPELL_TRAP_ZONE,
        sequence=0,
        position=Position.FACEDOWN_DEFENSE,
        is_public=False,
        is_token=False,
        turn_set_or_summoned=2,
    )
    opp_hidden_hand = [
        CardInstance(
            instance_id=210 + i,
            card_id=0 if view_mode == ViewMode.PLAYER else CARD_SINISTER_SERPENT,
            official_passcode=0 if view_mode == ViewMode.PLAYER else CARD_SINISTER_SERPENT,
            controller=1,
            owner=1,
            location=Location.HAND,
            sequence=i,
            position=Position.NONE,
            is_public=False,
        )
        for i in range(3)
    ]

    self_board = PlayerBoardState(
        lp=8000,
        deck_count=34,
        fusion_deck_count=25,
        hand_count=1,
        has_priority=True,
        monster_zones=[self_monster, None, None, None, None],
        spell_trap_zones=[None, None, None, None, None],
        field_zone=None,
        hand=[self_hand_card],
        graveyard=[],
        banished=[],
        fusion_deck=[
            CardInstance(
                instance_id=150,
                card_id=CARD_THOUSAND_EYES_RESTRICT,
                official_passcode=CARD_THOUSAND_EYES_RESTRICT,
                controller=0,
                owner=0,
                location=Location.FUSION_DECK,
                sequence=0,
                position=Position.NONE,
                is_public=False,
            )
        ],
        deck=(
            []
            if view_mode == ViewMode.PLAYER
            else [
                CardInstance(
                    instance_id=199,
                    card_id=CARD_SCAPEGOAT,
                    official_passcode=CARD_SCAPEGOAT,
                    controller=0,
                    owner=0,
                    location=Location.DECK,
                    sequence=0,
                    position=Position.NONE,
                    is_public=False,
                )
            ]
        ),
    )

    opp_board = PlayerBoardState(
        lp=7000,
        deck_count=33,
        fusion_deck_count=20,
        hand_count=3,
        has_priority=False,
        monster_zones=[opp_faceup_monster, None, None, None, None],
        spell_trap_zones=[opp_facedown_trap, None, None, None, None],
        field_zone=None,
        hand=opp_hidden_hand,
        graveyard=[],
        banished=[],
        fusion_deck=(
            []
            if view_mode == ViewMode.PLAYER
            else [
                CardInstance(
                    instance_id=250,
                    card_id=CARD_THOUSAND_EYES_RESTRICT,
                    official_passcode=CARD_THOUSAND_EYES_RESTRICT,
                    controller=1,
                    owner=1,
                    location=Location.FUSION_DECK,
                    sequence=0,
                    position=Position.NONE,
                    is_public=False,
                )
            ]
        ),
        deck=(
            []
            if view_mode == ViewMode.PLAYER
            else [
                CardInstance(
                    instance_id=299,
                    card_id=CARD_METAMORPHOSIS,
                    official_passcode=CARD_METAMORPHOSIS,
                    controller=1,
                    owner=1,
                    location=Location.DECK,
                    sequence=0,
                    position=Position.NONE,
                    is_public=False,
                )
            ]
        ),
    )

    return PlayerState(
        schema_version=SCHEMA_VERSION,
        view_mode=view_mode,
        duel_id="duel-goat-0001",
        step_index=7,
        perspective_player=0,
        turn_player=0,
        turn_count=3,
        phase=Phase.M1,
        is_first_turn=False,
        normal_summon_remaining=1,
        self_state=self_board,
        opponent_state=opp_board,
        chain_stack=[
            ChainLink(
                chain_index=1,
                triggering_player=0,
                instance_id=102,
                card_id=CARD_THOUSAND_EYES_RESTRICT,
                official_passcode=CARD_THOUSAND_EYES_RESTRICT,
                effect_desc_id=1001,
                location=Location.MONSTER_ZONE,
                sequence=0,
                target_instance_ids=[201],
                negated=False,
            )
        ],
        used_opt_card_ids=[CARD_THOUSAND_EYES_RESTRICT],
        known_opponent_hand=[
            RevealedCard(
                card_id=CARD_SANGAN_GOAT,
                official_passcode=CARD_SANGAN_OFFICIAL,
                revealed_turn=2,
                reason="SEARCH_FROM_DECK",
            )
        ],
        unknown_hand_count=2,
        recent_events=[
            DuelEvent(
                event_type="SPECIAL_SUMMON",
                turn_count=3,
                phase=Phase.M1,
                player=0,
                card_id=CARD_THOUSAND_EYES_RESTRICT,
                instance_id=102,
                from_location=Location.FUSION_DECK,
                to_location=Location.MONSTER_ZONE,
                value=0,
            )
        ],
        prompt=PromptContext(
            prompt_type=PromptType.SELECT_CARD,
            acting_player=0,
            reason_card_id=CARD_THOUSAND_EYES_RESTRICT,
            reason_desc_id=1001,
            substep_index=0,
            min_select=1,
            max_select=1,
            selected_instance_ids=[],
            can_finish=False,
            can_cancel=True,
        ),
    )


def _make_sample_replay() -> Replay:
    d0 = make_legal_filler_deck(
        name="goat_p0",
        required_cards=[CARD_BLS_GOAT, CARD_SANGAN_GOAT, CARD_SINISTER_SERPENT],
        fusion_deck=make_unlimited_fusion_deck(25, include_cards=[CARD_THOUSAND_EYES_RESTRICT]),
    )
    d1 = make_legal_filler_deck(
        name="goat_p1",
        required_cards=[CARD_EXILED_FORCE, CARD_RING_OF_DESTRUCTION],
        fusion_deck=make_unlimited_fusion_deck(20),
    )
    return Replay(
        schema_version=SCHEMA_VERSION,
        duel_format=DEFAULT_FORMAT_ID,
        core_commit_sha="v11.0-placeholder",
        assets_manifest_hash="a" * 64,
        duel_flags_hex="0x7f80d072c",
        rng_seed=list(DEFAULT_RNG_SEED),
        decks=[d0, d1],
        starting_player=0,
        commands=[
            ReplayCommand(
                step_index=0,
                player=0,
                action_index=0,
                prompt_type=PromptType.IDLE_CMD,
                auto_resolved=False,
                state_hash="deadbeef",
            )
        ],
        result=DuelResult(
            winner=None,
            reason=DuelResultReason.DRAW_SIMULTANEOUS,
            total_turns=4,
            total_agent_steps=12,
            final_lp=[0, 0],
        ),
    )


def _make_sample_embedding_index() -> EmbeddingIndex:
    return EmbeddingIndex(
        schema_version=SCHEMA_VERSION,
        format_id=DEFAULT_FORMAT_ID,
        model_name="BAAI/bge-m3",
        model_revision="main",
        embedding_dim=1024,
        dtype="float32",
        file_path="core/embeddings/goat_2005_04_bge_m3.npy",
        card_ids=[
            CARD_EXILED_FORCE,
            CARD_BLS_GOAT,
            CARD_SANGAN_GOAT,
            CARD_RING_OF_DESTRUCTION,
            CARD_SINISTER_SERPENT,
            CARD_SCAPEGOAT,
            CARD_METAMORPHOSIS,
            CARD_THOUSAND_EYES_RESTRICT,
        ],
        sha256="0123456789abcdef" * 4,
    )


# ---------------------------------------------------------------------------
# Test Suites (unittest.TestCase -> compatible with both pytest and unittest)
# ---------------------------------------------------------------------------


class TestJsonSchemasAndRoundTrip(unittest.TestCase):
    """(a) Draft 2020-12 JSON Schema checks & (b) Python dataclass round-trip."""

    def test_a_all_five_json_schemas_valid_draft_2020_12(self) -> None:
        self.assertEqual(
            set(SCHEMA_FILES.keys()),
            {"player_state", "legal_action", "replay", "deck", "embedding_index"},
        )
        for name, filename in SCHEMA_FILES.items():
            path = SCHEMA_DIR / filename
            self.assertTrue(path.is_file(), f"Missing JSON schema file: {path}")
            schema = load_json_schema(name)
            self.assertEqual(
                schema.get("$schema"),
                "https://json-schema.org/draft/2020-12/schema",
                f"{filename} must declare Draft 2020-12 $schema",
            )
            self.assertEqual(schema.get("type"), "object")
            self.assertIs(
                schema.get("additionalProperties"),
                False,
                f"{filename} root schema must set additionalProperties: false",
            )
            props = schema.get("properties", {})
            required = set(schema.get("required", []))
            self.assertTrue(
                required.issubset(props.keys()),
                f"{filename} required keys missing from properties",
            )
            for def_name, def_schema in schema.get("$defs", {}).items():
                if def_schema.get("type") == "object":
                    self.assertIs(
                        def_schema.get("additionalProperties"),
                        False,
                        f"{filename} $defs.{def_name} must set additionalProperties: false",
                    )

            if HAS_JSONSCHEMA:
                import jsonschema  # type: ignore[import-untyped]

                jsonschema.Draft202012Validator.check_schema(schema)

    def test_b_round_trip_and_schema_validation_all_five_root_types(self) -> None:
        player_state = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        god_state = _make_sample_player_state(view_mode=ViewMode.GOD)
        legal_action = LegalAction(
            action_index=0,
            kind=ActionKind.ACTIVATE_EFFECT,
            source_instance_id=102,
            source_card_id=CARD_THOUSAND_EYES_RESTRICT,
            source_location=Location.MONSTER_ZONE,
            source_sequence=0,
            target_instance_id=201,
            target_zone=None,
            effect_desc_id=1001,
            position_value=Position.NONE,
            phase_target=None,
            announce_value=0,
            engine_raw_code=0x00010005,
        )
        deck = make_legal_filler_deck(
            name="goat_control",
            required_cards=[CARD_BLS_GOAT, CARD_SANGAN_GOAT],
            fusion_deck=make_unlimited_fusion_deck(25, include_cards=[CARD_THOUSAND_EYES_RESTRICT]),
            side_deck=[CARD_EXILED_FORCE, CARD_RING_OF_DESTRUCTION],
        )
        deck.source_ydk_passcodes = {
            "main": [CARD_BLS_OFFICIAL, CARD_SANGAN_OFFICIAL],
            "extra": [CARD_THOUSAND_EYES_RESTRICT],
            "side": [CARD_EXILED_FORCE, CARD_RING_OF_DESTRUCTION],
        }
        replay = _make_sample_replay()
        emb_index = _make_sample_embedding_index()

        cases: list[tuple[type[Any], Any, str]] = [
            (PlayerState, player_state, "player_state"),
            (PlayerState, god_state, "player_state"),
            (LegalAction, legal_action, "legal_action"),
            (DeckList, deck, "deck"),
            (Replay, replay, "replay"),
            (EmbeddingIndex, emb_index, "embedding_index"),
        ]

        for cls, obj, schema_name in cases:
            with self.subTest(cls=cls.__name__, schema=schema_name):
                as_dict = to_dict(obj)
                self.assertEqual(from_dict(cls, as_dict), obj)
                as_json = to_json(obj)
                self.assertEqual(from_json(cls, as_json), obj)

                errors = validate_against_json_schema(as_dict, schema_name)
                self.assertEqual(errors, [], f"Unexpected validation errors for {schema_name}: {errors}")

                # Stdlib-only path must also pass cleanly
                stdlib_errors = validate_structure(as_dict, schema_name)
                self.assertEqual(stdlib_errors, [])

    def test_b_negative_validation_rejects_unknown_fields_and_bad_values(self) -> None:
        # Unknown field rejected on DeckList and LegalAction
        bad_action = to_dict(LegalAction())
        bad_action["prompt_text"] = "Select a monster"
        self.assertTrue(validate_against_json_schema(bad_action, "legal_action"))
        with self.assertRaises(ValueError):
            from_dict(LegalAction, bad_action)

        # Invalid SHA-256 and duplicate card_ids rejected on EmbeddingIndex
        bad_emb = to_dict(_make_sample_embedding_index())
        bad_emb["sha256"] = "not-a-sha256"
        bad_emb["card_ids"] = [CARD_EXILED_FORCE, CARD_EXILED_FORCE]
        emb_errors = validate_against_json_schema(bad_emb, "embedding_index")
        self.assertGreaterEqual(len(emb_errors), 2)

        # Invalid rng_seed length & hex flags rejected on Replay
        bad_replay = to_dict(_make_sample_replay())
        bad_replay["rng_seed"] = [1, 2, 3]
        bad_replay["duel_flags_hex"] = "7f80d072c"
        replay_errors = validate_against_json_schema(bad_replay, "replay")
        self.assertGreaterEqual(len(replay_errors), 2)


class TestCrossLanguageSchemaParity(unittest.TestCase):
    """(c) 100% enum + struct/field parity across schema.hpp, types.py, and JSON Schemas."""

    def test_c_cpp_header_vs_python_types_and_json_schemas(self) -> None:
        cpp = parse_cpp_schema_hpp(SCHEMA_HPP_PATH)

        # Constants parity
        self.assertEqual(cpp["constants"]["SCHEMA_VERSION"], SCHEMA_VERSION)
        self.assertEqual(cpp["constants"]["DEFAULT_FORMAT_ID"], DEFAULT_FORMAT_ID)
        self.assertEqual(cpp["constants"]["MONSTER_ZONE_COUNT"], MONSTER_ZONE_COUNT)
        self.assertEqual(cpp["constants"]["SPELL_TRAP_ZONE_COUNT"], SPELL_TRAP_ZONE_COUNT)
        self.assertEqual(cpp["constants"]["DUEL_MODE_GOAT_EXPECTED_FLAGS"], 0x7F80D072C)

        # Enum set, member names, and string values parity (C++ <-> Python)
        self.assertEqual(set(cpp["enums"].keys()), set(EXPECTED_ENUMS.keys()))
        self.assertEqual(set(cpp["enum_strings"].keys()), set(EXPECTED_ENUMS.keys()))

        for enum_name, py_enum in EXPECTED_ENUMS.items():
            py_member_names = [member.name for member in py_enum]
            py_member_values = [member.value for member in py_enum]

            self.assertEqual(
                cpp["enums"][enum_name],
                py_member_names,
                f"C++/Python enum member mismatch for {enum_name}",
            )
            cpp_values = [cpp["enum_strings"][enum_name][m] for m in cpp["enums"][enum_name]]
            self.assertEqual(
                cpp_values,
                py_member_values,
                f"C++ to_string() / Python value mismatch for {enum_name}",
            )

        # Struct / dataclass set and exact ordered field names parity (C++ <-> Python)
        self.assertEqual(set(cpp["structs"].keys()), set(EXPECTED_STRUCTS.keys()))
        for struct_name, py_cls in EXPECTED_STRUCTS.items():
            py_fields = [f.name for f in dataclass_fields(py_cls)]
            self.assertEqual(
                cpp["structs"][struct_name],
                py_fields,
                f"C++/Python field mismatch for struct {struct_name}",
            )

        # JSON Schema parity for every enum and every object type across all 5 files
        schema_root_map: dict[str, str] = {
            "player_state": "PlayerState",
            "legal_action": "LegalAction",
            "replay": "Replay",
            "deck": "DeckList",
            "embedding_index": "EmbeddingIndex",
        }
        seen_json_structs: set[str] = set()
        seen_json_enums: set[str] = set()

        for schema_key, root_struct_name in schema_root_map.items():
            schema = load_json_schema(schema_key)
            self.assertEqual(schema["title"], root_struct_name)
            json_props = list(schema["properties"].keys())
            py_fields = [f.name for f in dataclass_fields(EXPECTED_STRUCTS[root_struct_name])]
            self.assertEqual(
                json_props,
                py_fields,
                f"JSON Schema {schema_key} root properties differ from {root_struct_name}",
            )
            seen_json_structs.add(root_struct_name)

            for def_name, def_obj in schema.get("$defs", {}).items():
                if def_name in EXPECTED_ENUMS:
                    py_values = [m.value for m in EXPECTED_ENUMS[def_name]]
                    self.assertEqual(
                        def_obj["enum"],
                        py_values,
                        f"JSON Schema {schema_key}.$defs.{def_name} enum values mismatch",
                    )
                    seen_json_enums.add(def_name)
                elif def_name in EXPECTED_STRUCTS:
                    json_def_props = list(def_obj["properties"].keys())
                    py_def_fields = [f.name for f in dataclass_fields(EXPECTED_STRUCTS[def_name])]
                    self.assertEqual(
                        json_def_props,
                        py_def_fields,
                        f"JSON Schema {schema_key}.$defs.{def_name} properties mismatch",
                    )
                    seen_json_structs.add(def_name)

        self.assertEqual(seen_json_enums, set(EXPECTED_ENUMS.keys()))
        self.assertEqual(seen_json_structs, set(EXPECTED_STRUCTS.keys()))


class TestPlayerViewPrivacyInvariants(unittest.TestCase):
    """(d) Strict PlayerView redaction and GodView exemption checks."""

    def test_d_valid_redacted_player_view_passes(self) -> None:
        state = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        self.assertEqual(validate_player_view_privacy(state), [])
        self.assertEqual(validate_against_json_schema(to_dict(state), "player_state"), [])

        # Empty opponent_state.hand list with valid known + unknown counts is also valid
        state.opponent_state.hand = []
        self.assertEqual(validate_player_view_privacy(state), [])
        self.assertEqual(validate_against_json_schema(to_dict(state), "player_state"), [])

    def test_d_rejects_opponent_hidden_hand_leaks(self) -> None:
        # Non-zero card_id
        s1 = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        s1.opponent_state.hand[0].card_id = CARD_SINISTER_SERPENT
        self.assertTrue(validate_player_view_privacy(s1))
        self.assertTrue(validate_against_json_schema(to_dict(s1), "player_state"))

        # Non-zero official_passcode
        s2 = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        s2.opponent_state.hand[0].official_passcode = CARD_SINISTER_SERPENT
        self.assertTrue(validate_player_view_privacy(s2))
        self.assertTrue(validate_against_json_schema(to_dict(s2), "player_state"))

        # is_public == True
        s3 = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        s3.opponent_state.hand[0].is_public = True
        self.assertTrue(validate_player_view_privacy(s3))
        self.assertTrue(validate_against_json_schema(to_dict(s3), "player_state"))

    def test_d_rejects_opponent_facedown_field_and_banished_leaks(self) -> None:
        # Face-down Spell/Trap zone with non-zero card_id
        s1 = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        assert s1.opponent_state.spell_trap_zones[0] is not None
        s1.opponent_state.spell_trap_zones[0].card_id = 29401950
        self.assertTrue(validate_player_view_privacy(s1))
        self.assertTrue(validate_against_json_schema(to_dict(s1), "player_state"))

        # Face-down Monster zone with non-zero card_id
        s2 = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        s2.opponent_state.monster_zones[1] = CardInstance(
            instance_id=205,
            card_id=CARD_SANGAN_GOAT,
            official_passcode=0,
            controller=1,
            owner=1,
            location=Location.MONSTER_ZONE,
            sequence=1,
            position=Position.FACEDOWN_DEFENSE,
            is_public=False,
        )
        self.assertTrue(validate_player_view_privacy(s2))
        self.assertTrue(validate_against_json_schema(to_dict(s2), "player_state"))

        # Face-down Field zone with non-zero card_id
        s3 = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        s3.opponent_state.field_zone = CardInstance(
            instance_id=206,
            card_id=59197169,
            official_passcode=59197169,
            controller=1,
            owner=1,
            location=Location.FIELD_ZONE,
            sequence=0,
            position=Position.FACEDOWN_DEFENSE,
            is_public=False,
        )
        self.assertTrue(validate_player_view_privacy(s3))

        # Face-down banished card with non-zero card_id
        s4 = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        s4.opponent_state.banished.append(
            CardInstance(
                instance_id=207,
                card_id=CARD_EXILED_FORCE,
                official_passcode=CARD_EXILED_FORCE,
                controller=1,
                owner=1,
                location=Location.BANISHED,
                sequence=0,
                position=Position.FACEDOWN_ATTACK,
                is_public=False,
            )
        )
        self.assertTrue(validate_player_view_privacy(s4))

    def test_d_rejects_deck_and_fusion_deck_leaks_in_player_view(self) -> None:
        hidden_card = CardInstance(
            instance_id=300,
            card_id=CARD_SCAPEGOAT,
            official_passcode=CARD_SCAPEGOAT,
            controller=1,
            owner=1,
            location=Location.DECK,
            sequence=0,
            position=Position.NONE,
            is_public=False,
        )

        # Non-empty opponent deck
        s1 = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        s1.opponent_state.deck = [hidden_card]
        self.assertTrue(validate_player_view_privacy(s1))
        self.assertTrue(validate_against_json_schema(to_dict(s1), "player_state"))

        # Non-empty opponent fusion_deck
        s2 = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        s2.opponent_state.fusion_deck = [hidden_card]
        self.assertTrue(validate_player_view_privacy(s2))
        self.assertTrue(validate_against_json_schema(to_dict(s2), "player_state"))

        # Non-empty self deck
        s3 = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        s3.self_state.deck = [hidden_card]
        self.assertTrue(validate_player_view_privacy(s3))
        self.assertTrue(validate_against_json_schema(to_dict(s3), "player_state"))

    def test_d_rejects_hand_count_mismatch_and_permits_god_view(self) -> None:
        s_bad = _make_sample_player_state(view_mode=ViewMode.PLAYER)
        s_bad.unknown_hand_count = 5  # hand_count is 3, known is 1 -> 1 + 5 != 3
        errors = validate_player_view_privacy(s_bad)
        self.assertTrue(any("hand_count" in e for e in errors))

        # GodView allows full unredacted visibility
        god = _make_sample_player_state(view_mode=ViewMode.GOD)
        self.assertTrue(god.self_state.deck)
        self.assertTrue(god.opponent_state.deck)
        self.assertTrue(god.opponent_state.fusion_deck)
        self.assertNotEqual(god.opponent_state.hand[0].card_id, 0)
        self.assertEqual(validate_player_view_privacy(god), [])
        self.assertEqual(validate_against_json_schema(to_dict(god), "player_state"), [])


class TestLegalActionInvariants(unittest.TestCase):
    """(e) Contiguous 0..K-1 indices, zero NL prompt text, atomic step consistency."""

    def test_e_contiguous_indices_and_zero_nl_prompt_fields(self) -> None:
        prompt = PromptContext(
            prompt_type=PromptType.IDLE_CMD,
            acting_player=0,
            can_finish=False,
            can_cancel=False,
        )
        valid_actions = [
            LegalAction(action_index=0, kind=ActionKind.SUMMON, source_card_id=CARD_EXILED_FORCE),
            LegalAction(action_index=1, kind=ActionKind.CHANGE_PHASE, phase_target=Phase.EP),
        ]
        self.assertEqual(validate_legal_actions(valid_actions, prompt), [])

        # Non-contiguous index rejected
        non_contiguous = [
            LegalAction(action_index=0, kind=ActionKind.SUMMON),
            LegalAction(action_index=2, kind=ActionKind.CHANGE_PHASE, phase_target=Phase.EP),
        ]
        self.assertTrue(validate_legal_actions(non_contiguous, prompt))

        # Starting at 1 instead of 0 rejected
        shifted = [LegalAction(action_index=1, kind=ActionKind.PASS_CHAIN)]
        self.assertTrue(validate_legal_actions(shifted, prompt))

        # No prompt active -> must have 0 actions
        self.assertEqual(validate_legal_actions([], None), [])
        self.assertTrue(validate_legal_actions(valid_actions, None))
        self.assertTrue(validate_legal_actions([], prompt))

        # Zero natural-language prompt text fields in LegalAction schema
        schema = load_json_schema("legal_action")
        forbidden_tokens = ("text", "prompt", "description", "label", "message", "string", "name")
        for prop_name, prop_spec in schema["properties"].items():
            lowered = prop_name.lower()
            self.assertFalse(
                any(tok in lowered for tok in forbidden_tokens),
                f"LegalAction must not expose NL text field: {prop_name}",
            )
            # Only enum $refs (not free-form string) are allowed as strings
            self.assertNotEqual(
                prop_spec.get("type"),
                "string",
                f"LegalAction property {prop_name} must not be a free-form string",
            )

    def test_e_sequential_atomic_step_finish_and_cancel_consistency(self) -> None:
        p_finish = PromptContext(
            prompt_type=PromptType.SELECT_CARD,
            acting_player=0,
            min_select=1,
            max_select=2,
            selected_instance_ids=[101],
            can_finish=True,
            can_cancel=False,
        )
        act_select = LegalAction(action_index=0, kind=ActionKind.SELECT_CARD)
        act_finish = LegalAction(action_index=1, kind=ActionKind.FINISH_SELECTION)
        act_cancel = LegalAction(action_index=1, kind=ActionKind.CANCEL_SELECTION)

        self.assertEqual(validate_legal_actions([act_select, act_finish], p_finish), [])
        # Missing FINISH_SELECTION when can_finish=True
        self.assertTrue(validate_legal_actions([act_select], p_finish))
        # Unexpected CANCEL_SELECTION when can_cancel=False
        self.assertTrue(
            validate_legal_actions(
                [
                    act_select,
                    act_finish,
                    LegalAction(action_index=2, kind=ActionKind.CANCEL_SELECTION),
                ],
                p_finish,
            )
        )

        p_cancel = PromptContext(
            prompt_type=PromptType.SELECT_CARD,
            acting_player=0,
            min_select=1,
            max_select=1,
            can_finish=False,
            can_cancel=True,
        )
        self.assertEqual(validate_legal_actions([act_select, act_cancel], p_cancel), [])
        # Missing CANCEL_SELECTION when can_cancel=True
        self.assertTrue(validate_legal_actions([act_select], p_cancel))
        # Unexpected FINISH_SELECTION when can_finish=False
        self.assertTrue(
            validate_legal_actions(
                [
                    act_select,
                    act_cancel,
                    LegalAction(action_index=2, kind=ActionKind.FINISH_SELECTION),
                ],
                p_cancel,
            )
        )


class TestDeckListGoatValidation(unittest.TestCase):
    """(f) GOAT Format deck rules: 40..60 main, Unlimited Fusion Deck, 0..15 side, banlist."""

    def test_f_main_unlimited_fusion_side_and_copy_limits(self) -> None:
        # 40-card main + 25-card Fusion Deck MUST pass
        deck_25 = make_legal_filler_deck(
            main_size=40,
            fusion_deck=make_unlimited_fusion_deck(25),
            side_deck=[CARD_EXILED_FORCE, CARD_RING_OF_DESTRUCTION],
        )
        self.assertEqual(validate_deck_goat(deck_25), [])
        self.assertEqual(validate_against_json_schema(to_dict(deck_25), "deck"), [])

        # 60-card main + 40-card Unlimited Fusion Deck + 15-card side MUST pass
        big_pool = tuple(range(100001, 100030))
        deck_40_fusion = make_legal_filler_deck(
            main_size=60,
            filler_pool=big_pool,
            fusion_deck=make_unlimited_fusion_deck(40),
            side_deck=list(range(200001, 200016)),
        )
        self.assertEqual(len(deck_40_fusion.fusion_deck), 40)
        self.assertEqual(len(deck_40_fusion.side_deck), 15)
        self.assertEqual(validate_deck_goat(deck_40_fusion), [])
        self.assertEqual(validate_against_json_schema(to_dict(deck_40_fusion), "deck"), [])

        # 39-card main fails
        deck_39 = make_legal_filler_deck(main_size=40)
        deck_39.main_deck.pop()
        self.assertTrue(validate_deck_goat(deck_39))

        # 61-card main fails
        deck_61 = make_legal_filler_deck(main_size=60, filler_pool=big_pool)
        deck_61.main_deck.append(300001)
        self.assertTrue(validate_deck_goat(deck_61))

        # 16-card side fails
        deck_side16 = make_legal_filler_deck(main_size=40, side_deck=list(range(200001, 200017)))
        self.assertTrue(validate_deck_goat(deck_side16))

        # 4 copies across main + side fails
        deck_4copies = make_legal_filler_deck(
            main_size=40,
            required_cards=[CARD_SCAPEGOAT, CARD_SCAPEGOAT],
            side_deck=[CARD_SCAPEGOAT, CARD_SCAPEGOAT],
        )
        self.assertTrue(validate_deck_goat(deck_4copies))

    def test_f_banlist_enforcement_forbidden_limited_semilimited_whitelist(self) -> None:
        base_deck = make_legal_filler_deck(main_size=40)
        banlist: dict[int, int] = {cid: 3 for cid in set(base_deck.main_deck)}
        banlist[CARD_CHAOS_EMPEROR_DRAGON] = 0  # Forbidden
        banlist[CARD_BLS_GOAT] = 1  # Limited
        banlist[CARD_NIGHT_ASSAILANT_GOAT] = 2  # Semi-Limited

        # Legal: 1 BLS + 2 Night Assailant
        legal = make_legal_filler_deck(
            main_size=40,
            required_cards=[CARD_BLS_GOAT, CARD_NIGHT_ASSAILANT_GOAT, CARD_NIGHT_ASSAILANT_GOAT],
        )
        self.assertEqual(validate_deck_goat(legal, banlist=banlist), [])

        # Forbidden card (1 copy) -> rejected
        forbidden = make_legal_filler_deck(
            main_size=40, required_cards=[CARD_CHAOS_EMPEROR_DRAGON]
        )
        self.assertTrue(validate_deck_goat(forbidden, banlist=banlist))

        # Limited card (2 copies: 1 main + 1 side) -> rejected
        over_limited = make_legal_filler_deck(
            main_size=40, required_cards=[CARD_BLS_GOAT], side_deck=[CARD_BLS_GOAT]
        )
        self.assertTrue(validate_deck_goat(over_limited, banlist=banlist))

        # Semi-Limited card (3 copies) -> rejected
        over_semi = make_legal_filler_deck(
            main_size=40,
            required_cards=[
                CARD_NIGHT_ASSAILANT_GOAT,
                CARD_NIGHT_ASSAILANT_GOAT,
                CARD_NIGHT_ASSAILANT_GOAT,
            ],
        )
        self.assertTrue(validate_deck_goat(over_semi, banlist=banlist))

        # Card absent from GOAT $whitelist -> rejected
        unlisted = make_legal_filler_deck(main_size=40, required_cards=[99999999])
        self.assertTrue(validate_deck_goat(unlisted, banlist=banlist))


class TestGoatConfigAndAssetsPipeline(unittest.TestCase):
    """(g) goat_2005_04.yaml 17-flag bitmask & (h) fetch_goat_assets.py synthetic unit test."""

    def test_g_goat_2005_04_yaml_flags_and_rules(self) -> None:
        cfg, stdlib_cfg = load_yaml_with_stdlib_fallback(GOAT_CONFIG_PATH)
        self.assertEqual(cfg, stdlib_cfg)

        self.assertEqual(cfg["format_id"], DEFAULT_FORMAT_ID)
        flags: dict[str, int] = cfg["duel_flags_symbolic"]
        self.assertEqual(len(flags), 17, f"Expected 17 DUEL_MODE_GOAT flags, got {len(flags)}")
        self.assertIn("DUEL_6_STEP_BATLLE_STEP", flags)

        composite = 0
        seen_bits: set[int] = set()
        for flag_name, bit_val in flags.items():
            self.assertIsInstance(bit_val, int, f"{flag_name} must parse to int")
            self.assertGreater(bit_val, 0)
            self.assertEqual(
                bit_val & (bit_val - 1),
                0,
                f"{flag_name} ({hex(bit_val)}) must be a single power-of-two bit",
            )
            self.assertNotIn(bit_val, seen_bits, f"Duplicate flag bit for {flag_name}")
            seen_bits.add(bit_val)
            composite |= bit_val

        expected_hex = int(cfg["expected_composite_hex"], 16)
        cpp = parse_cpp_schema_hpp(SCHEMA_HPP_PATH)
        self.assertEqual(composite, 0x7F80D072C)
        self.assertEqual(composite, expected_hex)
        self.assertEqual(composite, cpp["constants"]["DUEL_MODE_GOAT_EXPECTED_FLAGS"])

        # Disabled modern zone bits must remain 0
        for disabled_bit in (0x800, 0x1000, 0x2000):
            self.assertEqual(composite & disabled_bit, 0)

        # Core GOAT config invariants
        self.assertEqual(cfg["starting_lp"], 8000)
        self.assertEqual(cfg["starting_hand"], 5)
        self.assertEqual(cfg["draw_count"], 1)
        self.assertIs(cfg["enable_unsafe_lua_libraries"], False)
        self.assertEqual(cfg["deck_rules"]["main_min"], 40)
        self.assertEqual(cfg["deck_rules"]["main_max"], 60)
        self.assertIsNone(cfg["deck_rules"]["fusion_max"])
        self.assertEqual(cfg["deck_rules"]["side_max"], 15)
        self.assertEqual(cfg["cdb_load_order"], ["cards.cdb", "goat-entries.cdb"])
        self.assertEqual(cfg["script_search_order"], ["goat", "official", "unofficial", "."])

    def test_h_fetch_goat_assets_synthetic_mapping_and_script_priority(self) -> None:
        mod = _load_fetch_goat_assets_module()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cards_cdb = root / "cards.cdb"
            goat_cdb = root / "goat-entries.cdb"
            lflist = root / "GOAT.lflist.conf"
            scripts_root = root / "CardScripts"
            (scripts_root / "goat").mkdir(parents=True)
            (scripts_root / "official").mkdir(parents=True)
            (scripts_root / "unofficial").mkdir(parents=True)

            def _init_cdb(path: Path, rows: list[tuple[int, int, int, str]]) -> None:
                conn = sqlite3.connect(path)
                try:
                    conn.execute("CREATE TABLE datas (id INTEGER PRIMARY KEY, alias INTEGER, type INTEGER)")
                    conn.execute("CREATE TABLE texts (id INTEGER PRIMARY KEY, name TEXT)")
                    for cid, alias, ctype, cname in rows:
                        conn.execute("INSERT INTO datas VALUES (?, ?, ?)", (cid, alias, ctype))
                        conn.execute("INSERT INTO texts VALUES (?, ?)", (cid, cname))
                    conn.commit()
                finally:
                    conn.close()

            effect_monster = mod.TYPE_MONSTER | mod.TYPE_EFFECT
            normal_monster = mod.TYPE_MONSTER | mod.TYPE_NORMAL
            trap_type = 0x4
            official_night_assailant = 16226795

            _init_cdb(
                cards_cdb,
                [
                    (CARD_BLS_OFFICIAL, 0, effect_monster, "Black Luster Soldier - Envoy of the Beginning"),
                    (CARD_SANGAN_OFFICIAL, 0, effect_monster, "Sangan"),
                    (CARD_SINISTER_SERPENT, 0, effect_monster, "Sinister Serpent"),
                    (CARD_RING_OF_DESTRUCTION, 0, trap_type, "Ring of Destruction"),
                    (official_night_assailant, 0, effect_monster, "Night Assailant"),
                    (89631139, 0, normal_monster, "Blue-Eyes White Dragon"),
                    (CARD_CHAOS_EMPEROR_DRAGON, 0, effect_monster, "Chaos Emperor Dragon - Envoy of the End"),
                ],
            )
            _init_cdb(
                goat_cdb,
                [
                    (CARD_BLS_GOAT, CARD_BLS_OFFICIAL, effect_monster, "Black Luster Soldier - Envoy of the Beginning"),
                    (CARD_SANGAN_GOAT, CARD_SANGAN_OFFICIAL, effect_monster, "Sangan"),
                    (CARD_NIGHT_ASSAILANT_GOAT, 0, effect_monster, "Night Assailant (Pre-Errata)"),
                ],
            )

            lflist.write_text(
                "\n".join(
                    [
                        "#[2005.4 GOAT]",
                        "!2005.4 GOAT $whitelist",
                        f"{CARD_CHAOS_EMPEROR_DRAGON} 0 --Chaos Emperor Dragon - Envoy of the End",
                        f"{CARD_BLS_GOAT} 1 --Black Luster Soldier - Envoy of the Beginning",
                        f"{CARD_SANGAN_GOAT} 1 --Sangan",
                        f"{CARD_SINISTER_SERPENT} 1 --Sinister Serpent",
                        f"{CARD_RING_OF_DESTRUCTION} 1 --Ring of Destruction",
                        f"{CARD_NIGHT_ASSAILANT_GOAT} 2 --Night Assailant (Pre-Errata)",
                        "89631139 3 --Blue-Eyes White Dragon",
                        "!2024.01 TCG",
                        "99999999 3 --ShouldNotBeParsed",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            # Populate scripts to test priority order:
            # 1) goat/ beats official/ for same filename
            (scripts_root / "goat" / f"c{CARD_BLS_GOAT}.lua").write_text("-- goat bls\n", encoding="utf-8")
            (scripts_root / "official" / f"c{CARD_BLS_GOAT}.lua").write_text("-- official bls\n", encoding="utf-8")
            (scripts_root / "official" / f"c{CARD_BLS_OFFICIAL}.lua").write_text("-- alias bls\n", encoding="utf-8")

            # 2) c<id>.lua beats c<alias>.lua even if c<alias>.lua is in goat/
            (scripts_root / "official" / f"c{CARD_SANGAN_GOAT}.lua").write_text("-- sangan id\n", encoding="utf-8")
            (scripts_root / "goat" / f"c{CARD_SANGAN_OFFICIAL}.lua").write_text("-- sangan alias\n", encoding="utf-8")

            # Remaining legal non-normal scripts
            (scripts_root / "goat" / f"c{CARD_SINISTER_SERPENT}.lua").write_text("-- serpent\n", encoding="utf-8")
            (scripts_root / "goat" / f"c{CARD_RING_OF_DESTRUCTION}.lua").write_text("-- ring\n", encoding="utf-8")
            (scripts_root / "goat" / f"c{CARD_NIGHT_ASSAILANT_GOAT}.lua").write_text("-- night\n", encoding="utf-8")

            # Verify resolve_script_path priority rules directly
            bls_script = mod.resolve_script_path(CARD_BLS_GOAT, CARD_BLS_OFFICIAL, scripts_root)
            self.assertEqual(bls_script, scripts_root / "goat" / f"c{CARD_BLS_GOAT}.lua")

            sangan_script = mod.resolve_script_path(CARD_SANGAN_GOAT, CARD_SANGAN_OFFICIAL, scripts_root)
            self.assertEqual(sangan_script, scripts_root / "official" / f"c{CARD_SANGAN_GOAT}.lua")

            # Alias fallback works when c<id>.lua does not exist
            alt_art_script = mod.resolve_script_path(99990001, CARD_BLS_OFFICIAL, scripts_root)
            self.assertEqual(alt_art_script, scripts_root / "official" / f"c{CARD_BLS_OFFICIAL}.lua")

            # Run full deterministic mapping pipeline
            result = mod.build_goat_id_mapping(
                lflist_path=lflist,
                goat_cdb_path=goat_cdb,
                cards_cdb_path=cards_cdb,
                scripts_root=scripts_root,
            )

            self.assertEqual(result["official_to_goat"][str(CARD_BLS_OFFICIAL)], CARD_BLS_GOAT)
            self.assertEqual(result["official_to_goat"][str(CARD_SANGAN_OFFICIAL)], CARD_SANGAN_GOAT)
            self.assertEqual(result["goat_to_official"][str(CARD_BLS_GOAT)], CARD_BLS_OFFICIAL)
            self.assertEqual(result["goat_to_official"][str(CARD_SANGAN_GOAT)], CARD_SANGAN_OFFICIAL)
            self.assertEqual(result["official_to_goat"][str(CARD_SINISTER_SERPENT)], CARD_SINISTER_SERPENT)
            self.assertEqual(result["official_to_goat"][str(official_night_assailant)], CARD_NIGHT_ASSAILANT_GOAT)

            self.assertEqual(result["mapping_sources"][str(CARD_BLS_GOAT)], "goat_cdb_alias")
            self.assertEqual(result["mapping_sources"][str(CARD_SANGAN_GOAT)], "goat_cdb_alias")
            self.assertEqual(result["mapping_sources"][str(CARD_SINISTER_SERPENT)], "direct_official")
            self.assertEqual(result["mapping_sources"][str(CARD_NIGHT_ASSAILANT_GOAT)], "texts_name_join")

            # Section after !2024.01 TCG was ignored
            self.assertNotIn("99999999", result["banlist"])
            # Blue-Eyes Normal Monster needs no Lua script; forbidden CED skipped
            self.assertEqual(result["unresolved_ids"], [])
            self.assertEqual(result["missing_scripts"], [])
            self.assertEqual(result["stats"]["legal_cards"], 6)
            self.assertEqual(result["stats"]["forbidden_cards"], 1)


class TestStubDuelHarness(unittest.TestCase):
    """(i) StubDuelHarness always raises CoreNotBuiltError; default harness tracks build state."""

    def test_i_stub_and_default_harness_raise_core_not_built(self) -> None:
        has_native_core = importlib.util.find_spec("ygo_goat_core._ygo_goat_core") is not None
        if has_native_core:
            harness = create_default_harness()
            self.assertIsNotNone(harness)
        else:
            with self.assertRaises(CoreNotBuiltError):
                create_default_harness()

        stub = StubDuelHarness()
        decks = [make_legal_filler_deck(name="p0"), make_legal_filler_deck(name="p1")]
        replay = _make_sample_replay()

        with self.assertRaises(CoreNotBuiltError):
            stub.reset(decks, DEFAULT_RNG_SEED, starting_player=0)
        with self.assertRaises(CoreNotBuiltError):
            stub.step(0)
        with self.assertRaises(CoreNotBuiltError):
            stub.get_player_state(0)
        with self.assertRaises(CoreNotBuiltError):
            stub.get_god_state()
        with self.assertRaises(CoreNotBuiltError):
            stub.get_legal_actions()
        with self.assertRaises(CoreNotBuiltError):
            stub.export_replay()
        with self.assertRaises(CoreNotBuiltError):
            stub.restore_snapshot(replay)


if __name__ == "__main__":
    unittest.main(verbosity=2)
