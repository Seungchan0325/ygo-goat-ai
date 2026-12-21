#pragma once

#include <array>
#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

#include "asset_store.hpp"
#include "common.h"
#include "ocgapi.h"
#include "ygo_goat/schema.hpp"

namespace ygo_goat::core {

// Symbolic 17-flag DUEL_MODE_GOAT binding verified against pinned common.h & schema.hpp
inline constexpr uint64_t DUEL_MODE_MR1_SYMBOLIC =
    static_cast<uint64_t>(DUEL_OCG_OBSOLETE_IGNITION) |
    static_cast<uint64_t>(DUEL_1ST_TURN_DRAW) |
    static_cast<uint64_t>(DUEL_1_FACEUP_FIELD) |
    static_cast<uint64_t>(DUEL_SPSUMMON_ONCE_OLD_NEGATE) |
    static_cast<uint64_t>(DUEL_RETURN_TO_DECK_TRIGGERS) |
    static_cast<uint64_t>(DUEL_CANNOT_SUMMON_OATH_OLD);

inline constexpr uint64_t DUEL_MODE_GOAT_SYMBOLIC =
    DUEL_MODE_MR1_SYMBOLIC |
    static_cast<uint64_t>(DUEL_TCG_FAST_EFFECT_IGNITION) |
    static_cast<uint64_t>(DUEL_USE_TRAPS_IN_NEW_CHAIN) |
    static_cast<uint64_t>(DUEL_6_STEP_BATLLE_STEP) |
    static_cast<uint64_t>(DUEL_TRIGGER_WHEN_PRIVATE_KNOWLEDGE) |
    static_cast<uint64_t>(DUEL_EQUIP_NOT_SENT_IF_MISSING_TARGET) |
    static_cast<uint64_t>(DUEL_0_ATK_DESTROYED) |
    static_cast<uint64_t>(DUEL_STORE_ATTACK_REPLAYS) |
    static_cast<uint64_t>(DUEL_SINGLE_CHAIN_IN_DAMAGE_SUBSTEP) |
    static_cast<uint64_t>(DUEL_CAN_REPOS_IF_NON_SUMPLAYER) |
    static_cast<uint64_t>(DUEL_TCG_SEGOC_NONPUBLIC) |
    static_cast<uint64_t>(DUEL_TCG_SEGOC_FIRSTTRIGGER);

static_assert(
    DUEL_MODE_GOAT_SYMBOLIC == ygo_goat::schema::DUEL_MODE_GOAT_EXPECTED_FLAGS,
    "Symbolic DUEL_MODE_GOAT bitmask must equal 0x7F80D072CULL");
static_assert(
    DUEL_MODE_GOAT_SYMBOLIC == static_cast<uint64_t>(DUEL_MODE_GOAT),
    "Symbolic DUEL_MODE_GOAT must match pinned ygopro-core common.h DUEL_MODE_GOAT");
static_assert(
    (DUEL_MODE_GOAT_SYMBOLIC &
     (static_cast<uint64_t>(DUEL_PZONE) | static_cast<uint64_t>(DUEL_SEPARATE_PZONE) |
      static_cast<uint64_t>(DUEL_EMZONE) | static_cast<uint64_t>(DUEL_NO_HAND_LIMIT))) == 0,
    "Disabled modern/Rush flags must remain 0 in GOAT mode");

struct HarnessConfig {
    uint32_t starting_lp = 8000;
    uint32_t starting_hand = 5;
    uint32_t draw_count = 1;
    bool enable_unsafe_lua_libraries = false;
    bool auto_resolve_single_action = true;
    int32_t max_turns = 100;
    int32_t max_steps_per_turn = 200;
    int32_t max_same_chain_repeat = 16;
    bool shuffle_decks = true;
};

struct StepOutcome {
    bool done = false;
    std::optional<ygo_goat::schema::DuelResult> result = std::nullopt;
    std::optional<uint8_t> acting_player = std::nullopt;
    int32_t step_index = 0;
    int32_t auto_resolved_steps = 0;
};

struct RawCardChoice {
    uint32_t code = 0;
    uint8_t eng_con = 0;
    uint8_t eng_loc = 0;
    uint32_t eng_seq = 0;
    uint32_t eng_pos = 0;
    uint32_t param = 0;  // release_param / sum_param / counter_count / direct_attackable
    uint64_t desc = 0;
    uint8_t client_mode = 0;
    std::optional<int32_t> instance_id = std::nullopt;
};

struct PendingPrompt {
    ygo_goat::schema::PromptType type = ygo_goat::schema::PromptType::NONE;
    uint8_t eng_player = 0;
    uint32_t reason_card_id = 0;
    uint64_t reason_desc_id = 0;

