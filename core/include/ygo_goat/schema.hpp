#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <map>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace ygo_goat::schema {

inline constexpr std::string_view SCHEMA_VERSION = "0.1.0";
inline constexpr std::string_view DEFAULT_FORMAT_ID = "goat_2005_04";
inline constexpr std::size_t MONSTER_ZONE_COUNT = 5;
inline constexpr std::size_t SPELL_TRAP_ZONE_COUNT = 5;

// Reference composite bitmask for ProjectIgnis DUEL_MODE_GOAT (17 flags).
// Phase 0-B C++ engine bindings MUST construct this symbolically from the
// pinned edo9300/ygopro-core ocgapi_constants.h headers at build time.
inline constexpr uint64_t DUEL_MODE_GOAT_EXPECTED_FLAGS = 0x7F80D072CULL;

enum class ViewMode : uint8_t {
    PLAYER = 0,
    GOD = 1,
};

enum class Phase : uint8_t {
    DP = 0,
    SP = 1,
    M1 = 2,
    BP_START = 3,
    BP_STEP = 4,
    BP_DAMAGE = 5,
    BP_DAMAGE_CAL = 6,
    BP_END = 7,
    M2 = 8,
    EP = 9,
};

enum class Location : uint8_t {
    DECK = 0,
    HAND = 1,
    MONSTER_ZONE = 2,
    SPELL_TRAP_ZONE = 3,
    FIELD_ZONE = 4,
    GRAVEYARD = 5,
    BANISHED = 6,
    FUSION_DECK = 7,
    UNKNOWN = 8,
};

enum class Position : uint8_t {
    NONE = 0,
    FACEUP_ATTACK = 1,
    FACEDOWN_ATTACK = 2,
    FACEUP_DEFENSE = 3,
    FACEDOWN_DEFENSE = 4,
};

enum class PromptType : uint8_t {
    IDLE_CMD = 0,
    BATTLE_CMD = 1,
    SELECT_CHAIN = 2,
    SELECT_CARD = 3,
    SELECT_TRIBUTE = 4,
    SELECT_SUM = 5,
    SELECT_UNSELECT_CARD = 6,
    SELECT_PLACE = 7,
    SELECT_DISFIELD = 8,
    SELECT_POSITION = 9,
    SELECT_EFFECT_YN = 10,
    SELECT_YES_NO = 11,
    SELECT_OPTION = 12,
    SORT_CHAIN = 13,
    SORT_CARD = 14,
    SELECT_COUNTER = 15,
    ANNOUNCE_RACE = 16,
    ANNOUNCE_ATTRIB = 17,
    ANNOUNCE_CARD = 18,
    ANNOUNCE_NUMBER = 19,
    ROCK_PAPER_SCISSORS = 20,
    NONE = 21,
};

enum class ActionKind : uint8_t {
    SUMMON = 0,
    SET_MONSTER = 1,
    SPECIAL_SUMMON = 2,
    REPOSITION = 3,
    SET_SPELL_TRAP = 4,
    ACTIVATE_EFFECT = 5,
    ATTACK = 6,
    DIRECT_ATTACK = 7,
    CHANGE_PHASE = 8,
    PASS_CHAIN = 9,
    CHAIN_ACTIVATE = 10,
    SELECT_CARD = 11,
    UNSELECT_CARD = 12,
    FINISH_SELECTION = 13,
    CANCEL_SELECTION = 14,
    SELECT_YES = 15,
    SELECT_NO = 16,
    SELECT_OPTION = 17,
    SELECT_POSITION = 18,
    SELECT_ZONE = 19,
    SELECT_ATTRIBUTE = 20,
    SELECT_RACE = 21,
    SELECT_NUMBER = 22,
    SELECT_CARD_NAME = 23,
    RPS_ROCK = 24,
    RPS_PAPER = 25,
    RPS_SCISSORS = 26,
};

enum class DuelResultReason : uint8_t {
    LP_ZERO = 0,
    DECK_OUT = 1,
    EXODIA = 2,
    DRAW_SIMULTANEOUS = 3,
    TURN_LIMIT = 4,
    STEP_LIMIT = 5,
    LOOP_GUARD = 6,
    ENGINE_ERROR = 7,
    IN_PROGRESS = 8,
};

inline constexpr std::string_view to_string(ViewMode v) noexcept {
    switch (v) {
        case ViewMode::PLAYER: return "player";
        case ViewMode::GOD: return "god";
    }
    return "player";
}

