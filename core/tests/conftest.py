"""Shared pytest fixtures, path bootstrapping, and deterministic GOAT Format test helpers.

Works both under `pytest` (standard test runner) and when imported directly from
bare Python stdlib `unittest` during offline Phase 0-A validation.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

# Ensure `core/src` and `core/tests` are importable even without an editable install.
TESTS_DIR: Path = Path(__file__).resolve().parent
CORE_DIR: Path = TESTS_DIR.parent
REPO_ROOT: Path = CORE_DIR.parent
CORE_SRC_DIR: Path = CORE_DIR / "src"

for _path in (str(CORE_SRC_DIR), str(TESTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from ygo_goat_core import (  # noqa: E402
    DEFAULT_FORMAT_ID,
    ActionKind,
    CoreNotBuiltError,
    DeckList,
    DuelHarness,
    LegalAction,
    PlayerState,
    PromptType,
    StepResult,
    create_default_harness,
    validate_legal_actions,
    validate_player_view_privacy,
)

try:
    import pytest
except ImportError:  # pragma: no cover - bare stdlib execution without pytest
    pytest = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Deterministic Xoshiro256 PRNG seed (4 x uint64) for reproducible GOAT duels
# ---------------------------------------------------------------------------
DEFAULT_RNG_SEED: tuple[int, int, int, int] = (1, 2, 3, 4)


# ---------------------------------------------------------------------------
# Verified 2005.04 GOAT Format canonical card IDs & official Konami passcodes
# (Cross-checked against ProjectIgnis GOAT.lflist.conf & goat-entries.cdb)
# ---------------------------------------------------------------------------
CARD_EXILED_FORCE: int = 74131780
CARD_BLS_OFFICIAL: int = 72989439
CARD_BLS_GOAT: int = 504700118
CARD_SANGAN_OFFICIAL: int = 26202165
CARD_SANGAN_GOAT: int = 504700178
CARD_RING_OF_DESTRUCTION: int = 83555666
CARD_RING_OF_DESTRUCTION_ALT: int = 511000824
CARD_SINISTER_SERPENT: int = 8131171
CARD_SINISTER_SERPENT_GOAT: int = 511000818
CARD_SCAPEGOAT: int = 73915051
CARD_SCAPEGOAT_GOAT: int = 504700123
CARD_METAMORPHOSIS: int = 46411259
CARD_THOUSAND_EYES_RESTRICT: int = 63519819
CARD_THOUSAND_EYES_RESTRICT_GOAT: int = 504700102

# Supporting verified GOAT staples / smoke-test interaction cards
CARD_BOTTOMLESS_TRAP_HOLE: int = 29401950
CARD_BOTTOMLESS_TRAP_HOLE_GOAT: int = 504700052
CARD_TORRENTIAL_TRIBUTE: int = 53582587
CARD_NIGHT_ASSAILANT_GOAT: int = 16226796
CARD_CYBER_JAR_GOAT: int = 504700188
CARD_CHAOS_EMPEROR_DRAGON: int = 82301904  # Forbidden (0) in 2005.04 GOAT
CARD_BRAIN_CONTROL: int = 87910978  # Unlimited (3) in 2005.04 GOAT
CARD_RESCUE_CAT: int = 14878871  # Unlimited (3) in 2005.04 GOAT
CARD_GRACEFUL_CHARITY: int = 79571449  # Limited (1) in 2005.04 GOAT
CARD_POT_OF_GREED: int = 55144522  # Limited (1) in 2005.04 GOAT

# Classic LOB Field Spells (Unlimited 3 in 2005.04 GOAT) for DUEL_1_FIELD test
CARD_FIELD_SPELL_A: int = 59197169  # Yami
CARD_FIELD_SPELL_B: int = 22702055  # Umi

# Classic GOAT-legal Unlimited (3-of) Main Deck filler cards (LOB..IOC, passive)
GOAT_LEGAL_FILLER_CARDS: tuple[int, ...] = (
    89631139,  # Blue-Eyes White Dragon (LIGHT, Lv8 Normal, 3000/2500)
    46986414,  # Dark Magician (DARK, Lv7 Normal, 2500/2100)
    70781052,  # Summoned Skull (DARK, Lv6 Normal, 2500/1200)
    74677422,  # Red-Eyes B. Dragon (DARK, Lv7 Normal, 2400/2000)
    13039848,  # Giant Soldier of Stone (EARTH, Lv3 Normal, 1300/2000)
    15025844,  # Mystical Elf (LIGHT, Lv4 Normal, 800/2000)
    41392891,  # Feral Imp (DARK, Lv4 Normal, 1300/1400)
    40240595,  # Cocoon of Evolution (EARTH, Lv3 Effect)
    84257639,  # Dian Keto the Cure Master (Normal Spell)
    19523799,  # Ookazi (Normal Spell)
    46130346,  # Hinotama (Normal Spell)
    76103675,  # Sparks (Normal Spell)
    24094653,  # Polymerization (Normal Spell)
    87430998,  # Forest (Field Spell)
    50913601,  # Mountain (Field Spell)
    23424603,  # Wasteland (Field Spell)
)

# Strictly LOB..TLM verified GOAT-legal Fusion IDs for >15-card Unlimited Fusion Deck tests
GOAT_UNLIMITED_FUSION_SAMPLE_IDS: tuple[int, ...] = (
    504700102,  # Thousand-Eyes Restrict (GOAT)
    11901678,   # Black Skull Dragon
    13756293,   # King Dragun
    21175632,   # St. Joan
    27134689,   # Master of Oz
    35809262,   # Elemental HERO Flame Wingman
    41462083,   # Thousand Dragon
    1412158,    # Super Roboyarou
    1641882,    # Fusionist
    2504891,    # Skull Knight
    5600127,    # Humanoid Worm Drake
    9293977,    # Metal Dragon
    9653271,    # Kaminari Attack
    13722870,   # Dark Flare Knight
    15237615,   # Empress Judge
)


def make_legal_filler_deck(
    *,
    name: str = "goat_filler_40",
    required_cards: Sequence[int] = (),
    fusion_deck: Sequence[int] = (),
    side_deck: Sequence[int] = (),
    main_size: int = 40,
    filler_pool: Sequence[int] = GOAT_LEGAL_FILLER_CARDS,
) -> DeckList:
    """Build a deterministic legal GOAT DeckList (40..60 Main, <=3 copies/card).

    Places ``required_cards`` first and pads the remainder to ``main_size`` using
    ``filler_pool`` without exceeding 3 copies of any card ID across Main + Side.
    """
    if main_size < 40 or main_size > 60:
        raise ValueError(f"GOAT main_size must be 40..60, got {main_size}")

    main: list[int] = list(required_cards)
    if len(main) > main_size:
        raise ValueError(
            f"required_cards ({len(main)}) exceeds requested main_size ({main_size})"
        )

    counts: dict[int, int] = {}
    for cid in (*main, *fusion_deck, *side_deck):
        counts[cid] = counts.get(cid, 0) + 1

    for filler_id in filler_pool:
        while len(main) < main_size and counts.get(filler_id, 0) < 3:
            main.append(filler_id)
            counts[filler_id] = counts.get(filler_id, 0) + 1
        if len(main) == main_size:
            break

    if len(main) < main_size:
        raise ValueError(
            f"Insufficient filler_pool capacity to reach {main_size} cards (built {len(main)})"
        )

    return DeckList(
        name=name,
        format_id=DEFAULT_FORMAT_ID,
        main_deck=main,
        fusion_deck=list(fusion_deck),
        side_deck=list(side_deck),
    )


def make_unlimited_fusion_deck(count: int = 25, include_cards: Sequence[int] = ()) -> list[int]:
    """Build a legal GOAT Fusion Deck of arbitrary size (e.g. 25 or 40, <=3 copies each)."""
    fusion: list[int] = list(include_cards)
    counts: dict[int, int] = {}
    for cid in fusion:
        counts[cid] = counts.get(cid, 0) + 1

    for fid in GOAT_UNLIMITED_FUSION_SAMPLE_IDS:
        while len(fusion) < count and counts.get(fid, 0) < 3:
            fusion.append(fid)
            counts[fid] = counts.get(fid, 0) + 1
        if len(fusion) >= count:
            break

    # If a test asks for > 45 cards, synthesize distinct positive IDs (<=3 copies each)
    synthetic_id = 90000001
    while len(fusion) < count:
        for _ in range(3):
            if len(fusion) >= count:
                break
            fusion.append(synthetic_id)
        synthetic_id += 1

    return fusion


def assert_step_invariants(harness: DuelHarness, acting_player: int | None) -> tuple[PlayerState, list[LegalAction]]:
    """Query active player's PlayerView and assert privacy + legal-action invariants."""
    player = 0 if acting_player is None else acting_player
    state = harness.get_player_state(player)
    actions = harness.get_legal_actions()

    privacy_errors = validate_player_view_privacy(state)
    assert not privacy_errors, f"PlayerView privacy violations: {privacy_errors}"

    action_errors = validate_legal_actions(actions, state.prompt)
    assert not action_errors, f"LegalAction contract violations: {action_errors}"

    return state, actions


