# 2005.04 GOAT Format Rules, `DUEL_MODE_GOAT` Flags & Pre-Errata Assets

This document is the verified Phase 0 specification for **Yu-Gi-Oh! 2005.04 TCG GOAT Format** rules, `edo9300/ygopro-core` bitmask configuration, ProjectIgnis Pre-Errata assets, deterministic `.ydk` passcode mapping, and Phase 0-B smoke tests.

---

## 1. `DUEL_MODE_GOAT` Bitmask Specification (All 17 Flags)

Verified from `ProjectIgnis/CardScripts/blob/master/constant.lua` (matching `uint64_t OCG_DuelOptions.flags` in `edo9300/ygopro-core` v11.0):

```lua
DUEL_MODE_MR1 = (
    DUEL_OCG_OBSOLETE_IGNITION
  | DUEL_1ST_TURN_DRAW
  | DUEL_1_FIELD
  | DUEL_SPSUMMON_ONCE_OLD_NEGATE
  | DUEL_RETURN_TO_DECK_TRIGGERS
  | DUEL_CANNOT_SUMMON_OATH_OLD
)

DUEL_MODE_GOAT = (
    DUEL_MODE_MR1
  | DUEL_TCG_FAST_EFFECT_IGNITION
  | DUEL_USE_TRAPS_IN_NEW_CHAIN
  | DUEL_6_STEP_BATLLE_STEP
  | DUEL_TRIGGER_WHEN_PRIVATE_KNOWLEDGE
  | DUEL_EQUIP_NOT_SENT_IF_MISSING_TARGET
  | DUEL_0_ATK_DESTROYED
  | DUEL_STORE_ATTACK_REPLAYS
  | DUEL_SINGLE_CHAIN_IN_DAMAGE_SUBSTEP
  | DUEL_CAN_REPOS_IF_NON_SUMPLAYER
  | DUEL_TCG_SEGOC_NONPUBLIC
  | DUEL_TCG_SEGOC_FIRSTTRIGGER
)
```

> **Build-Time Symbolic Binding Rule:** Always bind these constants symbolically from the pinned `ocgapi_constants.h` / `constant.lua` headers at C++ compile time and assert at startup that the resulting 64-bit composite mask equals `0x7F80D072CULL`. Never rely solely on raw hardcoded literals.

### 1.1 `DUEL_MODE_MR1` Component Bits (`0xD0700`, 6 Bits)

| Flag Name | Verified Hex | GOAT / MR1 Rule Behavior |
| :--- | :---: | :--- |
| `DUEL_OCG_OBSOLETE_IGNITION` *(alias: `DUEL_OBSOLETE_IGNITION`)* | `0x100` | Legacy ignition effect priority on monster summon. |
| `DUEL_1ST_TURN_DRAW` | `0x200` | Turn-1 starting player draws a card on Draw Phase (6 cards in hand). |
| `DUEL_1_FIELD` | `0x400` | Single shared Field Spell rule: activating a new Field Spell destroys/replaces the existing one. |
| `DUEL_RETURN_TO_DECK_TRIGGERS` | `0x10000` | Legacy trigger handling when cards return to the Deck. |
| `DUEL_SPSUMMON_ONCE_OLD_NEGATE` | `0x40000` | Legacy negated once-per-turn Special Summon handling. |
| `DUEL_CANNOT_SUMMON_OATH_OLD` | `0x80000` | Legacy summon-oath restriction behavior. |

*(Note: `DUEL_OBSOLETE_RULING` is aliased to `DUEL_MODE_MR1`.)*

### 1.2 GOAT-Specific Component Bits (11 Bits)

