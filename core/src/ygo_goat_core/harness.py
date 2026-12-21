"""Abstract DuelHarness contract and Phase 0-A placeholder exception/stub.

Downstream tracks (`track_nn/`, `track_llm/`, `deck_evo/`, `arena/`) build against
this interface. Phase 0-B supplies the compiled C++17 `pybind11` extension
`_ygo_goat_core` wrapping `edo9300/ygopro-core` (v11+).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from ygo_goat_core.schema.types import (
    DeckList,
    DuelResult,
    LegalAction,
    PlayerState,
    Replay,
)


class CoreNotBuiltError(RuntimeError):
    """Raised when attempting to run a live duel before Phase 0-B builds `_ygo_goat_core`."""

    DEFAULT_MESSAGE = (
        "Compiled ygopro-core extension `_ygo_goat_core` is not built yet. "
        "Complete Phase 0-B on WSL2 ext4 (`~/projects/ygo-goat-ai`) to compile "
        "`edo9300/ygopro-core` (v11+) and its pybind11 bindings."
    )

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.DEFAULT_MESSAGE)


@dataclass
class StepResult:
    """Outcome of a single `reset`, `step`, or `restore_snapshot` transition."""

    done: bool
    result: DuelResult | None = None
    acting_player: int | None = None
    step_index: int = 0
    auto_resolved_steps: int = 0


class DuelHarness(ABC):
    """Abstract interface for a single deterministic GOAT Format duel instance."""

    @abstractmethod
    def reset(
        self,
        decks: Sequence[DeckList],
        rng_seed: Sequence[int],
        starting_player: int = 0,
    ) -> StepResult:
        """Initialize and start a new duel with 2 decks and a 4-word uint64 Xoshiro256 seed."""

    @abstractmethod
    def step(self, action_index: int) -> StepResult:
        """Apply legal action `action_index` (0..K-1) and advance until next decision or duel end."""

    @abstractmethod
    def get_player_state(self, player: int) -> PlayerState:
        """Return a strictly redacted `PlayerView` state from `player`'s perspective (0 or 1)."""

    @abstractmethod
    def get_god_state(self) -> PlayerState:
        """Return an unredacted `GodView` state (for training critics/debugging only, never policy input)."""

    @abstractmethod
    def get_legal_actions(self) -> list[LegalAction]:
        """Return the contiguous 0..K-1 structured legal actions for the active prompt."""

    @abstractmethod
    def export_replay(self) -> Replay:
        """Export the full deterministic command-log replay for the current duel."""

    @abstractmethod
    def restore_snapshot(
        self,
        replay: Replay,
        up_to_step: int | None = None,
    ) -> StepResult:
        """Deterministically reconstruct duel state by replaying commands up to `up_to_step`."""


class StubDuelHarness(DuelHarness):
    """Placeholder harness active during Phase 0-A before `_ygo_goat_core` is compiled."""

    def reset(
        self,
        decks: Sequence[DeckList],
        rng_seed: Sequence[int],
        starting_player: int = 0,
    ) -> StepResult:
        raise CoreNotBuiltError()

    def step(self, action_index: int) -> StepResult:
        raise CoreNotBuiltError()

    def get_player_state(self, player: int) -> PlayerState:
        raise CoreNotBuiltError()

    def get_god_state(self) -> PlayerState:
        raise CoreNotBuiltError()

    def get_legal_actions(self) -> list[LegalAction]:
        raise CoreNotBuiltError()

    def export_replay(self) -> Replay:
        raise CoreNotBuiltError()

    def restore_snapshot(
        self,
        replay: Replay,
        up_to_step: int | None = None,
    ) -> StepResult:
        raise CoreNotBuiltError()


def create_default_harness() -> DuelHarness:
    """Instantiate the compiled C++ duel harness, or raise `CoreNotBuiltError` if unavailable."""
    try:
        from ygo_goat_core import _ygo_goat_core  # type: ignore[attr-defined]
    except ImportError as exc:
        raise CoreNotBuiltError() from exc
    return _ygo_goat_core.CppDuelHarness()