inline constexpr std::string_view to_string(Phase v) noexcept {
    switch (v) {
        case Phase::DP: return "DP";
        case Phase::SP: return "SP";
        case Phase::M1: return "M1";
        case Phase::BP_START: return "BP_START";
        case Phase::BP_STEP: return "BP_STEP";
        case Phase::BP_DAMAGE: return "BP_DAMAGE";
        case Phase::BP_DAMAGE_CAL: return "BP_DAMAGE_CAL";
        case Phase::BP_END: return "BP_END";
        case Phase::M2: return "M2";
        case Phase::EP: return "EP";
    }
    return "DP";
}

inline constexpr std::string_view to_string(Location v) noexcept {
    switch (v) {
        case Location::DECK: return "DECK";
        case Location::HAND: return "HAND";
        case Location::MONSTER_ZONE: return "MONSTER_ZONE";
        case Location::SPELL_TRAP_ZONE: return "SPELL_TRAP_ZONE";
        case Location::FIELD_ZONE: return "FIELD_ZONE";
        case Location::GRAVEYARD: return "GRAVEYARD";
        case Location::BANISHED: return "BANISHED";
        case Location::FUSION_DECK: return "FUSION_DECK";
        case Location::UNKNOWN: return "UNKNOWN";
    }
    return "UNKNOWN";
}

inline constexpr std::string_view to_string(Position v) noexcept {
    switch (v) {
        case Position::NONE: return "NONE";
        case Position::FACEUP_ATTACK: return "FACEUP_ATTACK";
        case Position::FACEDOWN_ATTACK: return "FACEDOWN_ATTACK";
        case Position::FACEUP_DEFENSE: return "FACEUP_DEFENSE";
        case Position::FACEDOWN_DEFENSE: return "FACEDOWN_DEFENSE";
    }
    return "NONE";
}

inline constexpr std::string_view to_string(PromptType v) noexcept {
    switch (v) {
        case PromptType::IDLE_CMD: return "IDLE_CMD";
        case PromptType::BATTLE_CMD: return "BATTLE_CMD";
        case PromptType::SELECT_CHAIN: return "SELECT_CHAIN";
        case PromptType::SELECT_CARD: return "SELECT_CARD";
        case PromptType::SELECT_TRIBUTE: return "SELECT_TRIBUTE";
        case PromptType::SELECT_SUM: return "SELECT_SUM";
        case PromptType::SELECT_UNSELECT_CARD: return "SELECT_UNSELECT_CARD";
        case PromptType::SELECT_PLACE: return "SELECT_PLACE";
        case PromptType::SELECT_DISFIELD: return "SELECT_DISFIELD";
        case PromptType::SELECT_POSITION: return "SELECT_POSITION";
        case PromptType::SELECT_EFFECT_YN: return "SELECT_EFFECT_YN";
        case PromptType::SELECT_YES_NO: return "SELECT_YES_NO";
        case PromptType::SELECT_OPTION: return "SELECT_OPTION";
        case PromptType::SORT_CHAIN: return "SORT_CHAIN";
        case PromptType::SORT_CARD: return "SORT_CARD";
        case PromptType::SELECT_COUNTER: return "SELECT_COUNTER";
        case PromptType::ANNOUNCE_RACE: return "ANNOUNCE_RACE";
        case PromptType::ANNOUNCE_ATTRIB: return "ANNOUNCE_ATTRIB";
        case PromptType::ANNOUNCE_CARD: return "ANNOUNCE_CARD";
        case PromptType::ANNOUNCE_NUMBER: return "ANNOUNCE_NUMBER";
        case PromptType::ROCK_PAPER_SCISSORS: return "ROCK_PAPER_SCISSORS";
        case PromptType::NONE: return "NONE";
    }
    return "NONE";
}