| Flag Name | Verified Hex | GOAT Rule Behavior / Upstream Notes |
| :--- | :---: | :--- |
| `DUEL_USE_TRAPS_IN_NEW_CHAIN` | `0x4` | Legacy timing for Trap activation in new chains. |
| `DUEL_6_STEP_BATLLE_STEP` | `0x8` | **Upstream typo `BATLLE` verbatim** in `constant.lua` — 6-substep Damage/Battle Step model. |
| `DUEL_TRIGGER_WHEN_PRIVATE_KNOWLEDGE` | `0x20` | Legacy trigger activation handling from private-knowledge locations. |
| `DUEL_EQUIP_NOT_SENT_IF_MISSING_TARGET` | `0x8000000` | Legacy Equip Spell resolution when target is no longer valid. |
| `DUEL_0_ATK_DESTROYED` | `0x10000000` | 0 ATK vs 0 ATK monsters destroy each other in battle. |
| `DUEL_STORE_ATTACK_REPLAYS` | `0x20000000` | Legacy attack replay storage semantics. |
| `DUEL_SINGLE_CHAIN_IN_DAMAGE_SUBSTEP` | `0x40000000` | Single chain per Damage Step substep. |
| `DUEL_CAN_REPOS_IF_NON_SUMPLAYER` | `0x80000000` | Allows manual battle position change if controller was not the summoning player. |
| `DUEL_TCG_SEGOC_NONPUBLIC` | `0x100000000` | Bit 32 — TCG SEGOC ordering for non-public trigger locations. |
| `DUEL_TCG_SEGOC_FIRSTTRIGGER` | `0x200000000` | Bit 33 — TCG SEGOC first-trigger ordering. |
| `DUEL_TCG_FAST_EFFECT_IGNITION` | `0x400000000` | Bit 34 *(named `DUEL_FAST_EFFECT_IGNITION` in `edo9300/ygopro-core` v11.0 release notes)* — treats ignition effects as fast effects if activated first in chain (Priority). |

- **Composite 64-bit Value:** `DUEL_MODE_GOAT = 0x7F80D072CULL` (`0xD0700 | 0x7F800002C`).

### 1.3 Explicitly Disabled (`0`) Flags

These flags MUST remain cleared (`0`) in `OCG_DuelOptions.flags`:

| Flag Name | Verified Hex | Reason Disabled in GOAT |
| :--- | :---: | :--- |
| `DUEL_PZONE` | `0x800` | No Pendulum Zones in 2005.04 GOAT. |
| `DUEL_SEPARATE_PZONE` | `0x1000` | No separate Pendulum Zones. |
| `DUEL_EMZONE` | `0x2000` | No Extra Monster Zones (standard 5+5 MR1 layout). |
| `DUEL_NO_HAND_LIMIT` | *(Rush Duel flag)* | Standard 6-card End Phase hand size limit applies. |

---

## 2. Pre-Errata Asset Sources & Override Priority

All card databases, Lua scripts, and banlists come from ProjectIgnis repositories pinned in `core/configs/assets_manifest.yaml`:

| Asset | Upstream Repository | Target Files / Folders |
| :--- | :--- | :--- |
| **Card Database** | `https://github.com/ProjectIgnis/BabelCDB` *(live mirrors: `DeltaBagooska` / `DeltaPuppetOfStrings`)* | `cards.cdb` (core DB) + `goat-entries.cdb` (GOAT pre-errata/format-specific entries) |
| **Card Scripts** | `https://github.com/ProjectIgnis/CardScripts` | Root (`constant.lua`, `utility.lua`, `proc_fusion.lua`), `goat/`, `official/`, `unofficial/` *(Note: there is NO `/pre-errata` root folder)* |
| **Banlist & Pool** | `https://github.com/ProjectIgnis/LFLists` | `GOAT.lflist.conf` (section header `#[2005.4 GOAT]` / `!2005.4 GOAT $whitelist`) |

### 2.1 Database Load Order (`OCG_DataReader`)

1. Load `cards.cdb` into the read-only in-memory map (`id -> CardRecord`).
2. Overlay `goat-entries.cdb` on top so any overlapping `id` in `goat-entries.cdb` overwrites the base entry.
3. Most GOAT pre-errata cards use **distinct custom passcodes** (`504700xxx` range, plus legacy pre-errata IDs such as `16226796` and `511xxxxxx`) with `datas.alias` pointing to the official Konami passcode, rather than mutating modern IDs in place.

### 2.2 Lua Script Resolution Order (`OCG_ScriptReader`)

Search directories strictly in this priority order:

1. `CardScripts/goat/`
2. `CardScripts/official/`
3. `CardScripts/unofficial/`
4. `CardScripts/` (root utility/procedure files)

