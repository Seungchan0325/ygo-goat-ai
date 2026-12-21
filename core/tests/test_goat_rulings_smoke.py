"""Phase 0-B GOAT Format (2005.04) ruling smoke tests (6 scenarios / 7 cases).

All tests are tagged `@pytest.mark.requires_core` and consume the `goat_harness`
fixture from `conftest.py`. During Phase 0-A (before `edo9300/ygopro-core` is
compiled on WSL2 ext4), these tests skip cleanly under `pytest` and import
cleanly even in bare Python environments without `pytest` installed.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, TypeVar

# Ensure `core/src` and `core/tests` are importable even without editable install
_TESTS_DIR = Path(__file__).resolve().parent
_CORE_SRC_DIR = _TESTS_DIR.parent / "src"
for _p in (str(_CORE_SRC_DIR), str(_TESTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from conftest import (  # noqa: E402
    CARD_BLS_GOAT,
    CARD_BLS_OFFICIAL,
    CARD_BOTTOMLESS_TRAP_HOLE,
    CARD_BOTTOMLESS_TRAP_HOLE_GOAT,
    CARD_EXILED_FORCE,
    CARD_FIELD_SPELL_A,
    CARD_FIELD_SPELL_B,
    CARD_GRACEFUL_CHARITY,
    CARD_METAMORPHOSIS,
    CARD_RING_OF_DESTRUCTION,
    CARD_RING_OF_DESTRUCTION_ALT,
    CARD_SCAPEGOAT,
    CARD_SCAPEGOAT_GOAT,
    CARD_SINISTER_SERPENT,
    CARD_SINISTER_SERPENT_GOAT,
    CARD_THOUSAND_EYES_RESTRICT,
    CARD_THOUSAND_EYES_RESTRICT_GOAT,
    CARD_TORRENTIAL_TRIBUTE,
    DEFAULT_RNG_SEED,
    advance_until,
    assert_step_invariants,
    find_action,
    make_legal_filler_deck,
    make_unlimited_fusion_deck,
    pick_passive_action,
)
from ygo_goat_core import (  # noqa: E402
    ActionKind,
    DuelHarness,
    DuelResultReason,
    LegalAction,
    Phase,
    PlayerState,
    PromptType,
)

try:
    import pytest
except ImportError:  # pragma: no cover - bare stdlib import check in Phase 0-A
    pytest = None  # type: ignore[assignment]

_F = TypeVar("_F", bound=Callable[..., Any])

if pytest is not None:
    requires_core = pytest.mark.requires_core
    parametrize = pytest.mark.parametrize
else:

    def requires_core(func: _F) -> _F:
        """Fallback no-op marker when imported without pytest in Phase 0-A."""
        setattr(func, "_requires_core", True)
        return func

    def parametrize(
        argnames: str,
        argvalues: list[Any],
        ids: list[str] | None = None,
    ) -> Callable[[_F], _F]:
        """Fallback no-op parametrize decorator when imported without pytest."""

        def _decorator(func: _F) -> _F:
            setattr(func, "_parametrize", (argnames, argvalues, ids))
            return func

        return _decorator


# ---------------------------------------------------------------------------
# 1. Turn-1 Draw (DUEL_1ST_TURN_DRAW)
# ---------------------------------------------------------------------------


@requires_core
def test_01_turn1_draw_six_cards(goat_harness: DuelHarness) -> None:
    """Turn-1 player draws on Draw Phase and enters Main Phase 1 with 6 cards."""
    decks = [
        make_legal_filler_deck(name="turn1_draw_p0"),
        make_legal_filler_deck(name="turn1_draw_p1"),
    ]
    step_res = goat_harness.reset(decks, DEFAULT_RNG_SEED, starting_player=0)
    assert not step_res.done

    step_res, state, _actions = advance_until(
        goat_harness,
        step_res,
        lambda s, _a: s.turn_count == 1 and s.turn_player == 0 and s.phase == Phase.M1,
        max_steps=32,
    )

    assert not step_res.done
    assert state.is_first_turn is True
    assert state.turn_count == 1
    assert state.turn_player == 0
    assert state.phase == Phase.M1
    assert state.self_state.hand_count == 6
    assert len(state.self_state.hand) == 6
    assert state.opponent_state.hand_count == 5


# ---------------------------------------------------------------------------
# 2. Single Shared Field Spell Zone Destruction (DUEL_1_FIELD)
# ---------------------------------------------------------------------------


@requires_core
def test_02_shared_field_spell_zone_destruction(goat_harness: DuelHarness) -> None:
    """Activating Field Spell B destroys Field Spell A under DUEL_1_FIELD."""
    p0_deck = make_legal_filler_deck(
        name="field_spell_p0",
        required_cards=[CARD_FIELD_SPELL_A, CARD_FIELD_SPELL_A, CARD_FIELD_SPELL_A],
    )
    p1_deck = make_legal_filler_deck(
        name="field_spell_p1",
        required_cards=[CARD_FIELD_SPELL_B, CARD_FIELD_SPELL_B, CARD_FIELD_SPELL_B],
    )
    step_res = goat_harness.reset([p0_deck, p1_deck], DEFAULT_RNG_SEED, starting_player=0)

    # Step 1: Advance until P0 can activate Field Spell A during P0's M1
    step_res, _state, actions = advance_until(
        goat_harness,
        step_res,
        lambda s, a: (
            s.turn_player == 0
            and s.phase == Phase.M1
            and find_action(a, kind=ActionKind.ACTIVATE_EFFECT, source_card_id=CARD_FIELD_SPELL_A)
            is not None
        ),
        max_steps=250,
    )
    act_a = find_action(actions, kind=ActionKind.ACTIVATE_EFFECT, source_card_id=CARD_FIELD_SPELL_A)
    assert act_a is not None
    step_res = goat_harness.step(act_a.action_index)

    # Resolve any chain/target prompts cleanly until P0's field_zone holds Field Spell A
    step_res, p0_state, _ = advance_until(
        goat_harness,
        step_res,
        lambda s, _a: (
            s.perspective_player == 0
            and s.self_state.field_zone is not None
            and s.self_state.field_zone.card_id == CARD_FIELD_SPELL_A
            and not s.chain_stack
        ),
        max_steps=40,
    )
    assert p0_state.self_state.field_zone is not None
    assert p0_state.self_state.field_zone.card_id == CARD_FIELD_SPELL_A

    # Step 2: Advance until P1 can activate Field Spell B during P1's M1
    step_res, _state, actions = advance_until(
        goat_harness,
        step_res,
        lambda s, a: (
            s.turn_player == 1
            and s.phase == Phase.M1
            and find_action(a, kind=ActionKind.ACTIVATE_EFFECT, source_card_id=CARD_FIELD_SPELL_B)
            is not None
        ),
        max_steps=250,
    )
    act_b = find_action(actions, kind=ActionKind.ACTIVATE_EFFECT, source_card_id=CARD_FIELD_SPELL_B)
    assert act_b is not None
    step_res = goat_harness.step(act_b.action_index)

    # Step 3: Resolve chain and verify P0's Field Spell A was destroyed -> P0 GY
    step_res, _, _ = advance_until(
        goat_harness,
        step_res,
        lambda s, _a: not s.chain_stack and s.prompt is not None and s.prompt.prompt_type == PromptType.IDLE_CMD,
        max_steps=40,
    )
    p0_after = goat_harness.get_player_state(0)
    p1_after = goat_harness.get_player_state(1)

    assert p0_after.self_state.field_zone is None
    assert any(c.card_id == CARD_FIELD_SPELL_A for c in p0_after.self_state.graveyard)
    assert p1_after.self_state.field_zone is not None
    assert p1_after.self_state.field_zone.card_id == CARD_FIELD_SPELL_B


# ---------------------------------------------------------------------------
# 3. Ignition Effect Priority on Summon (Exiled Force & BLS Pre-Errata)
# ---------------------------------------------------------------------------


@requires_core
@parametrize(
    "monster_card_id,monster_official_passcode,is_special_summon",
    [
        (CARD_EXILED_FORCE, CARD_EXILED_FORCE, False),
        (CARD_BLS_GOAT, CARD_BLS_OFFICIAL, True),
    ],
    ids=["exiled_force", "bls_envoy"],
)
def test_03_ignition_effect_priority_on_summon(
    goat_harness: DuelHarness,
    monster_card_id: int,
    monster_official_passcode: int,
    is_special_summon: bool,
) -> None:
    """Turn player retains GOAT ignition priority on summon before opponent's set BTH/TT."""
    p0_required = [monster_card_id, CARD_GRACEFUL_CHARITY]
    if is_special_summon:
        # Include LIGHT + DARK monsters to seed P0's GY for BLS inherent Special Summon
        p0_required.extend([15025844, 15025844, 41392891, 41392891])

    p0_deck = make_legal_filler_deck(name="priority_p0", required_cards=p0_required)
    p1_deck = make_legal_filler_deck(
        name="priority_p1",
        required_cards=[
            CARD_BOTTOMLESS_TRAP_HOLE,
            CARD_BOTTOMLESS_TRAP_HOLE,
            CARD_TORRENTIAL_TRIBUTE,
            13039848,  # Giant Soldier of Stone (opponent monster target)
            13039848,
            13039848,
        ],
    )
    step_res = goat_harness.reset([p0_deck, p1_deck], DEFAULT_RNG_SEED, starting_player=0)

    summon_kind = ActionKind.SPECIAL_SUMMON if is_special_summon else ActionKind.SUMMON
    expected_ids = (monster_card_id, monster_official_passcode)
    trap_ids = (
        (CARD_TORRENTIAL_TRIBUTE,)
        if not is_special_summon
        else (CARD_BOTTOMLESS_TRAP_HOLE, CARD_BOTTOMLESS_TRAP_HOLE_GOAT, CARD_TORRENTIAL_TRIBUTE)
    )
    light_dark_fodder = (15025844, 41392891)

    def _setup_chooser(state: PlayerState, actions: list[LegalAction]) -> LegalAction:
        # Protect key combo pieces during discard prompts (End Phase hand limit / Graceful Charity)
        if state.prompt is not None and state.prompt.prompt_type == PromptType.SELECT_CARD:
            if state.perspective_player == 0:
                if is_special_summon:
                    # Prefer discarding LIGHT/DARK monsters needed in GY for BLS
                    gy_ids = {c.card_id for c in state.self_state.graveyard}
                    for fodder_id in light_dark_fodder:
                        if fodder_id not in gy_ids:
                            pick_fodder = find_action(
                                actions, kind=ActionKind.SELECT_CARD, source_card_id=fodder_id
                            )
                            if pick_fodder is not None:
                                return pick_fodder
                for act in actions:
                    if act.kind == ActionKind.SELECT_CARD and act.source_card_id not in expected_ids:
                        return act
            elif state.perspective_player == 1:
                for act in actions:
                    if act.kind == ActionKind.SELECT_CARD and act.source_card_id not in trap_ids:
                        return act

        # P1 sets Torrential Tribute (and BTH for BLS) and summons a face-up monster target
        if state.perspective_player == 1 and state.turn_player == 1 and state.phase == Phase.M1:
            set_trap = find_action(
                actions,
                kind=ActionKind.SET_SPELL_TRAP,
                source_card_ids=trap_ids,
            )
            if set_trap is not None:
                return set_trap
            has_monster = any(m is not None for m in state.self_state.monster_zones)
            if not has_monster:
                summon_target = find_action(actions, kind=ActionKind.SUMMON, source_card_id=13039848)
                if summon_target is not None:
                    return summon_target
        # P0 uses Graceful Charity to put LIGHT + DARK monsters into GY for BLS
        if is_special_summon and state.perspective_player == 0 and state.turn_player == 0 and state.phase == Phase.M1:
            graceful = find_action(
                actions, kind=ActionKind.ACTIVATE_EFFECT, source_card_id=CARD_GRACEFUL_CHARITY
            )
            if graceful is not None:
                return graceful
        return pick_passive_action(state, actions)

    def _ready_to_summon(state: PlayerState, actions: list[LegalAction]) -> bool:
        if state.perspective_player != 0 or state.turn_player != 0 or state.phase != Phase.M1:
            return False
        opp_has_set_trap = any(st is not None for st in state.opponent_state.spell_trap_zones)
        opp_has_monster = any(m is not None for m in state.opponent_state.monster_zones)
        can_summon = find_action(actions, kind=summon_kind, source_card_ids=expected_ids) is not None
        return opp_has_set_trap and opp_has_monster and can_summon

    step_res, _state, actions = advance_until(
        goat_harness,
        step_res,
        _ready_to_summon,
        chooser=_setup_chooser,
        max_steps=400,
    )

    summon_action = find_action(actions, kind=summon_kind, source_card_ids=expected_ids)
    assert summon_action is not None
    step_res = goat_harness.step(summon_action.action_index)

    # Complete any multi-step summon cost/placement selection (e.g. BLS banishing LIGHT + DARK,
    # selecting monster zone) until the summon lands and the first post-summon response window opens.
    def _post_summon_window(state: PlayerState, actions_now: list[LegalAction]) -> bool:
        if state.prompt is None:
            return False
        if state.prompt.prompt_type in (
            PromptType.SELECT_CARD,
            PromptType.SELECT_UNSELECT_CARD,
            PromptType.SELECT_POSITION,
            PromptType.SELECT_PLACE,
        ):
            return False
        return True

    step_res, priority_state, priority_actions = advance_until(
        goat_harness,
        step_res,
        _post_summon_window,
        chooser=lambda _s, a: find_action(a, kind=ActionKind.SELECT_CARD) or a[0],
        max_steps=20,
    )

    # CRITICAL GOAT INVARIANT: Turn player (P0) receives priority FIRST before P1's BTH/TT
    assert priority_state.prompt is not None
    assert priority_state.prompt.acting_player == priority_state.turn_player == 0
    assert priority_state.self_state.has_priority is True

    ignition_act = find_action(
        priority_actions,
        kinds=(ActionKind.ACTIVATE_EFFECT, ActionKind.CHAIN_ACTIVATE),
        source_card_ids=expected_ids,
    )
    assert ignition_act is not None, (
        "Turn player must be offered ignition effect activation on summon before opponent's SELECT_CHAIN"
    )

    # Activate ignition effect as CL1
    step_res = goat_harness.step(ignition_act.action_index)

    # Complete any cost/target/option selection (Exiled Force tributes itself as cost; BLS selects target)
    step_res, cl1_state, _cl1_actions = advance_until(
        goat_harness,
        step_res,
        lambda s, _a: (
            bool(s.chain_stack)
            and (
                s.prompt is None
                or s.prompt.prompt_type
                not in (PromptType.SELECT_CARD, PromptType.SELECT_OPTION)
            )
        ),
        chooser=lambda _s, a: (
            find_action(a, kind=ActionKind.SELECT_CARD, source_card_id=13039848)
            or find_action(a, kind=ActionKind.SELECT_CARD)
            or find_action(a, kind=ActionKind.SELECT_OPTION)
            or a[0]
        ),
        max_steps=20,
    )

    assert len(cl1_state.chain_stack) >= 1
    assert cl1_state.chain_stack[0].chain_index == 1
    assert cl1_state.chain_stack[0].triggering_player == 0
    assert cl1_state.chain_stack[0].card_id in expected_ids

    p0_after_cl1 = goat_harness.get_player_state(0)
    if not is_special_summon:
        # Exiled Force tributes itself as cost immediately upon CL1 declaration
        assert any(c.card_id == CARD_EXILED_FORCE for c in p0_after_cl1.self_state.graveyard)
        assert not any(
            m is not None and m.card_id == CARD_EXILED_FORCE
            for m in p0_after_cl1.self_state.monster_zones
        )
    else:
        # BLS targets opponent's monster as CL1
        assert len(cl1_state.chain_stack[0].target_instance_ids) >= 1


