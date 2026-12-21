# `edo9300/ygopro-core` Build Guide, `OCG_*` C API & Harness Design

This document is the verified Phase 0 reference for building and integrating `edo9300/ygopro-core` (v11.0+) into `ygo-goat-ai`'s C++17 / `pybind11` harness (`_ygo_goat_core`).

---

## 1. Repository, Toolchain & Build System

- **Upstream Repository:** `https://github.com/edo9300/ygopro-core`
- **Target Release Baseline:** **v11.0** (April 2025; major predecessor v10.0, September 2022). Pin an exact release tag/commit SHA in Phase 0-B (`core/configs/assets_manifest.yaml`).
- **Build System:** **Premake5** (`premake5.lua`) — `ygopro-core` does **not** ship a native CMake build.
  - Targets: `ocgcore` (static library `.a` / `.lib`) and `ocgcoreshared` (shared library `.so` / `.dll` / `.dylib`).
- **Compiler Standard:** **C++17** required (GCC >= 7, Clang >= 5.0, or MSVC >= VS 2017).
- **Lua Runtime:** **Bundled Lua 5.4** (**Lua 5.4.7** in v11.0), included as a **Git submodule** and compiled from source alongside `ocgcore`.
  - Always clone recursively:
    ```bash
    git clone --recurse-submodules https://github.com/edo9300/ygopro-core.git
    ```

### 1.1 Build Steps — WSL2 Ubuntu Linux (Primary Phase 0-B+ Target)

> All builds MUST run on native WSL2 `ext4` (`~/projects/ygo-goat-ai`), never under `/mnt/c/...`.

```bash
cd ~/projects/ygo-goat-ai/core/assets/ygopro-core

# 1. Fetch Premake5 binary via upstream helper
./scripts/install-premake5.sh linux

# 2. Generate GNU Make build files
./premake5 gmake2

# 3. Compile static library (or replace `ocgcore` with `ocgcoreshared`)
make -C build ocgcore config=release
```

### 1.2 Build Steps — Windows MSVC (Local Fallback / Verification)

Confirmed available on the local Windows workstation: Visual Studio 18 Community (`MSVC 14.52.37025`, `vcvars64.bat`, bundled `cmake.exe`, bundled `ninja.exe`).

```bat
cd C:\Users\seungchan\projects\ygo-goat-ai\core\assets\ygopro-core

REM Option A: Upstream helper script (generates build\ocgcore.sln)
scripts\generate.bat

REM Option B: Explicit Premake5 Visual Studio generation
premake5 vs2022
```

Then build the `ocgcore` target in `Release | x64` via MSBuild or Visual Studio Developer Command Prompt (`vcvars64.bat`).

### 1.3 Linking into Phase 0-B `pybind11` CMake Build

In Phase 0-B, `core/CMakeLists.txt` builds the Python C++17 extension `_ygo_goat_core` using `pybind11` with one of two clean integration options:

1. **Link Premake-built `ocgcore` static library (recommended):** Build `ocgcore` with `-fPIC` (Linux) via Premake5, import `libocgcore.a` / `ocgcore.lib` as an `IMPORTED STATIC` CMake target, add `ygopro-core/` to `target_include_directories`, and link into `pybind11_add_module(_ygo_goat_core ...)`.
2. **Direct parent CMake wrapper:** Compile the `ygopro-core` C++17 sources and bundled Lua 5.4.7 submodule sources directly inside a static library target in `core/CMakeLists.txt` matching `premake5.lua` definitions.

---

## 2. Modern Pure-C `OCG_*` API Reference

> **CRITICAL DISTINCTION (`edo9300` vs Legacy `Fluorohydride`):**
> `edo9300/ygopro-core` does **NOT** expose the legacy Fluorohydride API (`create_duel`, `create_duel_v2`, `start_duel`, `process`, `get_message`, `set_responsei`, `set_responseb`, `query_card`, or global `set_card_reader`/`set_script_reader`).
> All code in `ygo-goat-ai` MUST target the pure-C `OCG_*` API defined in `ocgapi.h`, `ocgapi_types.h`, and `ocgapi_constants.h` (split out from C++ `common.h`).