    // Multi-pick / atomic substep state
    int32_t substep_index = 0;
    bool cancelable = false;
    bool finishable = false;
    uint32_t min_select = 0;
    uint32_t max_select = 0;
    uint32_t sum_target = 0;       // MSG_SELECT_SUM acc
    uint8_t sum_mode = 0;          // 0 = exact (max > 0), 1 = at least (max == 0)
    uint32_t place_flag = 0;       // MSG_SELECT_PLACE / DISFIELD disabled bitmask
    uint8_t place_count = 0;       // Remaining/total places
    uint8_t pos_mask = 0;          // MSG_SELECT_POSITION allowed bits
    uint64_t announce_mask = 0;    // MSG_ANNOUNCE_RACE / ATTRIB available bits
    uint8_t announce_count = 0;    // Number of bits to pick
    uint16_t counter_type = 0;     // MSG_SELECT_COUNTER
    uint16_t counter_total = 0;    // MSG_SELECT_COUNTER total to allocate

    // Candidates
    std::vector<RawCardChoice> candidates;
    std::vector<RawCardChoice> must_candidates;    // MSG_SELECT_SUM must-select
    std::vector<RawCardChoice> unselect_candidates;  // MSG_SELECT_UNSELECT_CARD
    std::vector<uint64_t> options;                 // SELECT_OPTION / ANNOUNCE_NUMBER / ANNOUNCE_CARD opcodes

    // Accumulated atomic selections
    std::vector<uint32_t> selected_indices;  // Indices into `candidates`
    std::vector<std::array<uint8_t, 3>> selected_places;  // (eng_player, loc, seq)
    std::vector<uint16_t> counter_allocs;
    uint64_t selected_bits = 0;

    // Idle / Battle command flat payload
    std::vector<RawCardChoice> idle_summon;
    std::vector<RawCardChoice> idle_spsummon;
    std::vector<RawCardChoice> idle_repos;
    std::vector<RawCardChoice> idle_mset;
    std::vector<RawCardChoice> idle_sset;
    std::vector<RawCardChoice> idle_activate;
    std::vector<RawCardChoice> battle_attack;
    bool to_bp = false;
    bool to_m2 = false;
    bool to_ep = false;
    bool forced_chain = false;
};

struct KnownHandEntry {
    int32_t instance_id = 0;
    uint32_t card_id = 0;
    uint32_t official_passcode = 0;
    int32_t revealed_turn = 0;
    std::string reason;
};

class DuelHarnessImpl {
public:
    DuelHarnessImpl(std::shared_ptr<AssetStore> assets, HarnessConfig config = {});
    ~DuelHarnessImpl();

    DuelHarnessImpl(const DuelHarnessImpl&) = delete;
    DuelHarnessImpl& operator=(const DuelHarnessImpl&) = delete;

    StepOutcome reset(
        const std::array<ygo_goat::schema::DeckList, 2>& decks,
        const std::array<uint64_t, 4>& rng_seed,
        uint8_t starting_player = 0);

    StepOutcome step(int32_t action_index);

    [[nodiscard]] ygo_goat::schema::PlayerState get_player_state(uint8_t perspective_player) const;