# ---------------------------------------------------------------------------
# 4. Ring of Destruction (Pre-Errata) Simultaneous Damage Draw
# ---------------------------------------------------------------------------


@requires_core
def test_04_ring_of_destruction_pre_errata_simultaneous_draw(goat_harness: DuelHarness) -> None:
    """Pre-Errata Ring of Destruction on own turn can kill both players simultaneously (DRAW)."""
    # Use monster + Ring of Destruction + legal GOAT burn (Tremendous Fire, Ookazi, Hinotama)
    # so both players drop <= 1300 LP cleanly before P0 activates Ring on P0's own turn
    burn_cards = [
        46918794, 46918794, 46918794,  # Tremendous Fire (1000 to opp, 500 to self)
        19523799, 19523799, 19523799,  # Ookazi (800 to opp)
        46130346, 46130346, 46130346,  # Hinotama (500 to opp)
    ]
    p0_deck = make_legal_filler_deck(
        name="ring_draw_p0",
        required_cards=[
            CARD_RING_OF_DESTRUCTION,
            13039848,  # Giant Soldier of Stone (1300 ATK)
            13039848,
            13039848,
            *burn_cards,
        ],
    )
    p1_deck = make_legal_filler_deck(
        name="ring_draw_p1",
        required_cards=[
            13039848,
            13039848,
            13039848,
            *burn_cards,
        ],
    )
    step_res = goat_harness.reset([p0_deck, p1_deck], DEFAULT_RNG_SEED, starting_player=0)
    ring_ids = (CARD_RING_OF_DESTRUCTION, CARD_RING_OF_DESTRUCTION_ALT)
    burn_ids = (46918794, 19523799, 46130346, 76103675)

    def _bring_to_lethal_ring(state: PlayerState, actions: list[LegalAction]) -> LegalAction:
        # Protect Ring of Destruction during End Phase hand-limit discard
        if (
            state.perspective_player == 0
            and state.prompt is not None
            and state.prompt.prompt_type == PromptType.SELECT_CARD
        ):
            for act in actions:
                if act.kind == ActionKind.SELECT_CARD and act.source_card_id not in ring_ids:
                    return act

        # Set Ring of Destruction once both players are close to lethal range (avoids extra chain passes)
        if state.perspective_player == 0 and state.turn_player == 0 and state.phase == Phase.M1:
            if state.self_state.lp <= 2600 and state.opponent_state.lp <= 2600:
                set_ring = find_action(
                    actions, kind=ActionKind.SET_SPELL_TRAP, source_card_ids=ring_ids
                )
                if set_ring is not None:
                    return set_ring

        # Use burn spells & P1 direct attacks to bring both players' LP into (0, 1300]
        if state.phase == Phase.M1 and state.perspective_player == state.turn_player:
            for bid, opp_dmg, self_dmg in (
                (46918794, 1000, 500),
                (19523799, 800, 0),
                (46130346, 500, 0),
                (76103675, 200, 0),
            ):
                if (
                    state.opponent_state.lp > 1300
                    and state.opponent_state.lp > opp_dmg
                    and state.self_state.lp > self_dmg
                ):
                    burn = find_action(actions, kind=ActionKind.ACTIVATE_EFFECT, source_card_id=bid)
                    if burn is not None:
                        return burn
            has_mon = any(m is not None for m in state.self_state.monster_zones)
            if state.perspective_player == 1 and not has_mon:
                summon = find_action(actions, kind=ActionKind.SUMMON, source_card_id=13039848)
                if summon is not None:
                    return summon
            if (
                state.perspective_player == 1
                and not state.is_first_turn
                and has_mon
                and state.opponent_state.lp > 1300
            ):
                to_bp = find_action(actions, kind=ActionKind.CHANGE_PHASE, phase_target="BP_START")
                if to_bp is not None:
                    return to_bp

        if state.phase in (Phase.BP_START, Phase.BP_STEP) and state.perspective_player == state.turn_player:
            direct = find_action(actions, kind=ActionKind.DIRECT_ATTACK)
            if direct is not None and state.opponent_state.lp > 1300:
                return direct

        return pick_passive_action(state, actions)

    def _can_activate_lethal_ring_on_own_turn(
        state: PlayerState, actions: list[LegalAction]
    ) -> bool:
        if state.perspective_player != 0 or state.turn_player != 0:
            return False
        faceup_monsters = [
            m
            for m in (*state.self_state.monster_zones, *state.opponent_state.monster_zones)
            if m is not None and m.is_public
        ]
        if not faceup_monsters:
            return False
        max_atk = max(m.atk for m in faceup_monsters)
        if state.self_state.lp > max_atk or state.opponent_state.lp > max_atk:
            return False
        return (
            find_action(
                actions,
                kinds=(ActionKind.ACTIVATE_EFFECT, ActionKind.CHAIN_ACTIVATE),
                source_card_ids=ring_ids,
            )
            is not None
        )

    step_res, _state, actions = advance_until(
        goat_harness,
        step_res,
        _can_activate_lethal_ring_on_own_turn,
        chooser=_bring_to_lethal_ring,
        max_steps=600,
    )
    ring_act = find_action(
        actions,
        kinds=(ActionKind.ACTIVATE_EFFECT, ActionKind.CHAIN_ACTIVATE),
        source_card_ids=ring_ids,
    )
    assert ring_act is not None
    step_res = goat_harness.step(ring_act.action_index)

    # Select target and let Ring of Destruction resolve on P0's own turn -> simultaneous draw
    step_res, _, _ = advance_until(
        goat_harness,
        step_res,
        lambda _s, _a: False,
        chooser=lambda s, a: find_action(a, kind=ActionKind.SELECT_CARD) or pick_passive_action(s, a),
        max_steps=30,
    )

    assert step_res.done is True
    assert step_res.result is not None
    assert step_res.result.winner is None
    assert step_res.result.reason == DuelResultReason.DRAW_SIMULTANEOUS
    assert step_res.result.final_lp == [0, 0]