> **v11.0 ABI Breaking Change:** `edo9300/ygopro-core` v11.0 switched `ocgapi.h` struct parameters from **by-value** to **by-pointer** (`const OCG_DuelOptions*`, `const OCG_NewCardInfo*`, etc.). Always verify exact parameter constness/pointer signatures against the pinned commit's `ocgapi.h` during Phase 0-B compilation (especially `OCG_DuelQuery` / `OCG_DuelQueryLocation`).

### 2.1 Version & Lifecycle Functions

| Function | Signature / Notes |
| :--- | :--- |
| `OCG_GetVersion` | `void OCG_GetVersion(int* major, int* minor);` — verify runtime core matches pinned v11.x. |
| `OCG_CreateDuel` | `int OCG_CreateDuel(OCG_Duel* duel, const OCG_DuelOptions* options);` — returns `OCG_DuelCreationStatus` (`OCG_DUEL_CREATION_SUCCESS`, etc.). |
| `OCG_DestroyDuel` | `void OCG_DestroyDuel(OCG_Duel duel);` — MUST always be paired via C++ RAII (`std::unique_ptr` custom deleter or wrapper destructor). |
| `OCG_DuelNewCard` | `void OCG_DuelNewCard(OCG_Duel duel, const OCG_NewCardInfo* info);` — populates Main Deck, Fusion Deck, or preset smoke-test zones (`team`, `duelist`, `code`, controller `con`, location `loc`, sequence `seq`, position `pos`). |
| `OCG_StartDuel` | `void OCG_StartDuel(OCG_Duel duel);` — initializes opening hands and enters Turn 1. |

### 2.2 Step Loop & Binary I/O

| Function | Signature / Behavior |
| :--- | :--- |
| `OCG_DuelProcess` | `int OCG_DuelProcess(OCG_Duel duel);` — returns `OCG_DuelStatus`: `OCG_DUEL_STATUS_END`, `OCG_DUEL_STATUS_AWAITING`, or `OCG_DUEL_STATUS_CONTINUE`. Host loops while `CONTINUE`. |
| `OCG_DuelGetMessage` | `void* OCG_DuelGetMessage(OCG_Duel duel, uint32_t* length);` — returns pointer to internal binary message buffer and writes total byte length to `*length`. **Invalidated on the next core call — `memcpy` immediately!** |
| `OCG_DuelSetResponse` | `void OCG_DuelSetResponse(OCG_Duel duel, const void* buffer, uint32_t length);` — unified response setter with explicit byte length (replaces legacy `set_responsei` / `set_responseb`). |

### 2.3 State Query Functions

| Function | Signature / Behavior |
| :--- | :--- |
| `OCG_DuelQueryCount` | `uint32_t OCG_DuelQueryCount(OCG_Duel duel, uint8_t team, uint32_t loc);` — card count in a zone. |
| `OCG_DuelQuery` | `void* OCG_DuelQuery(OCG_Duel duel, uint32_t* length, OCG_QueryInfo info)` *(check pointer vs value in pinned v11 `ocgapi.h`)* — query a single card. |
| `OCG_DuelQueryLocation` | `void* OCG_DuelQueryLocation(OCG_Duel duel, uint32_t* length, OCG_QueryInfo info)` *(check pointer vs value in pinned v11 `ocgapi.h`)* — query all cards in a zone. |
| `OCG_DuelQueryField` | `void* OCG_DuelQueryField(OCG_Duel duel, uint32_t* length);` — query full field layout and zone counts. |

All `void*` buffers returned by `OCG_DuelQuery*` share the same lifetime rule as `OCG_DuelGetMessage`: **`memcpy` immediately before calling any other `OCG_*` function.**

### 2.4 `OCG_DuelOptions`, Per-Duel Callbacks & RNG Seeding

`OCG_DuelOptions` eliminates all global callback singletons by binding callbacks and opaque `void* payload` pointers per duel:

- **PRNG (`seed[4]`):** `uint64_t seed[4]` seeds **Xoshiro256** (introduced in v10.0). Given identical `seed[4]`, card database, Lua scripts, `flags`, deck order, and response sequence, replays are 100% deterministic.
- **Rules Bitmask (`flags`):** `uint64_t flags` — set to `DUEL_MODE_GOAT` (`0x7F80D072CULL`, bound symbolically from `ocgapi_constants.h`; see `docs/phase0/goat_rules_and_assets.md`).
- **Player Config (`team1`, `team2`):** `OCG_Player` structs configuring `startingLP` (`8000`), `startingDrawCount` (`5`), and `drawCountPerTurn` (`1`).
- **Lua Sandboxing (`enableUnsafeLibraries`):** `uint8_t enableUnsafeLibraries` (added in v10.0) controls access to unsafe Lua stdlib features (`io`, `dofile`, `loadfile`, `collectgarbage`). Keep unsafe libraries **disabled** (`enable_unsafe_lua_libraries: false` in `core/configs/goat_2005_04.yaml`, verifying exact boolean polarity in the pinned v11 `ocgapi_types.h`).
- **Per-Duel Callbacks (each paired with its own `void* payload`):**
  - `OCG_DataReader cardReader`: `void (*)(void* payload, uint32_t code, OCG_CardData* data)` — fills `OCG_CardData` from the read-only in-memory SQLite cache (`cards.cdb` overlaid with `goat-entries.cdb`).
  - `OCG_DataReaderDone cardReaderDone`: cleanup hook invoked after core consumes `OCG_CardData` (MUST free any host-allocated buffers such as setcode arrays to prevent leaks).
  - `OCG_ScriptReader scriptReader`: `size_t (*)(void* payload, OCG_Duel duel, const char* name)` — resolves Lua bytes in priority order (`goat/` -> `official/` -> `unofficial/` -> root) and feeds them to the core via:
    ```c
    OCG_LoadScript(OCG_Duel duel, const char* buffer, uint32_t length, const char* name);
    ```
  - `OCG_LogHandler logHandler`: `void (*)(void* payload, const char* string, int type)` — captures Lua runtime warnings/errors into structured diagnostics.

---

## 3. Verified `MSG_*` Prompt Opcodes & Atomic Step Decomposition

Binary messages returned by `OCG_DuelGetMessage` are parsed **strictly inside C++** (following the proven pattern in `sbl1996/ygo-agent` / `ygoenv`), never in Python.

### 3.1 Verified Prompt Opcode Table (`ocgapi_constants.h`)