For any card `id` (with database `alias`):
1. Search all four directories in priority order for `c<id>.lua` **first**, guaranteeing GOAT/pre-errata IDs load their dedicated pre-errata Lua implementation.
2. Only if `c<id>.lua` is not found in any directory (e.g., alternate artwork), fall back to searching the same priority order for `c<alias>.lua`.

---

## 3. Deterministic `.ydk` Official Passcode -> GOAT Pre-Errata ID Mapping

External `.ydk` decklists (from Format Library, GoatFormat.com, or DuelingBook) store **official modern Konami passcodes** (e.g., `72989439` for Black Luster Soldier - Envoy of the Beginning, `26202165` for Sangan, `78010363` for Witch of the Black Forest, `8131171` for Sinister Serpent, `83555666` for Ring of Destruction).

Feeding modern passcodes directly into `ygopro-core` would silently load post-errata modern card text/scripts instead of 2005.04 GOAT behavior. Therefore, `core/scripts/fetch_goat_assets.py` builds a deterministic mapping artifact (`goat_id_map.json`) directly from the pinned SQLite DBs and whitelist — **zero manual guesswork**:

1. **Parse `GOAT.lflist.conf` (`!2005.4 GOAT $whitelist`)** -> authoritative `(goat_id, limit)` banlist & legal cardpool table.
2. **Query `goat-entries.cdb`**:
   ```sql
   SELECT id, alias FROM datas WHERE alias != 0
   ```
   Filtered to `id IN GOAT.lflist.conf` -> exact `official_passcode -> goat_id` mapping.
3. **Cross-check remaining non-official IDs** (e.g., `16226796`, `511xxxxxx`) via `texts.name` join between `goat-entries.cdb` and `cards.cdb`.
4. **Script existence check:** Assert every legal `goat_id` resolves a valid `.lua` script via the priority order above (or is a Normal Monster with no effect script).

### 3.1 Verified GOAT Whitelist & Pre-Errata Examples

| Card Name | Official `.ydk` Passcode | Verified GOAT / `GOAT.lflist.conf` ID | GOAT Limit |
| :--- | :---: | :---: | :---: |
| Black Luster Soldier - Envoy of the Beginning | `72989439` | `504700118` | 1 (Limited) |
| Sangan | `26202165` | `504700178` | 1 (Limited) |
| Cyber Jar | *(official)* | `504700188` | 1 (Limited) |
| Injection Fairy Lily | *(official)* | `504700138` | 1 (Limited) |
| Sacred Phoenix of Nephthys | *(official)* | `504700099` | 1 (Limited) |
| Manticore of Darkness | *(official)* | `504700186` | 2 (Semi-Limited) |
| Vampire Lord | *(official)* | `504700087` | 2 (Semi-Limited) |
| Nobleman of Crossout | *(official)* | `504700116` | 2 (Semi-Limited) |
| Reinforcement of the Army | *(official)* | `504700055` | 2 (Semi-Limited) |
| Night Assailant (Pre-Errata) | *(official)* | `16226796` | 2 (Semi-Limited) |
| Sinister Serpent | `8131171` | `8131171` | 1 (Limited) |
| Ring of Destruction | `83555666` | `83555666` / `511000824` | 1 (Limited) |
| Brain Control | *(official)* | *(whitelisted)* | 3 (Unlimited) |
| Rescue Cat | *(official)* | *(whitelisted)* | 3 (Unlimited) |
| Chaos Emperor Dragon - Envoy of the End | *(official)* | *(whitelisted)* | 0 (Forbidden) |
| Crush Card Virus | — | *Excluded* | Illegal in 2005.04 TCG GOAT |

---

## 4. 2005.04 TCG Card Pool & Deck Validation Rules

- **Card Pool Cutoff (`goatformat.com`, `formatlibrary.com`, `GOAT.lflist.conf`):**
  - SJC Indianapolis (August 2005): Legend of Blue Eyes White Dragon (**LOB**) through **The Lost Millennium (TLM)**, plus Starter Decks (Yugi, Kaiba, Joey, Pegasus), Structure Decks 1–4, and promos released up to the cutoff.
  - **Exarion Universe is NOT legal** (Cybernetic Revolution and later sets are excluded).
  - Because `GOAT.lflist.conf` uses `$whitelist`, the whitelist file itself directly defines the exact legal card pool.