# ---------------------------------------------------------------------------
# 5. Sinister Serpent (Pre-Errata) Standby Phase Recursion (No Banish)
# ---------------------------------------------------------------------------


@requires_core
def test_05_sinister_serpent_pre_errata_standby_recursion(goat_harness: DuelHarness) -> None:
    """Pre-Errata Sinister Serpent returns from GY to hand across 2 own Standby Phases with no banish."""
    p0_deck = make_legal_filler_deck(
        name="serpent_p0",
        required_cards=[CARD_SINISTER_SERPENT, CARD_GRACEFUL_CHARITY],
    )
    p1_deck = make_legal_filler_deck(name="serpent_p1")
    step_res = goat_harness.reset([p0_deck, p1_deck], DEFAULT_RNG_SEED, starting_player=0)

    serpent_ids = (CARD_SINISTER_SERPENT, CARD_SINISTER_SERPENT_GOAT)

    def _discard_serpent_chooser(state: PlayerState, actions: list[LegalAction]) -> LegalAction:
        # Prefer selecting Sinister Serpent when discarding (End Phase hand limit or Graceful Charity)
        if state.perspective_player == 0 and state.prompt is not None:
            if state.prompt.prompt_type == PromptType.SELECT_CARD:
                pick_serpent = find_action(
                    actions, kind=ActionKind.SELECT_CARD, source_card_ids=serpent_ids
                )
                if pick_serpent is not None:
                    return pick_serpent
            if state.turn_player == 0 and state.phase == Phase.M1:
                gc = find_action(
                    actions, kind=ActionKind.ACTIVATE_EFFECT, source_card_id=CARD_GRACEFUL_CHARITY
                )
                if gc is not None:
                    return gc
        return pick_passive_action(state, actions)

    # Step 1: Get Sinister Serpent into P0's Graveyard
    step_res, _state, _ = advance_until(
        goat_harness,
        step_res,
        lambda s, _a: (
            s.perspective_player == 0
            and any(c.card_id in serpent_ids for c in s.self_state.graveyard)
        ),
        chooser=_discard_serpent_chooser,
        max_steps=400,
    )

    # Step 2: Verify Sinister Serpent returns to hand during 2 consecutive own Standby Phases
    for cycle in range(2):
        # Wait for P0's Standby Phase prompt to return Sinister Serpent
        step_res, sp_state, sp_actions = advance_until(
            goat_harness,
            step_res,
            lambda s, a: (
                s.perspective_player == 0
                and s.turn_player == 0
                and s.phase == Phase.SP
                and (
                    find_action(a, kind=ActionKind.SELECT_YES) is not None
                    or find_action(
                        a,
                        kinds=(ActionKind.ACTIVATE_EFFECT, ActionKind.CHAIN_ACTIVATE),
                        source_card_ids=serpent_ids,
                    )
                    is not None
                )
            ),
            chooser=_discard_serpent_chooser,
            max_steps=200,
        )
        accept = find_action(sp_actions, kind=ActionKind.SELECT_YES) or find_action(
            sp_actions,
            kinds=(ActionKind.ACTIVATE_EFFECT, ActionKind.CHAIN_ACTIVATE),
            source_card_ids=serpent_ids,
        )
        assert accept is not None
        step_res = goat_harness.step(accept.action_index)

        # Confirm Sinister Serpent is back in P0 hand and P0 banished pile remains empty
        step_res, m1_state, _ = advance_until(
            goat_harness,
            step_res,
            lambda s, _a: s.perspective_player == 0 and s.turn_player == 0 and s.phase == Phase.M1,
            max_steps=40,
        )
        assert any(c.card_id in serpent_ids for c in m1_state.self_state.hand), (
            f"Cycle {cycle + 1}: Sinister Serpent did not return to P0 hand"
        )
        assert m1_state.self_state.banished == [], (
            f"Cycle {cycle + 1}: Pre-Errata Sinister Serpent must NOT banish itself"
        )

        if cycle == 0:
            # Put Sinister Serpent back into GY via End Phase 7-card discard so cycle 2 triggers
            step_res, _, _ = advance_until(
                goat_harness,
                step_res,
                lambda s, _a: (
                    s.perspective_player == 0
                    and any(c.card_id in serpent_ids for c in s.self_state.graveyard)
                ),
                chooser=_discard_serpent_chooser,
                max_steps=250,
            )