| Opcode | Value | Engine Meaning | `PromptType` Schema Mapping | Harness Handling |
| :--- | :---: | :--- | :--- | :--- |
| `MSG_RETRY` | `1` | Invalid response rejected; core re-awaits input | *(Fatal error)* | **Abort immediately** (`DuelResultReason.ENGINE_ERROR`). Never retry blindly. |
| `MSG_SELECT_BATTLECMD` | `10` | Battle Phase attacks, fast effects, phase transitions | `BATTLE_CMD` | Direct flat action list (`ATTACK`, `DIRECT_ATTACK`, `ACTIVATE_EFFECT`, `CHANGE_PHASE`). |
| `MSG_SELECT_IDLECMD` | `11` | Main Phase open-state actions | `IDLE_CMD` | Direct flat action list (`SUMMON`, `SET_MONSTER`, `SPECIAL_SUMMON`, `REPOSITION`, `SET_SPELL_TRAP`, `ACTIVATE_EFFECT`, `CHANGE_PHASE`). |
| `MSG_SELECT_EFFECTYN` | `12` | Yes/No prompt to activate triggered effect | `SELECT_EFFECT_YN` | Binary choice (`SELECT_YES`, `SELECT_NO`). |
| `MSG_SELECT_YESNO` | `13` | Generic Yes/No prompt | `SELECT_YES_NO` | Binary choice (`SELECT_YES`, `SELECT_NO`). |
| `MSG_SELECT_OPTION` | `14` | Choose 1 of `N` effect descriptions | `SELECT_OPTION` | Flat `N`-way choice (`SELECT_OPTION` with `effect_desc_id`). |
| `MSG_SELECT_CARD` | `15` | Choose `min..max` cards (target/cost/etc.), optional cancel | `SELECT_CARD` | **Sequential atomic decomposition** (`SELECT_CARD`, `UNSELECT_CARD`, `FINISH_SELECTION`, `CANCEL_SELECTION`). |
| `MSG_SELECT_CHAIN` | `16` | Activate fast effect in response or pass (`-1`) | `SELECT_CHAIN` | Flat choice (`CHAIN_ACTIVATE` per legal effect + `PASS_CHAIN` if optional). |
| `MSG_SELECT_PLACE` | `18` | Select Monster / S&T / Field zone slot | `SELECT_PLACE` | Flat choice per legal zone (`SELECT_ZONE`); sequential if >1 slot requested. |
| `MSG_SELECT_POSITION` | `19` | Select face-up/down ATK/DEF position | `SELECT_POSITION` | Flat choice over allowed `Position` flags (`SELECT_POSITION`). |
| `MSG_SELECT_TRIBUTE` | `20` | Select tribute monster(s) for summon/cost | `SELECT_TRIBUTE` | **Sequential atomic decomposition** respecting tribute release values. |
| `MSG_SORT_CHAIN` | `21` | Order simultaneous trigger effects (SEGOC) | `SORT_CHAIN` | **Sequential atomic decomposition**: pick next chain link until sequence complete. |
| `MSG_SELECT_COUNTER` | `22` | Select cards to add/remove counters | `SELECT_COUNTER` | **Sequential atomic decomposition**: allocate 1 counter per atomic step until required total reached. |
| `MSG_SELECT_SUM` | `23` | Select card combination summing to required level/value | `SELECT_SUM` | **Sequential atomic decomposition** pruning candidates that cannot complete a valid sum. |
| `MSG_SELECT_DISFIELD` | `24` | Select disabled/target field zone(s) | `SELECT_DISFIELD` | Flat or sequential `SELECT_ZONE` over valid mask bits. |
| `MSG_SORT_CARD` | `25` | Reorder a card sequence (e.g., top of Deck) | `SORT_CARD` | **Sequential atomic decomposition**: pick next card slot in order. |
| `MSG_SELECT_UNSELECT_CARD` | `26` | Engine-native iterative toggle-select/unselect loop | `SELECT_UNSELECT_CARD` | Direct 1:1 mapping (`SELECT_CARD`, `UNSELECT_CARD`, `FINISH_SELECTION`, `CANCEL_SELECTION`). |
| `MSG_ROCK_PAPER_SCISSORS` | `132` | Rock-Paper-Scissors prompt | `ROCK_PAPER_SCISSORS` | 3-way choice (`RPS_ROCK`, `RPS_PAPER`, `RPS_SCISSORS`). |
| `MSG_ANNOUNCE_RACE` | `140` | Declare Monster Type (**64-bit race bitmask in v10+**) | `ANNOUNCE_RACE` | Flat or sequential `SELECT_RACE` over legal 64-bit race bits. |
| `MSG_ANNOUNCE_ATTRIB` | `141` | Declare Attribute | `ANNOUNCE_ATTRIB` | Flat or sequential `SELECT_ATTRIBUTE` over legal attribute bits. |
| `MSG_ANNOUNCE_CARD` | `142` | Declare a card passcode (**64-bit opcodes in v10+**) | `ANNOUNCE_CARD` | `SELECT_CARD_NAME` over legal GOAT whitelist candidates matching the engine filter opcodes. |
| `MSG_ANNOUNCE_NUMBER` | `143` | Declare a number from offered list | `ANNOUNCE_NUMBER` | Flat choice (`SELECT_NUMBER`). |

### 3.2 Sequential Atomic Step State Machine