- **Deck Validation Rules (`core/configs/goat_2005_04.yaml`):**
  - **Main Deck:** `40..60` cards.
  - **Fusion Deck (Unlimited):** `0..unlimited` (`fusion_max: null`). `ygopro-core` does not enforce deck-size limits; our host validator MUST allow any non-negative Fusion Deck size with **no 15-card cap**, while still enforcing max 3 copies per card name (and banlist limits).
  - **Side Deck:** `0..15` cards.
  - **Copy Limit:** Max 3 copies per card name across Main + Fusion + Side, capped further by `GOAT.lflist.conf` (`0` Forbidden, `1` Limited, `2` Semi-Limited, `3` Unlimited).

---

## 5. Phase 0-B GOAT Smoke-Test Specifications (6 Scenarios / 7 Core Cards)

Phase 0-B MUST pass all six deterministic rule-engine smoke tests (covering all 7 verified GOAT benchmark cards) before Phase 1 begins:

| # | Smoke Test Scenario | Cards & Passcodes | Exact Expected GOAT / Pre-Errata Behavior |
| :-: | :--- | :--- | :--- |
| **1** | **Ignition Priority on Summon (Exiled Force)** | Exiled Force (`74131780`) | Turn player Normal Summons Exiled Force while opponent has set Bottomless Trap Hole / Torrential Tribute. Turn player receives priority **first** (`DUEL_TCG_FAST_EFFECT_IGNITION` / `DUEL_OCG_OBSOLETE_IGNITION`) and activates Exiled Force as **CL1**, Tributing itself as cost before opponent gets a response window. |
| **2** | **BLS Pre-Errata Priority, Attack Lock & Double Attack** | Black Luster Soldier - Envoy of the Beginning (`72989439` -> GOAT `504700118`, Lim 1) | Non-chain inherent Special Summon; retains ignition priority on summon to target & banish 1 monster as CL1 before opponent fast effects. Declaring an attack (even if negated) locks out the banish effect in MP2; destroying a monster by battle triggers its second-attack option. |
| **3** | **Ring of Destruction Pre-Errata** | Ring of Destruction (`83555666` / `511000824`, Lim 1) | Activatable on **either** player's turn; can target **any** face-up monster (including controller's own monster or one with ATK > player's LP); inflicts **simultaneous** damage equal to its ATK to both players (can end in a draw or win on own turn; no HOPT restriction). |
| **4** | **Sinister Serpent Pre-Errata Loop** | Sinister Serpent (`8131171`, Lim 1) | During controller's Standby Phase while in Graveyard, returns to hand with **no** banish drawback and **no** HOPT restriction; repeats cleanly on subsequent Standby Phases. |
| **5** | **Scapegoat + Metamorphosis Token Tribute** | Scapegoat (`73915051`, Unl 3) + Metamorphosis (`46411259`, Unl 3) | Scapegoat (Quick-Play) summons 4 Level 1 EARTH Beast `0/0` DEF Sheep Tokens and blocks Normal/Flip/Special Summons that turn (Normal Set still allowed). Tokens cannot be Tributed for a Tribute Summon, **but** ARE legal Tribute cost for Metamorphosis to Special Summon a Level 1 Fusion Monster from the Fusion Deck ignoring Fusion Material. |
| **6** | **Thousand-Eyes Restrict Priority & Field Lock** | Thousand-Eyes Restrict (`63519819`, Unl 3) | Summoned via Metamorphosis tributing a Level 1 Sheep Token; turn player retains ignition priority on summon to target & equip 1 opponent monster as CL1 before opponent fast-effect response; Continuous effect prevents all other monsters on the field from attacking or changing battle positions. |

In addition to the 6 card scenarios above, Phase 0-B smoke tests verify core `DUEL_MODE_GOAT` invariants: **Turn-1 draw** (`DUEL_1ST_TURN_DRAW`), **single shared Field Spell replacement** (`DUEL_1_FIELD`), **0 ATK vs 0 ATK mutual destruction** (`DUEL_0_ATK_DESTROYED`), **Unlimited Fusion Deck (>15 Fusion cards accepted)**, and **deterministic replay hash reproducibility** across identical `seed[4]` runs.