inline constexpr std::string_view to_string(ActionKind v) noexcept {
    switch (v) {
        case ActionKind::SUMMON: return "SUMMON";
        case ActionKind::SET_MONSTER: return "SET_MONSTER";
        case ActionKind::SPECIAL_SUMMON: return "SPECIAL_SUMMON";
        case ActionKind::REPOSITION: return "REPOSITION";
        case ActionKind::SET_SPELL_TRAP: return "SET_SPELL_TRAP";
        case ActionKind::ACTIVATE_EFFECT: return "ACTIVATE_EFFECT";
        case ActionKind::ATTACK: return "ATTACK";
        case ActionKind::DIRECT_ATTACK: return "DIRECT_ATTACK";
        case ActionKind::CHANGE_PHASE: return "CHANGE_PHASE";
        case ActionKind::PASS_CHAIN: return "PASS_CHAIN";
        case ActionKind::CHAIN_ACTIVATE: return "CHAIN_ACTIVATE";
        case ActionKind::SELECT_CARD: return "SELECT_CARD";
        case ActionKind::UNSELECT_CARD: return "UNSELECT_CARD";
        case ActionKind::FINISH_SELECTION: return "FINISH_SELECTION";
        case ActionKind::CANCEL_SELECTION: return "CANCEL_SELECTION";
        case ActionKind::SELECT_YES: return "SELECT_YES";
        case ActionKind::SELECT_NO: return "SELECT_NO";
        case ActionKind::SELECT_OPTION: return "SELECT_OPTION";
        case ActionKind::SELECT_POSITION: return "SELECT_POSITION";
        case ActionKind::SELECT_ZONE: return "SELECT_ZONE";
        case ActionKind::SELECT_ATTRIBUTE: return "SELECT_ATTRIBUTE";
        case ActionKind::SELECT_RACE: return "SELECT_RACE";
        case ActionKind::SELECT_NUMBER: return "SELECT_NUMBER";
        case ActionKind::SELECT_CARD_NAME: return "SELECT_CARD_NAME";
        case ActionKind::RPS_ROCK: return "RPS_ROCK";
        case ActionKind::RPS_PAPER: return "RPS_PAPER";
        case ActionKind::RPS_SCISSORS: return "RPS_SCISSORS";
    }
    return "PASS_CHAIN";
}

inline constexpr std::string_view to_string(DuelResultReason v) noexcept {
    switch (v) {
        case DuelResultReason::LP_ZERO: return "LP_ZERO";
        case DuelResultReason::DECK_OUT: return "DECK_OUT";
        case DuelResultReason::EXODIA: return "EXODIA";
        case DuelResultReason::DRAW_SIMULTANEOUS: return "DRAW_SIMULTANEOUS";
        case DuelResultReason::TURN_LIMIT: return "TURN_LIMIT";
        case DuelResultReason::STEP_LIMIT: return "STEP_LIMIT";
        case DuelResultReason::LOOP_GUARD: return "LOOP_GUARD";
        case DuelResultReason::ENGINE_ERROR: return "ENGINE_ERROR";
        case DuelResultReason::IN_PROGRESS: return "IN_PROGRESS";
    }
    return "IN_PROGRESS";
}

struct CardInstance {
    int32_t instance_id = 0;
    uint32_t card_id = 0;            // Canonical GOAT ID; 0 if hidden in PlayerView
    uint32_t official_passcode = 0;  // Official Konami passcode; 0 if hidden in PlayerView
    uint8_t controller = 0;
    uint8_t owner = 0;
    Location location = Location::UNKNOWN;
    int32_t sequence = -1;
    Position position = Position::NONE;
    bool is_public = false;
    bool is_token = false;
    int32_t atk = 0;
    int32_t defense = 0;
    int32_t level = 0;
    uint32_t attribute = 0;
    uint64_t race = 0;  // 64-bit RACE_* bitmask in edo9300/ygopro-core v10+
    uint32_t card_type = 0;
    std::map<std::string, int32_t> counters{};
    std::optional<int32_t> equip_target_id = std::nullopt;
    int32_t turn_set_or_summoned = 0;
    bool attacked_this_turn = false;
    bool can_change_position = false;
    bool effect_negated = false;
};

struct PlayerBoardState {
    int32_t lp = 8000;
    int32_t deck_count = 0;
    int32_t fusion_deck_count = 0;
    int32_t hand_count = 0;
    bool has_priority = false;
    std::array<std::optional<CardInstance>, MONSTER_ZONE_COUNT> monster_zones{};
    std::array<std::optional<CardInstance>, SPELL_TRAP_ZONE_COUNT> spell_trap_zones{};
    std::optional<CardInstance> field_zone = std::nullopt;
    std::vector<CardInstance> hand{};
    std::vector<CardInstance> graveyard{};
    std::vector<CardInstance> banished{};
    std::vector<CardInstance> fusion_deck{};
    std::vector<CardInstance> deck{};
};

struct ChainLink {
    int32_t chain_index = 1;
    uint8_t triggering_player = 0;
    std::optional<int32_t> instance_id = std::nullopt;
    uint32_t card_id = 0;
    uint32_t official_passcode = 0;
    uint64_t effect_desc_id = 0;
    Location location = Location::UNKNOWN;
    int32_t sequence = -1;
    std::vector<int32_t> target_instance_ids{};
    bool negated = false;
};