    [[nodiscard]] ygo_goat::schema::PlayerState get_god_state() const;

    [[nodiscard]] std::vector<ygo_goat::schema::LegalAction> get_legal_actions() const;

    [[nodiscard]] ygo_goat::schema::Replay export_replay() const;

    StepOutcome restore_snapshot(
        const ygo_goat::schema::Replay& replay,
        std::optional<int32_t> up_to_step = std::nullopt);

    [[nodiscard]] const std::vector<std::string>& engine_logs() const noexcept {
        return engine_logs_;
    }

    [[nodiscard]] static std::pair<int, int> ocg_version() noexcept;
    [[nodiscard]] static uint64_t duel_mode_goat_flags() noexcept {
        return DUEL_MODE_GOAT_SYMBOLIC;
    }

private:
    struct DuelDeleter {
        void operator()(OCG_Duel d) const noexcept {
            if (d != nullptr) {
                OCG_DestroyDuel(d);
            }
        }
    };

    static void ocg_log_handler(void* payload, const char* msg, int type) noexcept;

    [[nodiscard]] uint8_t to_eng_player(uint8_t ext) const noexcept {
        return static_cast<uint8_t>(ext ^ starting_player_);
    }
    [[nodiscard]] uint8_t to_ext_player(uint8_t eng) const noexcept {
        return static_cast<uint8_t>(eng ^ starting_player_);
    }

    // Core processing loop & message framing
    StepOutcome drive_until_decision();
    void process_message_buffer(const std::vector<uint8_t>& buf);
    void handle_single_message(uint8_t msg_type, const uint8_t* data, std::size_t len);

    // Prompt & action generation
    void rebuild_legal_actions();
    void apply_atomic_action(int32_t action_index, bool auto_resolved);
    void send_response_bytes(const void* buf, uint32_t len);
    void send_response_i32(int32_t val);
    void send_response_card_indices(const std::vector<uint32_t>& indices);

    // State query & conversion
    struct QueriedCard {
        bool present = false;
        uint32_t code = 0;
        uint32_t alias = 0;
        uint32_t position = 0;
        uint32_t type = 0;
        uint32_t level = 0;
        uint32_t attribute = 0;
        uint64_t race = 0;
        int32_t attack = 0;
        int32_t defense = 0;
        uint8_t owner = 0;
        uint32_t status = 0;
        bool is_public = false;
        bool has_equip_target = false;
        uint8_t equip_con = 0;
        uint8_t equip_loc = 0;
        uint32_t equip_seq = 0;
        std::map<std::string, int32_t> counters;
    };

    [[nodiscard]] std::vector<QueriedCard> query_location_cards(
        uint8_t eng_player, uint32_t loc) const;
    [[nodiscard]] ygo_goat::schema::PlayerState build_state(
        ygo_goat::schema::ViewMode mode, uint8_t perspective_ext) const;
    [[nodiscard]] ygo_goat::schema::CardInstance make_card_instance(
        const QueriedCard& qc,
        int32_t instance_id,
        uint8_t eng_con,
        ygo_goat::schema::Location schema_loc,
        int32_t sequence,
        bool redact) const;

    // Zone instance_id tracking
    int32_t alloc_instance_id() noexcept { return next_instance_id_++; }
    [[nodiscard]] std::optional<int32_t> lookup_instance_id(
        uint8_t eng_con, uint8_t eng_loc, uint32_t eng_seq) const noexcept;
    void on_card_moved(
        uint32_t code,
        uint8_t prev_con,
        uint8_t prev_loc,
        uint32_t prev_seq,
        uint32_t prev_pos,
        uint8_t cur_con,
        uint8_t cur_loc,
        uint32_t cur_seq,
        uint32_t cur_pos);
    void on_cards_swapped(
        uint8_t con1, uint8_t loc1, uint32_t seq1,
        uint8_t con2, uint8_t loc2, uint32_t seq2);
    void record_known_hand_card(
        uint8_t eng_owner,
        int32_t instance_id,
        uint32_t goat_code,
        const std::string& reason);
    void remove_known_hand_card(uint8_t eng_owner, int32_t instance_id);
    void sync_zone_sizes_from_engine();
    void push_event(ygo_goat::schema::DuelEvent ev);