def find_action(
    actions: Iterable[LegalAction],
    *,
    kind: ActionKind | None = None,
    kinds: Sequence[ActionKind] | None = None,
    source_card_id: int | None = None,
    source_card_ids: Sequence[int] | None = None,
    phase_target: str | None = None,
) -> LegalAction | None:
    """Return the first LegalAction matching all supplied criteria, or None."""
    allowed_kinds = set(kinds) if kinds is not None else ({kind} if kind is not None else None)
    allowed_cards = (
        set(source_card_ids)
        if source_card_ids is not None
        else ({source_card_id} if source_card_id is not None else None)
    )
    for act in actions:
        if allowed_kinds is not None and act.kind not in allowed_kinds:
            continue
        if allowed_cards is not None and act.source_card_id not in allowed_cards:
            continue
        if phase_target is not None and (
            act.phase_target is None or act.phase_target.value != phase_target
        ):
            continue
        return act
    return None


def pick_passive_action(state: PlayerState, actions: Sequence[LegalAction]) -> LegalAction:
    """Choose a deterministic non-disruptive action (pass chain, end phase, or index 0)."""
    for preferred_kind in (
        ActionKind.PASS_CHAIN,
        ActionKind.CANCEL_SELECTION,
        ActionKind.SELECT_NO,
    ):
        match = find_action(actions, kind=preferred_kind)
        if match is not None:
            return match

    if state.prompt is not None and state.prompt.prompt_type in (
        PromptType.IDLE_CMD,
        PromptType.BATTLE_CMD,
    ):
        ep_action = find_action(actions, kind=ActionKind.CHANGE_PHASE, phase_target="EP")
        if ep_action is not None:
            return ep_action
        phase_action = find_action(actions, kind=ActionKind.CHANGE_PHASE)
        if phase_action is not None:
            return phase_action

    finish_action = find_action(actions, kind=ActionKind.FINISH_SELECTION)
    if finish_action is not None:
        return finish_action

    return actions[0]