struct RevealedCard {
    uint32_t card_id = 0;
    uint32_t official_passcode = 0;
    int32_t revealed_turn = 0;
    std::string reason{};
};

struct DuelEvent {
    std::string event_type{};
    int32_t turn_count = 0;
    Phase phase = Phase::DP;
    uint8_t player = 0;
    uint32_t card_id = 0;
    std::optional<int32_t> instance_id = std::nullopt;
    Location from_location = Location::UNKNOWN;
    Location to_location = Location::UNKNOWN;
    int32_t value = 0;
};

struct PromptContext {
    PromptType prompt_type = PromptType::NONE;
    uint8_t acting_player = 0;
    uint32_t reason_card_id = 0;
    uint64_t reason_desc_id = 0;
    int32_t substep_index = 0;
    int32_t min_select = 0;
    int32_t max_select = 0;
    std::vector<int32_t> selected_instance_ids{};
    bool can_finish = false;
    bool can_cancel = false;
};

struct PlayerState {
    std::string schema_version{SCHEMA_VERSION};
    ViewMode view_mode = ViewMode::PLAYER;
    std::string duel_id{};
    int32_t step_index = 0;
    uint8_t perspective_player = 0;
    uint8_t turn_player = 0;
    int32_t turn_count = 1;
    Phase phase = Phase::DP;
    bool is_first_turn = true;
    uint8_t normal_summon_remaining = 1;
    PlayerBoardState self_state{};
    PlayerBoardState opponent_state{};
    std::vector<ChainLink> chain_stack{};
    std::vector<uint32_t> used_opt_card_ids{};
    std::vector<RevealedCard> known_opponent_hand{};
    int32_t unknown_hand_count = 0;
    std::vector<DuelEvent> recent_events{};
    std::optional<PromptContext> prompt = std::nullopt;
};

struct LegalAction {
    int32_t action_index = 0;
    ActionKind kind = ActionKind::PASS_CHAIN;
    std::optional<int32_t> source_instance_id = std::nullopt;
    uint32_t source_card_id = 0;
    Location source_location = Location::UNKNOWN;
    int32_t source_sequence = -1;
    std::optional<int32_t> target_instance_id = std::nullopt;
    std::optional<int32_t> target_zone = std::nullopt;
    uint64_t effect_desc_id = 0;
    Position position_value = Position::NONE;
    std::optional<Phase> phase_target = std::nullopt;
    uint64_t announce_value = 0;
    uint64_t engine_raw_code = 0;
};

struct DeckList {
    std::string name{};
    std::string format_id{DEFAULT_FORMAT_ID};
    std::vector<uint32_t> main_deck{};
    std::vector<uint32_t> fusion_deck{};
    std::vector<uint32_t> side_deck{};
    std::optional<std::map<std::string, std::vector<uint32_t>>> source_ydk_passcodes = std::nullopt;
};

struct ReplayCommand {
    int32_t step_index = 0;
    uint8_t player = 0;
    int32_t action_index = 0;
    PromptType prompt_type = PromptType::NONE;
    bool auto_resolved = false;
    std::string state_hash{};
};

struct DuelResult {
    std::optional<uint8_t> winner = std::nullopt;
    DuelResultReason reason = DuelResultReason::IN_PROGRESS;
    int32_t total_turns = 0;
    int32_t total_agent_steps = 0;
    std::array<int32_t, 2> final_lp{8000, 8000};
};

struct Replay {
    std::string schema_version{SCHEMA_VERSION};
    std::string duel_format{DEFAULT_FORMAT_ID};
    std::string core_commit_sha{};
    std::string assets_manifest_hash{};
    std::string duel_flags_hex{"0x7f80d072c"};
    std::array<uint64_t, 4> rng_seed{0, 0, 0, 0};
    std::array<DeckList, 2> decks{};
    uint8_t starting_player = 0;
    std::vector<ReplayCommand> commands{};
    DuelResult result{};
};

struct EmbeddingIndex {
    std::string schema_version{SCHEMA_VERSION};
    std::string format_id{DEFAULT_FORMAT_ID};
    std::string model_name{};
    std::string model_revision{};
    int32_t embedding_dim = 0;
    std::string dtype{"float32"};
    std::string file_path{};
    std::vector<uint32_t> card_ids{};
    std::string sha256{};
};

}  // namespace ygo_goat::schema