```mermaid
flowchart TD
    P["OCG_DuelProcess() -> AWAITING"] --> PARSE["C++ Parser: memcpy & decode MSG_*"]
    PARSE --> CHECK_RETRY{"MSG_RETRY (1)?"}
    CHECK_RETRY -- Yes --> ABORT["Abort: ENGINE_ERROR"]
    CHECK_RETRY -- No --> BUILD["Build atomic LegalAction[0..K-1] + PromptContext"]
    BUILD --> K1{"K == 1 & auto_resolve_single_action?"}
    K1 -- Yes --> AUTO["Apply action_index=0 (auto_resolved=true)"]
    K1 -- No --> AGENT["Return PlayerState + LegalAction[] to Caller"]
    AGENT --> APPLY["Caller calls step(action_index)"]
    AUTO --> COMPLETE{"Substep complete?"}
    APPLY --> COMPLETE
    COMPLETE -- No --> BUILD
    COMPLETE -- Yes --> SEND["Serialize binary buffer -> OCG_DuelSetResponse()"]
    SEND --> P
```

- When a multi-pick prompt is active (`MSG_SELECT_CARD`, `MSG_SELECT_TRIBUTE`, `MSG_SELECT_SUM`, `MSG_SORT_CARD`, `MSG_SORT_CHAIN`, `MSG_SELECT_COUNTER`), the C++ harness holds an internal `PendingPromptState` without calling `OCG_DuelSetResponse` until the agent selects enough items or chooses `FINISH_SELECTION` / `CANCEL_SELECTION`.
- Every atomic substep updates `PromptContext.substep_index`, `selected_instance_ids`, `can_finish`, and `can_cancel`, and emits a fresh contiguous `LegalAction[0..K-1]` list.
- Whenever `K == 1` and `auto_resolve_single_action == true`, the harness resolves the single legal choice internally and logs `auto_resolved: true` in `ReplayCommand` for full replay fidelity.

---

## 4. Safety, Memory & Concurrency Invariants

1. **Pin Exact Core Version (`v11.0+`):** `edo9300/ygopro-core` introduced 64-bit race/announce opcodes and Xoshiro256 `seed[4]` in v10, and pointer-arg `ocgapi.h` signatures + Lua 5.4.7 in v11. Never mix legacy Fluorohydride packet parsers or unpinned commits.
2. **Immediate `memcpy` on Engine Buffers:** Immediately copy bytes returned by `OCG_DuelGetMessage`, `OCG_DuelQuery`, `OCG_DuelQueryLocation`, and `OCG_DuelQueryField` into host-owned `std::vector<uint8_t>` buffers before invoking any subsequent `OCG_*` call.
3. **Thread Safety & Fork Safety:**
   - Independent `OCG_Duel` instances can run in parallel across threads **only if** host `cardReader`, `scriptReader`, and `logHandler` callbacks access read-only or synchronized shared data.
   - Never access the same `OCG_Duel` concurrently from two threads without a mutex.
   - **Never call `fork()`** after creating duels or worker threads; Python parallelism MUST use `multiprocessing.get_context("spawn")`.
4. **RAII & Callback Cleanup:** Wrap `OCG_Duel` in a non-copyable C++ RAII class calling `OCG_DestroyDuel` in its destructor, and free any dynamically allocated `OCG_CardData` fields (e.g., setcode arrays) in `OCG_DataReaderDone`.
5. **Infinite Loop & `MSG_RETRY` Protection:**
   - Malformed Lua scripts or legal infinite trigger loops can stall `OCG_DuelProcess` synchronously.
   - Enforce host-side limits from `core/configs/goat_2005_04.yaml`:
     - `max_turns: 100` -> terminates with `DuelResultReason.TURN_LIMIT`.
     - `max_steps_per_turn: 200` -> terminates with `DuelResultReason.STEP_LIMIT`.
     - `max_same_chain_repeat: 16` -> terminates with `DuelResultReason.LOOP_GUARD`.
   - Use process-level watchdogs during fuzzing/smoke testing, and abort immediately on `MSG_RETRY` (`1`) with `DuelResultReason.ENGINE_ERROR`.