def advance_until(
    harness: DuelHarness,
    step_result: StepResult,
    predicate: Callable[[PlayerState, list[LegalAction]], bool],
    *,
    chooser: Callable[[PlayerState, list[LegalAction]], LegalAction] = pick_passive_action,
    max_steps: int = 300,
) -> tuple[StepResult, PlayerState, list[LegalAction]]:
    """Step a live duel deterministically until ``predicate(state, actions)`` holds."""
    current = step_result
    for _ in range(max_steps):
        if current.done:
            state = harness.get_player_state(0)
            return current, state, []
        state, actions = assert_step_invariants(harness, current.acting_player)
        if predicate(state, actions):
            return current, state, actions
        chosen = chooser(state, actions)
        current = harness.step(chosen.action_index)

    raise AssertionError(f"Condition was not reached within {max_steps} duel steps")


if pytest is not None:

    def pytest_configure(config: object) -> None:
        """Ensure the `requires_core` marker is registered even outside root pytest config."""
        config.addinivalue_line(  # type: ignore[attr-defined]
            "markers",
            "requires_core: tests requiring Phase 0-B compiled ygopro-core binary",
        )

    @pytest.fixture
    def goat_harness() -> DuelHarness:
        """Return a live compiled DuelHarness, or skip cleanly during Phase 0-A."""
        try:
            return create_default_harness()
        except CoreNotBuiltError:
            pytest.skip("Requires Phase 0-B compiled ygopro-core binary")