# ---------------------------------------------------------------------------
# 6. Scapegoat Token + Metamorphosis -> Thousand-Eyes Restrict + Priority
# ---------------------------------------------------------------------------


@requires_core
def test_06_scapegoat_token_metamorphosis_thousand_eyes_restrict(
    goat_harness: DuelHarness,
) -> None:
    """P0 activates Scapegoat on P1 EP -> M1 Metamorphosis tributes Token -> TER + priority CL1."""
    # Also validates Unlimited Fusion Deck (>15 cards) accepted by the live engine
    p0_fusion = make_unlimited_fusion_deck(
        25,
        include_cards=[
            CARD_THOUSAND_EYES_RESTRICT,
            CARD_THOUSAND_EYES_RESTRICT,
            CARD_THOUSAND_EYES_RESTRICT,
        ],
    )
    p0_deck = make_legal_filler_deck(
        name="goat_ter_p0",
        required_cards=[
            CARD_SCAPEGOAT,
            CARD_SCAPEGOAT,
            CARD_SCAPEGOAT,
            CARD_METAMORPHOSIS,
            CARD_METAMORPHOSIS,
            CARD_METAMORPHOSIS,
        ],
        fusion_deck=p0_fusion,
    )
    p1_deck = make_legal_filler_deck(
        name="goat_ter_p1",
        required_cards=[
            13039848,  # Face-up monster target for TER equip
            13039848,
            13039848,
            CARD_TORRENTIAL_TRIBUTE,  # Fast-effect response so TER ignition priority CL1 is observable
        ],
    )
    step_res = goat_harness.reset([p0_deck, p1_deck], DEFAULT_RNG_SEED, starting_player=0)

    scapegoat_ids = (CARD_SCAPEGOAT, CARD_SCAPEGOAT_GOAT)
    ter_ids = (CARD_THOUSAND_EYES_RESTRICT, CARD_THOUSAND_EYES_RESTRICT_GOAT)
    p0_keep_ids = (*scapegoat_ids, CARD_METAMORPHOSIS)

    def _setup_goat_combo(state: PlayerState, actions: list[LegalAction]) -> LegalAction:
        # Protect Scapegoat & Metamorphosis from End Phase hand-limit discard
        if state.prompt is not None and state.prompt.prompt_type == PromptType.SELECT_CARD:
            if state.perspective_player == 0:
                for act in actions:
                    if act.kind == ActionKind.SELECT_CARD and act.source_card_id not in p0_keep_ids:
                        return act
            elif state.perspective_player == 1:
                for act in actions:
                    if act.kind == ActionKind.SELECT_CARD and act.source_card_id != CARD_TORRENTIAL_TRIBUTE:
                        return act

        # P0 sets Scapegoat proactively
        if state.perspective_player == 0 and state.turn_player == 0 and state.phase == Phase.M1:
            set_goat = find_action(
                actions, kind=ActionKind.SET_SPELL_TRAP, source_card_ids=scapegoat_ids
            )
            if set_goat is not None:
                return set_goat
        # P1 sets Torrential Tribute and summons a face-up monster so TER has a valid equip target
        if state.perspective_player == 1 and state.turn_player == 1 and state.phase == Phase.M1:
            set_tt = find_action(
                actions, kind=ActionKind.SET_SPELL_TRAP, source_card_id=CARD_TORRENTIAL_TRIBUTE
            )
            if set_tt is not None:
                return set_tt
            has_mon = any(m is not None for m in state.self_state.monster_zones)
            if not has_mon:
                summon = find_action(actions, kind=ActionKind.SUMMON, source_card_id=13039848)
                if summon is not None:
                    return summon
        return pick_passive_action(state, actions)

    # Step 1: Activate Scapegoat during P1's End Phase while P0 holds Metamorphosis and P1 controls a monster + set TT
    step_res, _state, ep_actions = advance_until(
        goat_harness,
        step_res,
        lambda s, a: (
            s.perspective_player == 0
            and s.turn_player == 1
            and s.phase == Phase.EP
            and any(c.card_id == CARD_METAMORPHOSIS for c in s.self_state.hand)
            and any(m is not None for m in s.opponent_state.monster_zones)
            and any(st is not None for st in s.opponent_state.spell_trap_zones)
            and find_action(
                a,
                kinds=(ActionKind.ACTIVATE_EFFECT, ActionKind.CHAIN_ACTIVATE),
                source_card_ids=scapegoat_ids,
            )
            is not None
        ),
        chooser=_setup_goat_combo,
        max_steps=400,
    )
    goat_act = find_action(
        ep_actions,
        kinds=(ActionKind.ACTIVATE_EFFECT, ActionKind.CHAIN_ACTIVATE),
        source_card_ids=scapegoat_ids,
    )
    assert goat_act is not None
    step_res = goat_harness.step(goat_act.action_index)

    # Step 2: Advance to P0's M1 and verify 4 Level 1 Sheep Tokens (is_token is True)
    step_res, m1_state, m1_actions = advance_until(
        goat_harness,
        step_res,
        lambda s, _a: s.perspective_player == 0 and s.turn_player == 0 and s.phase == Phase.M1,
        max_steps=60,
    )
    tokens = [m for m in m1_state.self_state.monster_zones if m is not None and m.is_token]
    assert len(tokens) == 4
    assert all(tok.level == 1 for tok in tokens)

    # Step 3: Activate Metamorphosis tributing 1 Sheep Token -> Special Summon Thousand-Eyes Restrict
    meta_act = find_action(
        m1_actions, kind=ActionKind.ACTIVATE_EFFECT, source_card_id=CARD_METAMORPHOSIS
    )
    assert meta_act is not None
    step_res = goat_harness.step(meta_act.action_index)

    def _resolve_metamorphosis(state: PlayerState, actions: list[LegalAction]) -> LegalAction:
        pick_ter = find_action(
            actions, kind=ActionKind.SELECT_CARD, source_card_ids=ter_ids
        )
        if pick_ter is not None:
            return pick_ter
        pick_card = find_action(actions, kind=ActionKind.SELECT_CARD)
        if pick_card is not None:
            return pick_card
        return pick_passive_action(state, actions)

    # Wait until Thousand-Eyes Restrict is on P0's monster zone and P0 gets priority prompt
    step_res, ter_state, ter_actions = advance_until(
        goat_harness,
        step_res,
        lambda s, a: (
            s.perspective_player == 0
            and any(
                m is not None and m.card_id in ter_ids
                for m in s.self_state.monster_zones
            )
            and find_action(
                a,
                kinds=(ActionKind.ACTIVATE_EFFECT, ActionKind.CHAIN_ACTIVATE),
                source_card_ids=ter_ids,
            )
            is not None
        ),
        chooser=_resolve_metamorphosis,
        max_steps=40,
    )

    assert ter_state.prompt is not None
    assert ter_state.prompt.acting_player == 0
    assert ter_state.self_state.has_priority is True

    # Activate Thousand-Eyes Restrict ignition effect as CL1 to target & equip opponent's monster
    ter_eff = find_action(
        ter_actions,
        kinds=(ActionKind.ACTIVATE_EFFECT, ActionKind.CHAIN_ACTIVATE),
        source_card_ids=ter_ids,
    )
    assert ter_eff is not None
    step_res = goat_harness.step(ter_eff.action_index)

    # Target opponent's monster and verify CL1 + equip resolution
    step_res, cl1_state, _ = advance_until(
        goat_harness,
        step_res,
        lambda s, _a: bool(s.chain_stack),
        chooser=lambda _s, a: find_action(a, kind=ActionKind.SELECT_CARD) or a[0],
        max_steps=20,
    )
    assert cl1_state.chain_stack[0].chain_index == 1
    assert cl1_state.chain_stack[0].card_id in ter_ids
    assert len(cl1_state.chain_stack[0].target_instance_ids) >= 1

    # Finish resolving chain and confirm opponent's monster is equipped to TER
    step_res, final_state, _ = advance_until(
        goat_harness,
        step_res,
        lambda s, _a: not s.chain_stack and s.perspective_player == 0,
        max_steps=30,
    )
    ter_inst = next(
        m
        for m in final_state.self_state.monster_zones
        if m is not None and m.card_id in ter_ids
    )
    equipped = [
        st
        for st in final_state.self_state.spell_trap_zones
        if st is not None and st.equip_target_id == ter_inst.instance_id
    ]
    assert len(equipped) == 1
    _state_check, _actions_check = assert_step_invariants(goat_harness, step_res.acting_player)
