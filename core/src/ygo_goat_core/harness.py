"""Abstract DuelHarness contract and compiled C++17 (`_ygo_goat_core`) wrapper.

Downstream tracks (`track_nn/`, `track_llm/`, `deck_evo/`, `arena/`) build against
this interface. `_ygo_goat_core` wraps `edo9300/ygopro-core` (v11.0+) via its
pure-C `OCG_*` API.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ygo_goat_core.schema.serialization import from_dict, to_dict
from ygo_goat_core.schema.types import (
    DeckList,
    DuelResult,
    LegalAction,
    PlayerState,
    Replay,
)

_CORE_DIR: Path = Path(__file__).resolve().parents[2]
_DEFAULT_ASSETS_DIR: Path = _CORE_DIR / "assets"
_DEFAULT_CONFIG_PATH: Path = _CORE_DIR / "configs" / "goat_2005_04.yaml"
_DEFAULT_MANIFEST_PATH: Path = _CORE_DIR / "configs" / "assets_manifest.yaml"

_U64_MASK: int = (1 << 64) - 1
_U32_MASK: int = (1 << 32) - 1

_ASSET_STORE_LOCK = threading.Lock()
_CACHED_ASSET_STORES: dict[tuple[str, str], Any] = {}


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
    """Placeholder harness retained for contract testing and offline environments."""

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


def _load_yaml_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    import yaml  # type: ignore[import-untyped]

    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else {}


def _read_cdb_records(cdb_path: Path) -> list[tuple[int, int, int, int, int, int, int, int, int]]:
    rows: list[tuple[int, int, int, int, int, int, int, int, int]] = []
    conn = sqlite3.connect(f"file:{cdb_path}?mode=ro", uri=True)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, alias, setcode, type, level, attribute, race, atk, def FROM datas"
        )
        for cid, alias, setcode, ctype, level, attr, race, atk, defense in cur.fetchall():
            rows.append(
                (
                    int(cid) & _U32_MASK,
                    int(alias or 0) & _U32_MASK,
                    int(setcode or 0) & _U64_MASK,
                    int(ctype or 0) & _U32_MASK,
                    int(level or 0) & _U32_MASK,
                    int(attr or 0) & _U32_MASK,
                    int(race or 0) & _U64_MASK,
                    int(atk or 0),
                    int(defense or 0),
                )
            )
    finally:
        conn.close()
    return rows


def _get_or_build_asset_store(
    native_mod: Any,
    assets_dir: Path,
    manifest_path: Path,
) -> Any:
    cache_key = (str(assets_dir.resolve()), str(manifest_path.resolve()))
    with _ASSET_STORE_LOCK:
        cached = _CACHED_ASSET_STORES.get(cache_key)
        if cached is not None:
            return cached

        store = native_mod.AssetStore()

        # Overlay order: cards.cdb -> cards-unofficial.cdb (legacy pre-errata) -> goat-entries.cdb
        babel_dir = assets_dir / "BabelCDB"
        for cdb_name in ("cards.cdb", "cards-unofficial.cdb", "goat-entries.cdb"):
            cdb_path = babel_dir / cdb_name
            if cdb_path.is_file():
                store.add_card_records_bulk(_read_cdb_records(cdb_path))

        # Load deterministic official <-> GOAT ID mapping & legal cardpool whitelist
        id_map_path = assets_dir / "goat_id_map.json"
        if id_map_path.is_file():
            id_map = json.loads(id_map_path.read_text(encoding="utf-8"))
            off_to_goat = {
                int(k): int(v) for k, v in id_map.get("official_to_goat", {}).items()
            }
            goat_to_off = {
                int(k): int(v) for k, v in id_map.get("goat_to_official", {}).items()
            }
            legal_ids = sorted(
                int(k) for k, lim in id_map.get("banlist", {}).items() if int(lim) > 0
            )
            store.set_id_maps(off_to_goat, goat_to_off, legal_ids)

        # Script search priority: goat/ -> pre-errata/ -> official/ -> unofficial/ -> root
        scripts_root = assets_dir / "CardScripts"
        script_dirs: list[str] = []
        for sub in ("goat", "pre-errata", "official", "unofficial", "."):
            p = scripts_root if sub == "." else (scripts_root / sub)
            if p.is_dir():
                script_dirs.append(str(p))
        store.set_script_dirs(script_dirs)

        # Provenance metadata for deterministic replays
        core_commit = ""
        manifest_hash = ""
        if manifest_path.is_file():
            raw_bytes = manifest_path.read_bytes()
            manifest_hash = hashlib.sha256(raw_bytes).hexdigest()
            manifest = _load_yaml_dict(manifest_path)
            for repo in manifest.get("repositories", []):
                if isinstance(repo, dict) and repo.get("name") == "ygopro-core":
                    core_commit = str(repo.get("pinned_commit") or "")
                    break
        store.set_provenance(core_commit, manifest_hash)

        _CACHED_ASSET_STORES[cache_key] = store
        return store


def _outcome_dict_to_step_result(raw: dict[str, Any]) -> StepResult:
    res_dict = raw.get("result")
    result = from_dict(DuelResult, res_dict) if res_dict is not None else None
    acting = raw.get("acting_player")
    return StepResult(
        done=bool(raw["done"]),
        result=result,
        acting_player=int(acting) if acting is not None else None,
        step_index=int(raw.get("step_index", 0)),
        auto_resolved_steps=int(raw.get("auto_resolved_steps", 0)),
    )


class CppDuelHarness(DuelHarness):
    """Compiled C++17 `edo9300/ygopro-core` v11.0 GOAT Format duel harness."""

    def __init__(
        self,
        *,
        assets_dir: Path | None = None,
        config_path: Path | None = None,
        manifest_path: Path | None = None,
        shuffle_decks: bool = True,
    ) -> None:
        try:
            from ygo_goat_core import _ygo_goat_core as native_mod  # type: ignore[attr-defined]
        except ImportError as exc:
            raise CoreNotBuiltError() from exc

        resolved_assets = assets_dir or _DEFAULT_ASSETS_DIR
        resolved_config = config_path or _DEFAULT_CONFIG_PATH
        resolved_manifest = manifest_path or _DEFAULT_MANIFEST_PATH

        cfg_yaml = _load_yaml_dict(resolved_config)
        safety = cfg_yaml.get("safety_limits") or {}

        cfg = native_mod.HarnessConfig()
        cfg.starting_lp = int(cfg_yaml.get("starting_lp", 8000))
        cfg.starting_hand = int(cfg_yaml.get("starting_hand", 5))
        cfg.draw_count = int(cfg_yaml.get("draw_count", 1))
        cfg.enable_unsafe_lua_libraries = bool(
            cfg_yaml.get("enable_unsafe_lua_libraries", False)
        )
        cfg.auto_resolve_single_action = bool(
            cfg_yaml.get("auto_resolve_single_action", True)
        )
        cfg.max_turns = int(safety.get("max_turns", 100))
        cfg.max_steps_per_turn = int(safety.get("max_steps_per_turn", 200))
        cfg.max_same_chain_repeat = int(safety.get("max_same_chain_repeat", 16))
        cfg.shuffle_decks = bool(shuffle_decks)

        store = _get_or_build_asset_store(native_mod, resolved_assets, resolved_manifest)
        self._native = native_mod.NativeDuelHarness(store, cfg)

    def reset(
        self,
        decks: Sequence[DeckList],
        rng_seed: Sequence[int],
        starting_player: int = 0,
    ) -> StepResult:
        if len(decks) != 2:
            raise ValueError(f"Expected exactly 2 decks, got {len(decks)}")
        if len(rng_seed) != 4:
            raise ValueError(f"Expected 4-word uint64 Xoshiro256 seed, got {len(rng_seed)}")
        raw = self._native.reset(
            [to_dict(decks[0]), to_dict(decks[1])],
            [int(w) & _U64_MASK for w in rng_seed],
            int(starting_player),
        )
        return _outcome_dict_to_step_result(raw)

    def step(self, action_index: int) -> StepResult:
        raw = self._native.step(int(action_index))
        return _outcome_dict_to_step_result(raw)

    def get_player_state(self, player: int) -> PlayerState:
        return from_dict(PlayerState, self._native.get_player_state(int(player)))

    def get_god_state(self) -> PlayerState:
        return from_dict(PlayerState, self._native.get_god_state())

    def get_legal_actions(self) -> list[LegalAction]:
        return [from_dict(LegalAction, d) for d in self._native.get_legal_actions()]

    def export_replay(self) -> Replay:
        return from_dict(Replay, self._native.export_replay())

    def restore_snapshot(
        self,
        replay: Replay,
        up_to_step: int | None = None,
    ) -> StepResult:
        raw = self._native.restore_snapshot(
            to_dict(replay),
            None if up_to_step is None else int(up_to_step),
        )
        return _outcome_dict_to_step_result(raw)

    @property
    def engine_logs(self) -> list[str]:
        return list(self._native.engine_logs())


def create_default_harness() -> DuelHarness:
    """Instantiate the compiled C++ duel harness, or raise `CoreNotBuiltError` if unavailable."""
    return CppDuelHarness()