    // Hashing & termination helpers
    [[nodiscard]] std::string compute_state_hash() const;
    void finish_duel(std::optional<uint8_t> ext_winner, ygo_goat::schema::DuelResultReason reason);

    // Sum / Announce helpers
    [[nodiscard]] bool can_complete_sum(
        const std::vector<uint32_t>& selected, std::size_t extra_candidate) const;
    [[nodiscard]] bool is_valid_sum(const std::vector<uint32_t>& selected) const;
    [[nodiscard]] bool eval_announce_card_opcodes(
        const CardRecord& rec, const std::vector<uint64_t>& opcodes) const;

    std::shared_ptr<AssetStore> assets_;
    HarnessConfig config_;
    std::unique_ptr<void, DuelDeleter> duel_;

    // Duel metadata & replay log
    std::string duel_id_;
    uint8_t starting_player_ = 0;
    std::array<uint64_t, 4> rng_seed_{0, 0, 0, 0};
    std::array<ygo_goat::schema::DeckList, 2> original_decks_{};
    std::vector<ygo_goat::schema::ReplayCommand> replay_commands_;
    std::vector<std::string> engine_logs_;

    // Live duel state (indexed by engine team 0/1 unless noted)
    bool active_ = false;
    bool done_ = false;
    ygo_goat::schema::DuelResult result_{};
    int32_t step_index_ = 0;
    int32_t agent_steps_ = 0;
    int32_t turn_count_ = 0;
    int32_t steps_in_current_turn_ = 0;
    uint8_t eng_turn_player_ = 0;
    ygo_goat::schema::Phase phase_ = ygo_goat::schema::Phase::DP;
    std::array<int32_t, 2> eng_lp_{8000, 8000};
    uint8_t normal_summon_remaining_ = 1;

    // Chain & HOPT tracking
    std::vector<ygo_goat::schema::ChainLink> chain_stack_;
    std::vector<uint32_t> used_opt_card_ids_;
    uint64_t last_chain_sig_ = 0;
    int32_t same_chain_repeat_count_ = 0;

    // Zone instance_id tables (indexed by engine player 0/1)
    int32_t next_instance_id_ = 1;
    std::array<std::vector<int32_t>, 2> deck_ids_;
    std::array<std::vector<int32_t>, 2> hand_ids_;
    std::array<std::vector<int32_t>, 2> grave_ids_;
    std::array<std::vector<int32_t>, 2> banished_ids_;
    std::array<std::vector<int32_t>, 2> extra_ids_;
    std::array<std::array<int32_t, 7>, 2> mzone_ids_{};
    std::array<std::array<int32_t, 8>, 2> szone_ids_{};

    // Per-instance metadata
    std::unordered_map<int32_t, int32_t> instance_turn_entered_field_;
    std::unordered_set<int32_t> attacked_instances_this_turn_;
    std::unordered_set<int32_t> repositionable_instances_;

    // Known opponent hand tracking: known_hand_[eng_holder] = cards revealed to (1 - eng_holder)
    std::array<std::vector<KnownHandEntry>, 2> known_hand_;

    // Recent events ring buffer (bounded to last 32 events)
    static constexpr std::size_t MAX_RECENT_EVENTS = 32;
    std::vector<ygo_goat::schema::DuelEvent> recent_events_;

    // Active prompt & cached contiguous 0..K-1 legal actions
    std::optional<PendingPrompt> pending_prompt_;
    std::optional<ygo_goat::schema::PromptContext> prompt_context_;
    std::vector<ygo_goat::schema::LegalAction> legal_actions_;
};

}  // namespace ygo_goat::core
