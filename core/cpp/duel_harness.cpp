#include "duel_harness.hpp"

#include <algorithm>
#include <cstdio>
#include <cstring>
#include <iomanip>
#include <sstream>
#include <stack>
#include <stdexcept>
#include <utility>

#include "RNG/Xoshiro256.hpp"

namespace ygo_goat::core {

namespace {

using namespace ygo_goat::schema;

struct LocInfoWire {
    uint8_t con = 0;
    uint8_t loc = 0;
    uint32_t seq = 0;
    uint32_t pos = 0;
};

class ByteReader {
public:
    ByteReader(const uint8_t* ptr, std::size_t len) noexcept : ptr_(ptr), end_(ptr + len) {}

    [[nodiscard]] std::size_t remaining() const noexcept {
        return static_cast<std::size_t>(end_ - ptr_);
    }

    template <typename T>
    bool read(T& out) noexcept {
        if (remaining() < sizeof(T)) {
            return false;
        }
        std::memcpy(&out, ptr_, sizeof(T));
        ptr_ += sizeof(T);
        return true;
    }

    bool read_loc_info(LocInfoWire& out) noexcept {
        return read(out.con) && read(out.loc) && read(out.seq) && read(out.pos);
    }

    bool skip(std::size_t n) noexcept {
        if (remaining() < n) {
            ptr_ = end_;
            return false;
        }
        ptr_ += n;
        return true;
    }

private:
    const uint8_t* ptr_;
    const uint8_t* end_;
};

Phase engine_phase_to_schema(uint16_t p) noexcept {
    switch (p) {
        case PHASE_DRAW: return Phase::DP;
        case PHASE_STANDBY: return Phase::SP;
        case PHASE_MAIN1: return Phase::M1;
        case PHASE_BATTLE_START: return Phase::BP_START;
        case PHASE_BATTLE_STEP: return Phase::BP_STEP;
        case PHASE_DAMAGE: return Phase::BP_DAMAGE;
        case PHASE_DAMAGE_CAL: return Phase::BP_DAMAGE_CAL;
        case PHASE_BATTLE: return Phase::BP_END;
        case PHASE_MAIN2: return Phase::M2;
        case PHASE_END: return Phase::EP;
        default: return Phase::DP;
    }
}

Location engine_loc_to_schema(uint8_t loc, uint32_t seq) noexcept {
    if (loc & LOCATION_FZONE) {
        return Location::FIELD_ZONE;
    }
    switch (loc) {
        case LOCATION_DECK: return Location::DECK;
        case LOCATION_HAND: return Location::HAND;
        case LOCATION_MZONE: return Location::MONSTER_ZONE;
        case LOCATION_SZONE:
            return (seq == 5) ? Location::FIELD_ZONE : Location::SPELL_TRAP_ZONE;
        case LOCATION_GRAVE: return Location::GRAVEYARD;
        case LOCATION_REMOVED: return Location::BANISHED;
        case LOCATION_EXTRA: return Location::FUSION_DECK;
        default: return Location::UNKNOWN;
    }
}

Position engine_pos_to_schema(uint32_t pos) noexcept {
    switch (pos) {
        case POS_FACEUP_ATTACK: return Position::FACEUP_ATTACK;
        case POS_FACEDOWN_ATTACK: return Position::FACEDOWN_ATTACK;
        case POS_FACEUP_DEFENSE: return Position::FACEUP_DEFENSE;
        case POS_FACEDOWN_DEFENSE: return Position::FACEDOWN_DEFENSE;
        default: return Position::NONE;
    }
}

bool is_facedown_pos(Position pos) noexcept {
    return pos == Position::FACEDOWN_ATTACK || pos == Position::FACEDOWN_DEFENSE;
}

bool select_sum_check_exact(
    const std::vector<int32_t>& oparam,
    std::size_t index,
    int32_t acc) noexcept {
    if (acc == 0 || index == oparam.size()) {
        return false;
    }
    const int32_t o1 = oparam[index] & 0xffff;
    const int32_t o2 = oparam[index] >> 16;
    if (index == oparam.size() - 1) {
        return acc == o1 || acc == o2;
    }
    return (acc > o1 && select_sum_check_exact(oparam, index + 1, acc - o1)) ||
           (o2 > 0 && acc > o2 && select_sum_check_exact(oparam, index + 1, acc - o2));
}

void fnv1a_mix(uint64_t& h, uint64_t v) noexcept {
    for (int i = 0; i < 8; ++i) {
        h ^= (v >> (i * 8)) & 0xffu;
        h *= 1099511628211ULL;
    }
}

std::string format_hex64(uint64_t v) {
    char buf[17];
    std::snprintf(buf, sizeof(buf), "%016llx", static_cast<unsigned long long>(v));
    return std::string(buf);
}

std::string format_counter_key(uint16_t ctype) {
    char buf[16];
    std::snprintf(buf, sizeof(buf), "0x%x", static_cast<unsigned int>(ctype));
    return std::string(buf);
}

}  // namespace

DuelHarnessImpl::DuelHarnessImpl(std::shared_ptr<AssetStore> assets, HarnessConfig config)
    : assets_(std::move(assets)), config_(config) {
    if (!assets_) {
        throw std::invalid_argument("DuelHarnessImpl requires a non-null AssetStore");
    }
}

DuelHarnessImpl::~DuelHarnessImpl() = default;

std::pair<int, int> DuelHarnessImpl::ocg_version() noexcept {
    int major = 0;
    int minor = 0;
    OCG_GetVersion(&major, &minor);
    return {major, minor};
}

void DuelHarnessImpl::ocg_log_handler(void* payload, const char* msg, int type) noexcept {
    if (payload == nullptr || msg == nullptr) {
        return;
    }
    try {
        auto* self = static_cast<DuelHarnessImpl*>(payload);
        if (self->engine_logs_.size() < 256) {
            self->engine_logs_.push_back(
                "[" + std::to_string(type) + "] " + std::string(msg));
        }
    } catch (...) {
    }
}

StepOutcome DuelHarnessImpl::reset(
    const std::array<DeckList, 2>& decks,
    const std::array<uint64_t, 4>& rng_seed,
    uint8_t starting_player) {
    if (starting_player > 1) {
        throw std::invalid_argument("starting_player must be 0 or 1");
    }

    // Reset all host state
    duel_.reset();
    original_decks_ = decks;
    rng_seed_ = rng_seed;
    starting_player_ = starting_player;
    replay_commands_.clear();
    engine_logs_.clear();

    active_ = true;
    done_ = false;
    result_ = DuelResult{};
    result_.final_lp = {
        static_cast<int32_t>(config_.starting_lp),
        static_cast<int32_t>(config_.starting_lp),
    };
    step_index_ = 0;
    agent_steps_ = 0;
    turn_count_ = 0;
    steps_in_current_turn_ = 0;
    eng_turn_player_ = 0;
    phase_ = Phase::DP;
    eng_lp_ = {
        static_cast<int32_t>(config_.starting_lp),
        static_cast<int32_t>(config_.starting_lp),
    };
    normal_summon_remaining_ = 1;

    chain_stack_.clear();
    used_opt_card_ids_.clear();
    last_chain_sig_ = 0;
    same_chain_repeat_count_ = 0;

    next_instance_id_ = 1;
    for (int p = 0; p < 2; ++p) {
        deck_ids_[p].clear();
        hand_ids_[p].clear();
        grave_ids_[p].clear();
        banished_ids_[p].clear();
        extra_ids_[p].clear();
        mzone_ids_[p].fill(0);
        szone_ids_[p].fill(0);
        known_hand_[p].clear();
    }
    instance_turn_entered_field_.clear();
    attacked_instances_this_turn_.clear();
    repositionable_instances_.clear();
    recent_events_.clear();
    pending_prompt_.reset();
    prompt_context_.reset();
    legal_actions_.clear();

    // Deterministic duel ID from seed
    uint64_t id_hash = 14695981039346656037ULL;
    for (uint64_t w : rng_seed_) {
        fnv1a_mix(id_hash, w);
    }
    fnv1a_mix(id_hash, starting_player_);
    duel_id_ = "goat-" + format_hex64(id_hash);

    // Create OCG_Duel with pure-C OCG_* API and symbolic 17-flag DUEL_MODE_GOAT
    OCG_DuelOptions opts{};
    for (int i = 0; i < 4; ++i) {
        opts.seed[i] = rng_seed_[i];
    }
    opts.flags = DUEL_MODE_GOAT_SYMBOLIC;
    opts.team1 = OCG_Player{config_.starting_lp, config_.starting_hand, config_.draw_count};
    opts.team2 = OCG_Player{config_.starting_lp, config_.starting_hand, config_.draw_count};
    opts.cardReader = &AssetStore::ocg_card_reader;
    opts.payload1 = const_cast<AssetStore*>(assets_.get());
    opts.scriptReader = &AssetStore::ocg_script_reader;
    opts.payload2 = const_cast<AssetStore*>(assets_.get());
    opts.logHandler = &DuelHarnessImpl::ocg_log_handler;
    opts.payload3 = this;
    opts.cardReaderDone = &AssetStore::ocg_card_reader_done;
    opts.payload4 = const_cast<AssetStore*>(assets_.get());
    opts.enableUnsafeLibraries = config_.enable_unsafe_lua_libraries ? 1 : 0;

    OCG_Duel raw_duel = nullptr;
    const int status = OCG_CreateDuel(&raw_duel, &opts);
    if (status != OCG_DUEL_CREATION_SUCCESS || raw_duel == nullptr) {
        throw std::runtime_error(
            "OCG_CreateDuel failed with status " + std::to_string(status));
    }
    duel_.reset(raw_duel);

    // Bootstrap ProjectIgnis CardScripts runtime (constant.lua + v11.0 compat shim + utility.lua)
    if (!AssetStore::ocg_script_reader(opts.payload2, duel_.get(), "constant.lua")) {
        throw std::runtime_error("Failed to load constant.lua via OCG_LoadScript");
    }
    static constexpr const char* kV11CompatShim = R"lua(
if Duel then
    if not Duel.GetReasonEffect then
        function Duel.GetReasonEffect()
            local cl = Duel.GetCurrentChain and Duel.GetCurrentChain() or 0
            if cl > 0 then
                return Duel.GetChainInfo(cl, CHAININFO_TRIGGERING_EFFECT)
            end
            return nil
        end
    end
    if not Duel.GetReasonPlayer then
        function Duel.GetReasonPlayer()
            local cl = Duel.GetCurrentChain and Duel.GetCurrentChain() or 0
            if cl > 0 then
                return Duel.GetChainInfo(cl, CHAININFO_TRIGGERING_PLAYER)
            end
            return PLAYER_NONE
        end
    end
end
)lua";
    OCG_LoadScript(
        duel_.get(),
        kV11CompatShim,
        static_cast<uint32_t>(std::strlen(kV11CompatShim)),
        "ygo_goat_v11_compat.lua");
    if (!AssetStore::ocg_script_reader(opts.payload2, duel_.get(), "utility.lua")) {
        throw std::runtime_error("Failed to load utility.lua via OCG_LoadScript");
    }

    // Deterministic Xoshiro256StarStar deck shuffle seeded from rng_seed
    std::array<uint64_t, 4> shuffle_seed = rng_seed_;
    shuffle_seed[0] ^= 0x9E3779B97F4A7C15ULL;
    shuffle_seed[3] ^= static_cast<uint64_t>(starting_player_ + 1);
    if ((shuffle_seed[0] | shuffle_seed[1] | shuffle_seed[2] | shuffle_seed[3]) == 0) {
        shuffle_seed[0] = 1;
    }
    RNG::Xoshiro256StarStar deck_rng(shuffle_seed);

    // Populate Main & Fusion Decks for engine teams 0 and 1
    for (uint8_t eng_team = 0; eng_team < 2; ++eng_team) {
        const uint8_t ext_player = to_ext_player(eng_team);
        const DeckList& deck = decks[ext_player];

        std::vector<uint32_t> main_codes;
        main_codes.reserve(deck.main_deck.size());
        for (uint32_t raw_id : deck.main_deck) {
            main_codes.push_back(assets_->to_goat_id(raw_id));
        }
        if (config_.shuffle_decks && main_codes.size() > 1) {
            for (std::size_t i = main_codes.size() - 1; i > 0; --i) {
                const std::size_t j = static_cast<std::size_t>(deck_rng() % (i + 1));
                std::swap(main_codes[i], main_codes[j]);
            }
        }

        for (uint32_t seq = 0; seq < main_codes.size(); ++seq) {
            OCG_NewCardInfo info{};
            info.team = eng_team;
            info.duelist = 0;
            info.code = main_codes[seq];
            info.con = eng_team;
            info.loc = LOCATION_DECK;
            info.seq = seq;
            info.pos = POS_FACEDOWN_DEFENSE;
            OCG_DuelNewCard(duel_.get(), &info);
            deck_ids_[eng_team].push_back(alloc_instance_id());
        }

        for (uint32_t seq = 0; seq < deck.fusion_deck.size(); ++seq) {
            const uint32_t goat_id = assets_->to_goat_id(deck.fusion_deck[seq]);
            OCG_NewCardInfo info{};
            info.team = eng_team;
            info.duelist = 0;
            info.code = goat_id;
            info.con = eng_team;
            info.loc = LOCATION_EXTRA;
            info.seq = seq;
            info.pos = POS_FACEDOWN_DEFENSE;
            OCG_DuelNewCard(duel_.get(), &info);
            extra_ids_[eng_team].push_back(alloc_instance_id());
        }
    }

    OCG_StartDuel(duel_.get());
    return drive_until_decision();
}

StepOutcome DuelHarnessImpl::step(int32_t action_index) {
    if (!active_ || !duel_) {
        throw std::runtime_error("DuelHarness is not initialized; call reset() first");
    }
    if (done_) {
        StepOutcome out;
        out.done = true;
        out.result = result_;
        out.step_index = step_index_;
        return out;
    }
    if (!pending_prompt_.has_value()) {
        throw std::runtime_error("No active prompt to step");
    }
    if (action_index < 0 || static_cast<std::size_t>(action_index) >= legal_actions_.size()) {
        throw std::out_of_range(
            "action_index " + std::to_string(action_index) + " out of range [0, " +
            std::to_string(legal_actions_.size()) + ")");
    }

    ++agent_steps_;
    ++steps_in_current_turn_;
    if (steps_in_current_turn_ > config_.max_steps_per_turn) {
        finish_duel(std::nullopt, DuelResultReason::STEP_LIMIT);
        StepOutcome out;
        out.done = true;
        out.result = result_;
        out.step_index = step_index_;
        return out;
    }

    apply_atomic_action(action_index, false);
    return drive_until_decision();
}

StepOutcome DuelHarnessImpl::drive_until_decision() {
    int32_t auto_resolved_count = 0;

    while (!done_) {
        // If a multi-substep prompt is still open locally, check K==1 auto-resolve
        if (pending_prompt_.has_value()) {
            rebuild_legal_actions();
            if (legal_actions_.empty()) {
                finish_duel(std::nullopt, DuelResultReason::ENGINE_ERROR);
                break;
            }
            if (config_.auto_resolve_single_action && legal_actions_.size() == 1) {
                apply_atomic_action(0, true);
                ++auto_resolved_count;
                if (auto_resolved_count > config_.max_steps_per_turn * 4) {
                    finish_duel(std::nullopt, DuelResultReason::LOOP_GUARD);
                    break;
                }
                continue;
            }
            // Wait for caller decision
            StepOutcome out;
            out.done = false;
            out.acting_player = to_ext_player(pending_prompt_->eng_player);
            out.step_index = step_index_;
            out.auto_resolved_steps = auto_resolved_count;
            return out;
        }

        // Advance ygopro-core until AWAITING or END
        const int proc_status = OCG_DuelProcess(duel_.get());

        // Immediately memcpy message buffer before any subsequent OCG_* call
        uint32_t msg_len = 0;
        void* raw_msg = OCG_DuelGetMessage(duel_.get(), &msg_len);
        std::vector<uint8_t> msg_copy;
        if (raw_msg != nullptr && msg_len > 0) {
            msg_copy.resize(msg_len);
            std::memcpy(msg_copy.data(), raw_msg, msg_len);
        }

        if (!msg_copy.empty()) {
            process_message_buffer(msg_copy);
        }

        if (done_) {
            break;
        }

        if (proc_status == OCG_DUEL_STATUS_END) {
            if (!done_) {
                finish_duel(std::nullopt, DuelResultReason::DRAW_SIMULTANEOUS);
            }
            break;
        }

        if (proc_status == OCG_DUEL_STATUS_AWAITING && !pending_prompt_.has_value()) {
            // Core awaits input but emitted no recognized prompt -> fatal engine error
            finish_duel(std::nullopt, DuelResultReason::ENGINE_ERROR);
            break;
        }
    }

    StepOutcome out;
    out.done = true;
    out.result = result_;
    out.acting_player = std::nullopt;
    out.step_index = step_index_;
    out.auto_resolved_steps = auto_resolved_count;
    return out;
}

void DuelHarnessImpl::process_message_buffer(const std::vector<uint8_t>& buf) {
    // edo9300/ygopro-core v11.0 frames every message as [uint32_t frame_len][uint8_t msg_type][payload...]
    std::size_t offset = 0;
    while (offset + sizeof(uint32_t) <= buf.size() && !done_) {
        uint32_t frame_len = 0;
        std::memcpy(&frame_len, buf.data() + offset, sizeof(uint32_t));
        offset += sizeof(uint32_t);
        if (frame_len == 0 || offset + frame_len > buf.size()) {
            break;
        }
        const uint8_t msg_type = buf[offset];
        const uint8_t* payload = buf.data() + offset + 1;
        const std::size_t payload_len = frame_len - 1;
        handle_single_message(msg_type, payload, payload_len);
        offset += frame_len;
    }
}

void DuelHarnessImpl::handle_single_message(
    uint8_t msg_type, const uint8_t* data, std::size_t len) {
    ByteReader rd(data, len);

    switch (msg_type) {
        case MSG_RETRY: {
            // AGENTS.md invariant: treat MSG_RETRY as a fatal harness error; never retry silently.
            engine_logs_.push_back("[FATAL] Engine emitted MSG_RETRY");
            finish_duel(std::nullopt, DuelResultReason::ENGINE_ERROR);
            return;
        }

        case MSG_WIN: {
            uint8_t winp = PLAYER_NONE;
            uint8_t reason = 0;
            rd.read(winp);
            rd.read(reason);
            std::optional<uint8_t> ext_winner = std::nullopt;
            DuelResultReason schema_reason = DuelResultReason::DRAW_SIMULTANEOUS;
            if (winp == 0 || winp == 1) {
                ext_winner = to_ext_player(winp);
                if (reason == 1) {
                    schema_reason = DuelResultReason::LP_ZERO;
                } else if (reason == 2) {
                    schema_reason = DuelResultReason::DECK_OUT;
                } else if (reason == 0x10) {
                    schema_reason = DuelResultReason::EXODIA;
                } else {
                    schema_reason = DuelResultReason::LP_ZERO;
                }
            } else {
                schema_reason = DuelResultReason::DRAW_SIMULTANEOUS;
            }
            finish_duel(ext_winner, schema_reason);
            return;
        }

        case MSG_NEW_TURN: {
            uint8_t tp = 0;
            if (rd.read(tp)) {
                eng_turn_player_ = tp & 1u;
                ++turn_count_;
                steps_in_current_turn_ = 0;
                normal_summon_remaining_ = 1;
                phase_ = Phase::DP;
                used_opt_card_ids_.clear();
                attacked_instances_this_turn_.clear();
                same_chain_repeat_count_ = 0;
                last_chain_sig_ = 0;

                DuelEvent ev;
                ev.event_type = "NEW_TURN";
                ev.turn_count = turn_count_;
                ev.phase = phase_;
                ev.player = to_ext_player(eng_turn_player_);
                ev.value = turn_count_;
                push_event(std::move(ev));

                if (turn_count_ > config_.max_turns) {
                    finish_duel(std::nullopt, DuelResultReason::TURN_LIMIT);
                }
            }
            return;
        }

        case MSG_NEW_PHASE: {
            uint16_t ph = 0;
            if (rd.read(ph)) {
                phase_ = engine_phase_to_schema(ph);
                DuelEvent ev;
                ev.event_type = "NEW_PHASE";
                ev.turn_count = turn_count_;
                ev.phase = phase_;
                ev.player = to_ext_player(eng_turn_player_);
                ev.value = static_cast<int32_t>(ph);
                push_event(std::move(ev));
            }
            return;
        }

        case MSG_DRAW: {
            uint8_t p = 0;
            uint32_t count = 0;
            if (rd.read(p) && rd.read(count) && p <= 1) {
                for (uint32_t i = 0; i < count; ++i) {
                    uint32_t code = 0;
                    uint32_t pos = 0;
                    if (!rd.read(code) || !rd.read(pos)) {
                        break;
                    }
                    int32_t iid = 0;
                    if (!deck_ids_[p].empty()) {
                        iid = deck_ids_[p].back();
                        deck_ids_[p].pop_back();
                    } else {
                        iid = alloc_instance_id();
                    }
                    hand_ids_[p].push_back(iid);

                    DuelEvent ev;
                    ev.event_type = "DRAW";
                    ev.turn_count = turn_count_;
                    ev.phase = phase_;
                    ev.player = to_ext_player(p);
                    ev.card_id = code;
                    ev.instance_id = iid;
                    ev.from_location = Location::DECK;
                    ev.to_location = Location::HAND;
                    push_event(std::move(ev));
                }
            }
            return;
        }

        case MSG_DAMAGE: {
            uint8_t p = 0;
            uint32_t val = 0;
            if (rd.read(p) && rd.read(val) && p <= 1) {
                eng_lp_[p] = std::max<int32_t>(0, eng_lp_[p] - static_cast<int32_t>(val));
                DuelEvent ev;
                ev.event_type = "DAMAGE";
                ev.turn_count = turn_count_;
                ev.phase = phase_;
                ev.player = to_ext_player(p);
                ev.value = static_cast<int32_t>(val);
                push_event(std::move(ev));
            }
            return;
        }

        case MSG_RECOVER: {
            uint8_t p = 0;
            uint32_t val = 0;
            if (rd.read(p) && rd.read(val) && p <= 1) {
                eng_lp_[p] += static_cast<int32_t>(val);
                DuelEvent ev;
                ev.event_type = "RECOVER";
                ev.turn_count = turn_count_;
                ev.phase = phase_;
                ev.player = to_ext_player(p);
                ev.value = static_cast<int32_t>(val);
                push_event(std::move(ev));
            }
            return;
        }

        case MSG_LPUPDATE: {
            uint8_t p = 0;
            uint32_t val = 0;
            if (rd.read(p) && rd.read(val) && p <= 1) {
                eng_lp_[p] = std::max<int32_t>(0, static_cast<int32_t>(val));
            }
            return;
        }

        case MSG_PAY_LPCOST: {
            uint8_t p = 0;
            uint32_t val = 0;
            if (rd.read(p) && rd.read(val) && p <= 1) {
                eng_lp_[p] = std::max<int32_t>(0, eng_lp_[p] - static_cast<int32_t>(val));
                DuelEvent ev;
                ev.event_type = "PAY_LP";
                ev.turn_count = turn_count_;
                ev.phase = phase_;
                ev.player = to_ext_player(p);
                ev.value = static_cast<int32_t>(val);
                push_event(std::move(ev));
            }
            return;
        }

        case MSG_MOVE: {
            uint32_t code = 0;
            LocInfoWire prev{};
            LocInfoWire cur{};
            uint32_t reason = 0;
            if (rd.read(code) && rd.read_loc_info(prev) && rd.read_loc_info(cur) &&
                rd.read(reason)) {
                on_card_moved(
                    code, prev.con, prev.loc, prev.seq, prev.pos,
                    cur.con, cur.loc, cur.seq, cur.pos);

                const auto iid = lookup_instance_id(cur.con, cur.loc, cur.seq);
                // If a card moved from a public zone (GY, field, banished) into hand, opponent knows it
                if (cur.loc == LOCATION_HAND && cur.con <= 1 && code != 0) {
                    const bool prev_public =
                        (prev.loc == LOCATION_GRAVE) ||
                        ((prev.loc == LOCATION_MZONE || prev.loc == LOCATION_SZONE ||
                          prev.loc == LOCATION_REMOVED) &&
                         (prev.pos & POS_FACEUP) != 0);
                    if (prev_public && iid.has_value()) {
                        record_known_hand_card(cur.con, *iid, code, "RETURNED_TO_HAND");
                    }
                }

                DuelEvent ev;
                ev.event_type = "MOVE";
                ev.turn_count = turn_count_;
                ev.phase = phase_;
                ev.player = to_ext_player(cur.con <= 1 ? cur.con : prev.con & 1u);
                ev.card_id = code;
                ev.instance_id = iid;
                ev.from_location = engine_loc_to_schema(prev.loc, prev.seq);
                ev.to_location = engine_loc_to_schema(cur.loc, cur.seq);
                ev.value = static_cast<int32_t>(reason);
                push_event(std::move(ev));
            }
            return;
        }

        case MSG_SWAP: {
            uint32_t code1 = 0, code2 = 0;
            LocInfoWire loc1{}, loc2{};
            if (rd.read(code1) && rd.read_loc_info(loc1) &&
                rd.read(code2) && rd.read_loc_info(loc2)) {
                on_cards_swapped(loc1.con, loc1.loc, loc1.seq, loc2.con, loc2.loc, loc2.seq);
            }
            return;
        }

        case MSG_CONFIRM_CARDS: {
            uint8_t shown_to = 0;
            uint32_t count = 0;
            if (rd.read(shown_to) && rd.read(count)) {
                for (uint32_t i = 0; i < count; ++i) {
                    uint32_t code = 0;
                    uint8_t con = 0;
                    uint8_t loc = 0;
                    uint32_t seq = 0;
                    if (!rd.read(code) || !rd.read(con) || !rd.read(loc) || !rd.read(seq)) {
                        break;
                    }
                    if (loc == LOCATION_HAND && con <= 1 && con != shown_to && code != 0) {
                        const auto iid = lookup_instance_id(con, loc, seq);
                        record_known_hand_card(
                            con, iid.value_or(0), code, "CONFIRMED_IN_HAND");
                    }
                }
            }
            return;
        }

        case MSG_SHUFFLE_HAND: {
            uint8_t p = 0;
            uint32_t count = 0;
            if (rd.read(p) && rd.read(count) && p <= 1) {
                sync_zone_sizes_from_engine();
                // Keep known cards tracked by card_id even though sequence changed
                for (auto& k : known_hand_[p]) {
                    k.instance_id = 0;
                }
            }
            return;
        }

        case MSG_SUMMONING: {
            uint32_t code = 0;
            LocInfoWire loc{};
            if (rd.read(code) && rd.read_loc_info(loc)) {
                if (loc.con == eng_turn_player_) {
                    normal_summon_remaining_ = 0;
                }
                const auto iid = lookup_instance_id(loc.con, loc.loc, loc.seq);
                if (iid.has_value()) {
                    instance_turn_entered_field_[*iid] = turn_count_;
                }
                DuelEvent ev;
                ev.event_type = "NORMAL_SUMMON";
                ev.turn_count = turn_count_;
                ev.phase = phase_;
                ev.player = to_ext_player(loc.con & 1u);
                ev.card_id = code;
                ev.instance_id = iid;
                ev.from_location = Location::HAND;
                ev.to_location = Location::MONSTER_ZONE;
                push_event(std::move(ev));
            }
            return;
        }

        case MSG_SPSUMMONING: {
            uint32_t code = 0;
            LocInfoWire loc{};
            if (rd.read(code) && rd.read_loc_info(loc)) {
                const auto iid = lookup_instance_id(loc.con, loc.loc, loc.seq);
                if (iid.has_value()) {
                    instance_turn_entered_field_[*iid] = turn_count_;
                }
                DuelEvent ev;
                ev.event_type = "SPECIAL_SUMMON";
                ev.turn_count = turn_count_;
                ev.phase = phase_;
                ev.player = to_ext_player(loc.con & 1u);
                ev.card_id = code;
                ev.instance_id = iid;
                ev.to_location = Location::MONSTER_ZONE;
                push_event(std::move(ev));
            }
            return;
        }

        case MSG_FLIPSUMMONING: {
            uint32_t code = 0;
            LocInfoWire loc{};
            if (rd.read(code) && rd.read_loc_info(loc)) {
                const auto iid = lookup_instance_id(loc.con, loc.loc, loc.seq);
                DuelEvent ev;
                ev.event_type = "FLIP_SUMMON";
                ev.turn_count = turn_count_;
                ev.phase = phase_;
                ev.player = to_ext_player(loc.con & 1u);
                ev.card_id = code;
                ev.instance_id = iid;
                ev.from_location = Location::MONSTER_ZONE;
                ev.to_location = Location::MONSTER_ZONE;
                push_event(std::move(ev));
            }
            return;
        }

        case MSG_SET: {
            uint32_t code = 0;
            LocInfoWire loc{};
            if (rd.read(code) && rd.read_loc_info(loc)) {
                if (loc.loc == LOCATION_MZONE && loc.con == eng_turn_player_) {
                    normal_summon_remaining_ = 0;
                }
                const auto iid = lookup_instance_id(loc.con, loc.loc, loc.seq);
                if (iid.has_value()) {
                    instance_turn_entered_field_[*iid] = turn_count_;
                }
            }
            return;
        }

        case MSG_ATTACK: {
            LocInfoWire atk{}, def{};
            if (rd.read_loc_info(atk) && rd.read_loc_info(def)) {
                const auto iid = lookup_instance_id(atk.con, atk.loc, atk.seq);
                if (iid.has_value()) {
                    attacked_instances_this_turn_.insert(*iid);
                }
                DuelEvent ev;
                ev.event_type = "ATTACK";
                ev.turn_count = turn_count_;
                ev.phase = phase_;
                ev.player = to_ext_player(atk.con & 1u);
                ev.instance_id = iid;
                ev.from_location = Location::MONSTER_ZONE;
                ev.to_location = Location::MONSTER_ZONE;
                push_event(std::move(ev));
            }
            return;
        }

        case MSG_CHAINING: {
            uint32_t code = 0;
            LocInfoWire handler_loc{};
            uint8_t trig_con = 0;
            uint8_t trig_loc = 0;
            uint32_t trig_seq = 0;
            uint64_t desc = 0;
            uint32_t chain_count = 0;
            if (rd.read(code) && rd.read_loc_info(handler_loc) &&
                rd.read(trig_con) && rd.read(trig_loc) && rd.read(trig_seq) &&
                rd.read(desc) && rd.read(chain_count)) {
                ChainLink link;
                link.chain_index = static_cast<int32_t>(chain_count);
                link.triggering_player = to_ext_player(trig_con & 1u);
                link.instance_id = lookup_instance_id(handler_loc.con, handler_loc.loc, handler_loc.seq);
                link.card_id = code;
                link.official_passcode = assets_->to_official_passcode(code);
                link.effect_desc_id = desc;
                link.location = engine_loc_to_schema(trig_loc, trig_seq);
                link.sequence = (link.location == Location::FIELD_ZONE)
                    ? 0
                    : static_cast<int32_t>(trig_seq);
                link.negated = false;
                chain_stack_.push_back(std::move(link));

                if (code != 0 &&
                    std::find(used_opt_card_ids_.begin(), used_opt_card_ids_.end(), code) ==
                        used_opt_card_ids_.end()) {
                    used_opt_card_ids_.push_back(code);
                }

                // Loop guard for repeated identical chain activations
                uint64_t sig = 14695981039346656037ULL;
                fnv1a_mix(sig, code);
                fnv1a_mix(sig, desc);
                fnv1a_mix(sig, trig_con);
                if (sig == last_chain_sig_) {
                    ++same_chain_repeat_count_;
                    if (same_chain_repeat_count_ >= config_.max_same_chain_repeat) {
                        finish_duel(std::nullopt, DuelResultReason::LOOP_GUARD);
                        return;
                    }
                } else {
                    last_chain_sig_ = sig;
                    same_chain_repeat_count_ = 1;
                }

                DuelEvent ev;
                ev.event_type = "CHAIN_ACTIVATE";
                ev.turn_count = turn_count_;
                ev.phase = phase_;
                ev.player = to_ext_player(trig_con & 1u);
                ev.card_id = code;
                ev.instance_id = chain_stack_.back().instance_id;
                ev.from_location = chain_stack_.back().location;
                ev.value = static_cast<int32_t>(chain_count);
                push_event(std::move(ev));
            }
            return;
        }

        case MSG_BECOME_TARGET: {
            uint32_t count = 0;
            if (rd.read(count) && !chain_stack_.empty()) {
                for (uint32_t i = 0; i < count; ++i) {
                    LocInfoWire tloc{};
                    if (!rd.read_loc_info(tloc)) {
                        break;
                    }
                    auto tid = lookup_instance_id(tloc.con, tloc.loc, tloc.seq);
                    if (tid.has_value()) {
                        chain_stack_.back().target_instance_ids.push_back(*tid);
                    }
                }
            }
            return;
        }

        case MSG_CHAIN_NEGATED:
        case MSG_CHAIN_DISABLED: {
            uint8_t idx = 0;
            if (rd.read(idx) && idx >= 1 && idx <= chain_stack_.size()) {
                chain_stack_[idx - 1].negated = true;
            }
            return;
        }

        case MSG_CHAIN_SOLVED: {
            uint8_t idx = 0;
            if (rd.read(idx) && !chain_stack_.empty() &&
                chain_stack_.back().chain_index == static_cast<int32_t>(idx)) {
                chain_stack_.pop_back();
            }
            return;
        }

        case MSG_CHAIN_END: {
            chain_stack_.clear();
            return;
        }

        // -------------------------------------------------------------------
        // Interactive Prompt Messages (playerop.cpp v11.0 binary formats)
        // -------------------------------------------------------------------
        case MSG_SELECT_IDLECMD: {
            PendingPrompt pp;
            pp.type = PromptType::IDLE_CMD;
            if (!rd.read(pp.eng_player)) return;
            sync_zone_sizes_from_engine();

            auto read_idle_list = [&](std::vector<RawCardChoice>& out, bool seq_u8) {
                uint32_t n = 0;
                if (!rd.read(n)) return;
                out.reserve(n);
                for (uint32_t i = 0; i < n; ++i) {
                    RawCardChoice ch;
                    rd.read(ch.code);
                    rd.read(ch.eng_con);
                    rd.read(ch.eng_loc);
                    if (seq_u8) {
                        uint8_t s8 = 0;
                        rd.read(s8);
                        ch.eng_seq = s8;
                    } else {
                        rd.read(ch.eng_seq);
                    }
                    ch.instance_id = lookup_instance_id(ch.eng_con, ch.eng_loc, ch.eng_seq);
                    out.push_back(ch);
                }
            };

            read_idle_list(pp.idle_summon, false);
            read_idle_list(pp.idle_spsummon, false);
            read_idle_list(pp.idle_repos, true);   // playerop.cpp: repositionable_cards writes uint8_t seq
            read_idle_list(pp.idle_mset, false);
            read_idle_list(pp.idle_sset, false);

            uint32_t act_n = 0;
            if (rd.read(act_n)) {
                pp.idle_activate.reserve(act_n);
                for (uint32_t i = 0; i < act_n; ++i) {
                    RawCardChoice ch;
                    rd.read(ch.code);
                    rd.read(ch.eng_con);
                    rd.read(ch.eng_loc);
                    rd.read(ch.eng_seq);
                    rd.read(ch.desc);
                    rd.read(ch.client_mode);
                    ch.instance_id = lookup_instance_id(ch.eng_con, ch.eng_loc, ch.eng_seq);
                    pp.idle_activate.push_back(ch);
                }
            }

            uint8_t bp = 0, ep = 0, shuf = 0;
            rd.read(bp);
            rd.read(ep);
            rd.read(shuf);
            pp.to_bp = (bp != 0);
            pp.to_ep = (ep != 0);

            repositionable_instances_.clear();
            for (const auto& r : pp.idle_repos) {
                if (r.instance_id.has_value()) {
                    repositionable_instances_.insert(*r.instance_id);
                }
            }
            pending_prompt_ = std::move(pp);
            return;
        }

        case MSG_SELECT_BATTLECMD: {
            PendingPrompt pp;
            pp.type = PromptType::BATTLE_CMD;
            if (!rd.read(pp.eng_player)) return;
            sync_zone_sizes_from_engine();

            uint32_t act_n = 0;
            if (rd.read(act_n)) {
                pp.idle_activate.reserve(act_n);
                for (uint32_t i = 0; i < act_n; ++i) {
                    RawCardChoice ch;
                    rd.read(ch.code);
                    rd.read(ch.eng_con);
                    rd.read(ch.eng_loc);
                    rd.read(ch.eng_seq);
                    rd.read(ch.desc);
                    rd.read(ch.client_mode);
                    ch.instance_id = lookup_instance_id(ch.eng_con, ch.eng_loc, ch.eng_seq);
                    pp.idle_activate.push_back(ch);
                }
            }

            uint32_t atk_n = 0;
            if (rd.read(atk_n)) {
                pp.battle_attack.reserve(atk_n);
                for (uint32_t i = 0; i < atk_n; ++i) {
                    RawCardChoice ch;
                    uint8_t seq8 = 0;
                    uint8_t dir = 0;
                    rd.read(ch.code);
                    rd.read(ch.eng_con);
                    rd.read(ch.eng_loc);
                    rd.read(seq8);
                    rd.read(dir);
                    ch.eng_seq = seq8;
                    ch.param = dir;
                    ch.instance_id = lookup_instance_id(ch.eng_con, ch.eng_loc, ch.eng_seq);
                    pp.battle_attack.push_back(ch);
                }
            }

            uint8_t m2 = 0, ep = 0;
            rd.read(m2);
            rd.read(ep);
            pp.to_m2 = (m2 != 0);
            pp.to_ep = (ep != 0);
            repositionable_instances_.clear();
            pending_prompt_ = std::move(pp);
            return;
        }

        case MSG_SELECT_EFFECTYN: {
            PendingPrompt pp;
            pp.type = PromptType::SELECT_EFFECT_YN;
            LocInfoWire loc{};
            if (rd.read(pp.eng_player) && rd.read(pp.reason_card_id) &&
                rd.read_loc_info(loc) && rd.read(pp.reason_desc_id)) {
                RawCardChoice ch;
                ch.code = pp.reason_card_id;
                ch.eng_con = loc.con;
                ch.eng_loc = loc.loc;
                ch.eng_seq = loc.seq;
                ch.eng_pos = loc.pos;
                ch.instance_id = lookup_instance_id(loc.con, loc.loc, loc.seq);
                pp.candidates.push_back(ch);
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_SELECT_YESNO: {
            PendingPrompt pp;
            pp.type = PromptType::SELECT_YES_NO;
            if (rd.read(pp.eng_player) && rd.read(pp.reason_desc_id)) {
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_SELECT_OPTION: {
            PendingPrompt pp;
            pp.type = PromptType::SELECT_OPTION;
            uint8_t count = 0;
            if (rd.read(pp.eng_player) && rd.read(count)) {
                pp.options.resize(count);
                for (uint8_t i = 0; i < count; ++i) {
                    rd.read(pp.options[i]);
                }
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_SELECT_CARD: {
            PendingPrompt pp;
            pp.type = PromptType::SELECT_CARD;
            uint8_t cancel = 0;
            uint32_t count = 0;
            if (rd.read(pp.eng_player) && rd.read(cancel) &&
                rd.read(pp.min_select) && rd.read(pp.max_select) && rd.read(count)) {
                pp.cancelable = (cancel != 0);
                sync_zone_sizes_from_engine();
                pp.candidates.reserve(count);
                for (uint32_t i = 0; i < count; ++i) {
                    RawCardChoice ch;
                    LocInfoWire loc{};
                    rd.read(ch.code);
                    rd.read_loc_info(loc);
                    ch.eng_con = loc.con;
                    ch.eng_loc = loc.loc;
                    ch.eng_seq = loc.seq;
                    ch.eng_pos = loc.pos;
                    ch.instance_id = lookup_instance_id(loc.con, loc.loc, loc.seq);
                    pp.candidates.push_back(ch);
                }
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_SELECT_UNSELECT_CARD: {
            PendingPrompt pp;
            pp.type = PromptType::SELECT_UNSELECT_CARD;
            uint8_t fin = 0, can = 0;
            uint32_t sel_n = 0, unsel_n = 0;
            if (rd.read(pp.eng_player) && rd.read(fin) && rd.read(can) &&
                rd.read(pp.min_select) && rd.read(pp.max_select) && rd.read(sel_n)) {
                pp.finishable = (fin != 0);
                pp.cancelable = (can != 0);
                sync_zone_sizes_from_engine();
                pp.candidates.reserve(sel_n);
                for (uint32_t i = 0; i < sel_n; ++i) {
                    RawCardChoice ch;
                    LocInfoWire loc{};
                    rd.read(ch.code);
                    rd.read_loc_info(loc);
                    ch.eng_con = loc.con;
                    ch.eng_loc = loc.loc;
                    ch.eng_seq = loc.seq;
                    ch.eng_pos = loc.pos;
                    ch.instance_id = lookup_instance_id(loc.con, loc.loc, loc.seq);
                    pp.candidates.push_back(ch);
                }
                if (rd.read(unsel_n)) {
                    pp.unselect_candidates.reserve(unsel_n);
                    for (uint32_t i = 0; i < unsel_n; ++i) {
                        RawCardChoice ch;
                        LocInfoWire loc{};
                        rd.read(ch.code);
                        rd.read_loc_info(loc);
                        ch.eng_con = loc.con;
                        ch.eng_loc = loc.loc;
                        ch.eng_seq = loc.seq;
                        ch.eng_pos = loc.pos;
                        ch.instance_id = lookup_instance_id(loc.con, loc.loc, loc.seq);
                        pp.unselect_candidates.push_back(ch);
                    }
                }
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_SELECT_CHAIN: {
            PendingPrompt pp;
            pp.type = PromptType::SELECT_CHAIN;
            uint8_t spe_count = 0, forced = 0;
            uint32_t ht0 = 0, ht1 = 0, count = 0;
            if (rd.read(pp.eng_player) && rd.read(spe_count) && rd.read(forced) &&
                rd.read(ht0) && rd.read(ht1) && rd.read(count)) {
                pp.forced_chain = (forced != 0);
                sync_zone_sizes_from_engine();
                pp.candidates.reserve(count);
                for (uint32_t i = 0; i < count; ++i) {
                    RawCardChoice ch;
                    LocInfoWire loc{};
                    rd.read(ch.code);
                    rd.read_loc_info(loc);
                    rd.read(ch.desc);
                    rd.read(ch.client_mode);
                    ch.eng_con = loc.con;
                    ch.eng_loc = loc.loc;
                    ch.eng_seq = loc.seq;
                    ch.eng_pos = loc.pos;
                    ch.instance_id = lookup_instance_id(loc.con, loc.loc, loc.seq);
                    pp.candidates.push_back(ch);
                }
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_SELECT_PLACE:
        case MSG_SELECT_DISFIELD: {
            PendingPrompt pp;
            pp.type = (msg_type == MSG_SELECT_DISFIELD)
                ? PromptType::SELECT_DISFIELD
                : PromptType::SELECT_PLACE;
            if (rd.read(pp.eng_player) && rd.read(pp.place_count) && rd.read(pp.place_flag)) {
                pp.min_select = pp.place_count;
                pp.max_select = pp.place_count;
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_SELECT_POSITION: {
            PendingPrompt pp;
            pp.type = PromptType::SELECT_POSITION;
            if (rd.read(pp.eng_player) && rd.read(pp.reason_card_id) && rd.read(pp.pos_mask)) {
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_SELECT_TRIBUTE: {
            PendingPrompt pp;
            pp.type = PromptType::SELECT_TRIBUTE;
            uint8_t cancel = 0;
            uint32_t count = 0;
            if (rd.read(pp.eng_player) && rd.read(cancel) &&
                rd.read(pp.min_select) && rd.read(pp.max_select) && rd.read(count)) {
                pp.cancelable = (cancel != 0);
                sync_zone_sizes_from_engine();
                pp.candidates.reserve(count);
                for (uint32_t i = 0; i < count; ++i) {
                    RawCardChoice ch;
                    uint8_t rel_param = 1;
                    rd.read(ch.code);
                    rd.read(ch.eng_con);
                    rd.read(ch.eng_loc);
                    rd.read(ch.eng_seq);
                    rd.read(rel_param);
                    ch.param = rel_param;
                    ch.instance_id = lookup_instance_id(ch.eng_con, ch.eng_loc, ch.eng_seq);
                    pp.candidates.push_back(ch);
                }
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_SELECT_COUNTER: {
            PendingPrompt pp;
            pp.type = PromptType::SELECT_COUNTER;
            uint32_t count = 0;
            if (rd.read(pp.eng_player) && rd.read(pp.counter_type) &&
                rd.read(pp.counter_total) && rd.read(count)) {
                sync_zone_sizes_from_engine();
                pp.min_select = pp.counter_total;
                pp.max_select = pp.counter_total;
                pp.candidates.reserve(count);
                pp.counter_allocs.assign(count, 0);
                for (uint32_t i = 0; i < count; ++i) {
                    RawCardChoice ch;
                    uint8_t seq8 = 0;
                    uint16_t cur_cnt = 0;
                    rd.read(ch.code);
                    rd.read(ch.eng_con);
                    rd.read(ch.eng_loc);
                    rd.read(seq8);
                    rd.read(cur_cnt);
                    ch.eng_seq = seq8;
                    ch.param = cur_cnt;
                    ch.instance_id = lookup_instance_id(ch.eng_con, ch.eng_loc, ch.eng_seq);
                    pp.candidates.push_back(ch);
                }
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_SELECT_SUM: {
            PendingPrompt pp;
            pp.type = PromptType::SELECT_SUM;
            uint32_t must_n = 0, sel_n = 0;
            if (rd.read(pp.eng_player) && rd.read(pp.sum_mode) && rd.read(pp.sum_target) &&
                rd.read(pp.min_select) && rd.read(pp.max_select) && rd.read(must_n)) {
                sync_zone_sizes_from_engine();
                pp.must_candidates.reserve(must_n);
                for (uint32_t i = 0; i < must_n; ++i) {
                    RawCardChoice ch;
                    LocInfoWire loc{};
                    rd.read(ch.code);
                    rd.read_loc_info(loc);
                    rd.read(ch.param);
                    ch.eng_con = loc.con;
                    ch.eng_loc = loc.loc;
                    ch.eng_seq = loc.seq;
                    ch.eng_pos = loc.pos;
                    ch.instance_id = lookup_instance_id(loc.con, loc.loc, loc.seq);
                    pp.must_candidates.push_back(ch);
                }
                if (rd.read(sel_n)) {
                    pp.candidates.reserve(sel_n);
                    for (uint32_t i = 0; i < sel_n; ++i) {
                        RawCardChoice ch;
                        LocInfoWire loc{};
                        rd.read(ch.code);
                        rd.read_loc_info(loc);
                        rd.read(ch.param);
                        ch.eng_con = loc.con;
                        ch.eng_loc = loc.loc;
                        ch.eng_seq = loc.seq;
                        ch.eng_pos = loc.pos;
                        ch.instance_id = lookup_instance_id(loc.con, loc.loc, loc.seq);
                        pp.candidates.push_back(ch);
                    }
                }
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_SORT_CHAIN:
        case MSG_SORT_CARD: {
            PendingPrompt pp;
            pp.type = (msg_type == MSG_SORT_CHAIN)
                ? PromptType::SORT_CHAIN
                : PromptType::SORT_CARD;
            uint32_t count = 0;
            if (rd.read(pp.eng_player) && rd.read(count)) {
                sync_zone_sizes_from_engine();
                pp.min_select = count;
                pp.max_select = count;
                pp.candidates.reserve(count);
                for (uint32_t i = 0; i < count; ++i) {
                    RawCardChoice ch;
                    uint32_t loc32 = 0;
                    rd.read(ch.code);
                    rd.read(ch.eng_con);
                    rd.read(loc32);
                    rd.read(ch.eng_seq);
                    ch.eng_loc = static_cast<uint8_t>(loc32);
                    ch.instance_id = lookup_instance_id(ch.eng_con, ch.eng_loc, ch.eng_seq);
                    pp.candidates.push_back(ch);
                }
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_ANNOUNCE_RACE: {
            PendingPrompt pp;
            pp.type = PromptType::ANNOUNCE_RACE;
            if (rd.read(pp.eng_player) && rd.read(pp.announce_count) && rd.read(pp.announce_mask)) {
                pp.min_select = pp.announce_count;
                pp.max_select = pp.announce_count;
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_ANNOUNCE_ATTRIB: {
            PendingPrompt pp;
            pp.type = PromptType::ANNOUNCE_ATTRIB;
            uint32_t avail = 0;
            if (rd.read(pp.eng_player) && rd.read(pp.announce_count) && rd.read(avail)) {
                pp.announce_mask = avail;
                pp.min_select = pp.announce_count;
                pp.max_select = pp.announce_count;
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_ANNOUNCE_CARD: {
            PendingPrompt pp;
            pp.type = PromptType::ANNOUNCE_CARD;
            uint8_t count = 0;
            if (rd.read(pp.eng_player) && rd.read(count)) {
                pp.options.resize(count);
                for (uint8_t i = 0; i < count; ++i) {
                    rd.read(pp.options[i]);
                }
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_ANNOUNCE_NUMBER: {
            PendingPrompt pp;
            pp.type = PromptType::ANNOUNCE_NUMBER;
            uint8_t count = 0;
            if (rd.read(pp.eng_player) && rd.read(count)) {
                pp.options.resize(count);
                for (uint8_t i = 0; i < count; ++i) {
                    rd.read(pp.options[i]);
                }
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        case MSG_ROCK_PAPER_SCISSORS: {
            PendingPrompt pp;
            pp.type = PromptType::ROCK_PAPER_SCISSORS;
            if (rd.read(pp.eng_player)) {
                pending_prompt_ = std::move(pp);
            }
            return;
        }

        default:
            // All other informational/visual messages are safely framed and skipped.
            return;
    }
}

void DuelHarnessImpl::rebuild_legal_actions() {
    legal_actions_.clear();
    prompt_context_.reset();
    if (!pending_prompt_.has_value()) {
        return;
    }

    const PendingPrompt& pp = *pending_prompt_;
    PromptContext ctx;
    ctx.prompt_type = pp.type;
    ctx.acting_player = to_ext_player(pp.eng_player);
    ctx.reason_card_id = pp.reason_card_id;
    ctx.reason_desc_id = pp.reason_desc_id;
    ctx.substep_index = pp.substep_index;
    ctx.min_select = static_cast<int32_t>(pp.min_select);
    ctx.max_select = static_cast<int32_t>(pp.max_select);
    for (uint32_t idx : pp.selected_indices) {
        if (idx < pp.candidates.size() && pp.candidates[idx].instance_id.has_value()) {
            ctx.selected_instance_ids.push_back(*pp.candidates[idx].instance_id);
        }
    }

    auto push_action = [&](LegalAction act) {
        act.action_index = static_cast<int32_t>(legal_actions_.size());
        legal_actions_.push_back(std::move(act));
    };

    auto make_card_action = [&](ActionKind kind, const RawCardChoice& ch, uint64_t raw_code) {
        LegalAction act;
        act.kind = kind;
        act.source_instance_id = ch.instance_id;
        act.source_card_id = ch.code;
        act.source_location = engine_loc_to_schema(ch.eng_loc, ch.eng_seq);
        act.source_sequence = (act.source_location == Location::FIELD_ZONE)
            ? 0
            : static_cast<int32_t>(ch.eng_seq);
        act.effect_desc_id = ch.desc;
        act.engine_raw_code = raw_code;
        return act;
    };

    switch (pp.type) {
        case PromptType::IDLE_CMD: {
            for (std::size_t i = 0; i < pp.idle_summon.size(); ++i) {
                push_action(make_card_action(ActionKind::SUMMON, pp.idle_summon[i], (i << 16) | 0u));
            }
            for (std::size_t i = 0; i < pp.idle_spsummon.size(); ++i) {
                push_action(make_card_action(
                    ActionKind::SPECIAL_SUMMON, pp.idle_spsummon[i], (i << 16) | 1u));
            }
            for (std::size_t i = 0; i < pp.idle_repos.size(); ++i) {
                push_action(make_card_action(ActionKind::REPOSITION, pp.idle_repos[i], (i << 16) | 2u));
            }
            for (std::size_t i = 0; i < pp.idle_mset.size(); ++i) {
                push_action(make_card_action(ActionKind::SET_MONSTER, pp.idle_mset[i], (i << 16) | 3u));
            }
            for (std::size_t i = 0; i < pp.idle_sset.size(); ++i) {
                push_action(make_card_action(
                    ActionKind::SET_SPELL_TRAP, pp.idle_sset[i], (i << 16) | 4u));
            }
            for (std::size_t i = 0; i < pp.idle_activate.size(); ++i) {
                push_action(make_card_action(
                    ActionKind::ACTIVATE_EFFECT, pp.idle_activate[i], (i << 16) | 5u));
            }
            if (pp.to_bp) {
                LegalAction act;
                act.kind = ActionKind::CHANGE_PHASE;
                act.phase_target = Phase::BP_START;
                act.engine_raw_code = 6;
                push_action(std::move(act));
            }
            if (pp.to_ep) {
                LegalAction act;
                act.kind = ActionKind::CHANGE_PHASE;
                act.phase_target = Phase::EP;
                act.engine_raw_code = 7;
                push_action(std::move(act));
            }
            break;
        }

        case PromptType::BATTLE_CMD: {
            for (std::size_t i = 0; i < pp.idle_activate.size(); ++i) {
                push_action(make_card_action(
                    ActionKind::ACTIVATE_EFFECT, pp.idle_activate[i], (i << 16) | 0u));
            }
            for (std::size_t i = 0; i < pp.battle_attack.size(); ++i) {
                const auto& ch = pp.battle_attack[i];
                const ActionKind kind = (ch.param != 0)
                    ? ActionKind::DIRECT_ATTACK
                    : ActionKind::ATTACK;
                push_action(make_card_action(kind, ch, (i << 16) | 1u));
            }
            if (pp.to_m2) {
                LegalAction act;
                act.kind = ActionKind::CHANGE_PHASE;
                act.phase_target = Phase::M2;
                act.engine_raw_code = 2;
                push_action(std::move(act));
            }
            if (pp.to_ep) {
                LegalAction act;
                act.kind = ActionKind::CHANGE_PHASE;
                act.phase_target = Phase::EP;
                act.engine_raw_code = 3;
                push_action(std::move(act));
            }
            break;
        }

        case PromptType::SELECT_CHAIN: {
            for (std::size_t i = 0; i < pp.candidates.size(); ++i) {
                push_action(make_card_action(ActionKind::CHAIN_ACTIVATE, pp.candidates[i], i));
            }
            if (!pp.forced_chain) {
                LegalAction pass;
                pass.kind = ActionKind::PASS_CHAIN;
                pass.engine_raw_code = 0xFFFFFFFFULL;
                push_action(std::move(pass));
            }
            break;
        }

        case PromptType::SELECT_EFFECT_YN:
        case PromptType::SELECT_YES_NO: {
            LegalAction yes_act;
            yes_act.kind = ActionKind::SELECT_YES;
            yes_act.effect_desc_id = pp.reason_desc_id;
            yes_act.source_card_id = pp.reason_card_id;
            if (!pp.candidates.empty()) {
                yes_act.source_instance_id = pp.candidates[0].instance_id;
                yes_act.source_location = engine_loc_to_schema(
                    pp.candidates[0].eng_loc, pp.candidates[0].eng_seq);
                yes_act.source_sequence = static_cast<int32_t>(pp.candidates[0].eng_seq);
            }
            yes_act.engine_raw_code = 1;
            push_action(std::move(yes_act));

            LegalAction no_act;
            no_act.kind = ActionKind::SELECT_NO;
            no_act.effect_desc_id = pp.reason_desc_id;
            no_act.source_card_id = pp.reason_card_id;
            if (!pp.candidates.empty()) {
                no_act.source_instance_id = pp.candidates[0].instance_id;
                no_act.source_location = engine_loc_to_schema(
                    pp.candidates[0].eng_loc, pp.candidates[0].eng_seq);
                no_act.source_sequence = static_cast<int32_t>(pp.candidates[0].eng_seq);
            }
            no_act.engine_raw_code = 0;
            push_action(std::move(no_act));
            break;
        }

        case PromptType::SELECT_OPTION: {
            for (std::size_t i = 0; i < pp.options.size(); ++i) {
                LegalAction act;
                act.kind = ActionKind::SELECT_OPTION;
                act.effect_desc_id = pp.options[i];
                act.engine_raw_code = i;
                push_action(std::move(act));
            }
            break;
        }

        case PromptType::SELECT_POSITION: {
            const std::array<uint8_t, 4> bits{
                POS_FACEUP_ATTACK, POS_FACEDOWN_ATTACK, POS_FACEUP_DEFENSE, POS_FACEDOWN_DEFENSE};
            for (uint8_t b : bits) {
                if (pp.pos_mask & b) {
                    LegalAction act;
                    act.kind = ActionKind::SELECT_POSITION;
                    act.source_card_id = pp.reason_card_id;
                    act.position_value = engine_pos_to_schema(b);
                    act.engine_raw_code = b;
                    push_action(std::move(act));
                }
            }
            break;
        }

        case PromptType::SELECT_CARD: {
            if (pp.selected_indices.size() < pp.max_select) {
                for (uint32_t i = 0; i < pp.candidates.size(); ++i) {
                    if (std::find(pp.selected_indices.begin(), pp.selected_indices.end(), i) ==
                        pp.selected_indices.end()) {
                        push_action(make_card_action(ActionKind::SELECT_CARD, pp.candidates[i], i));
                    }
                }
            }
            if (!pp.selected_indices.empty()) {
                for (uint32_t idx : pp.selected_indices) {
                    push_action(make_card_action(ActionKind::UNSELECT_CARD, pp.candidates[idx], idx));
                }
            }
            if (pp.selected_indices.size() >= pp.min_select && !pp.selected_indices.empty()) {
                ctx.can_finish = true;
                LegalAction fin;
                fin.kind = ActionKind::FINISH_SELECTION;
                fin.engine_raw_code = 0xFFFFFFFEULL;
                push_action(std::move(fin));
            }
            if (pp.cancelable && pp.selected_indices.empty()) {
                ctx.can_cancel = true;
                LegalAction can;
                can.kind = ActionKind::CANCEL_SELECTION;
                can.engine_raw_code = 0xFFFFFFFFULL;
                push_action(std::move(can));
            }
            break;
        }

        case PromptType::SELECT_UNSELECT_CARD: {
            for (uint32_t i = 0; i < pp.candidates.size(); ++i) {
                push_action(make_card_action(ActionKind::SELECT_CARD, pp.candidates[i], i));
            }
            for (uint32_t i = 0; i < pp.unselect_candidates.size(); ++i) {
                push_action(make_card_action(
                    ActionKind::UNSELECT_CARD,
                    pp.unselect_candidates[i],
                    pp.candidates.size() + i));
            }
            if (pp.finishable) {
                ctx.can_finish = true;
                LegalAction fin;
                fin.kind = ActionKind::FINISH_SELECTION;
                fin.engine_raw_code = 0xFFFFFFFFULL;
                push_action(std::move(fin));
            } else if (pp.cancelable) {
                ctx.can_cancel = true;
                LegalAction can;
                can.kind = ActionKind::CANCEL_SELECTION;
                can.engine_raw_code = 0xFFFFFFFFULL;
                push_action(std::move(can));
            }
            break;
        }

        case PromptType::SELECT_TRIBUTE: {
            uint32_t cur_rel = 0;
            for (uint32_t idx : pp.selected_indices) {
                cur_rel += pp.candidates[idx].param;
            }
            if (pp.selected_indices.size() < pp.max_select) {
                for (uint32_t i = 0; i < pp.candidates.size(); ++i) {
                    if (std::find(pp.selected_indices.begin(), pp.selected_indices.end(), i) ==
                        pp.selected_indices.end()) {
                        push_action(make_card_action(ActionKind::SELECT_CARD, pp.candidates[i], i));
                    }
                }
            }
            for (uint32_t idx : pp.selected_indices) {
                push_action(make_card_action(ActionKind::UNSELECT_CARD, pp.candidates[idx], idx));
            }
            if (cur_rel >= pp.min_select && !pp.selected_indices.empty()) {
                ctx.can_finish = true;
                LegalAction fin;
                fin.kind = ActionKind::FINISH_SELECTION;
                fin.engine_raw_code = 0xFFFFFFFEULL;
                push_action(std::move(fin));
            }
            if (pp.cancelable && pp.selected_indices.empty()) {
                ctx.can_cancel = true;
                LegalAction can;
                can.kind = ActionKind::CANCEL_SELECTION;
                can.engine_raw_code = 0xFFFFFFFFULL;
                push_action(std::move(can));
            }
            break;
        }

        case PromptType::SELECT_SUM: {
            for (uint32_t i = 0; i < pp.candidates.size(); ++i) {
                if (std::find(pp.selected_indices.begin(), pp.selected_indices.end(), i) ==
                    pp.selected_indices.end()) {
                    if (can_complete_sum(pp.selected_indices, i)) {
                        push_action(make_card_action(ActionKind::SELECT_CARD, pp.candidates[i], i));
                    }
                }
            }
            if (is_valid_sum(pp.selected_indices)) {
                ctx.can_finish = true;
                LegalAction fin;
                fin.kind = ActionKind::FINISH_SELECTION;
                fin.engine_raw_code = 0xFFFFFFFEULL;
                push_action(std::move(fin));
            }
            break;
        }

        case PromptType::SELECT_PLACE:
        case PromptType::SELECT_DISFIELD: {
            uint32_t used_mask = pp.place_flag;
            for (const auto& sp : pp.selected_places) {
                uint32_t bit = 1u << sp[2];
                if (sp[1] == LOCATION_SZONE) bit <<= 8;
                if (sp[0] != pp.eng_player) bit <<= 16;
                used_mask |= bit;
            }
            auto emit_zones = [&](bool include_extra_slots) {
                const uint32_t max_m = include_extra_slots ? 7 : 5;
                const uint32_t max_s = include_extra_slots ? 8 : 5;
                for (int side = 0; side < 2; ++side) {
                    const uint8_t target_eng_p = (side == 0) ? pp.eng_player : (1u - pp.eng_player);
                    const uint32_t shift = (side == 0) ? 0u : 16u;
                    for (uint32_t seq = 0; seq < max_m; ++seq) {
                        const uint32_t bit = (1u << seq) << shift;
                        if ((used_mask & bit) == 0) {
                            LegalAction act;
                            act.kind = ActionKind::SELECT_ZONE;
                            act.target_zone = static_cast<int32_t>(side * 10 + seq);
                            act.engine_raw_code =
                                (static_cast<uint64_t>(target_eng_p) << 16) |
                                (static_cast<uint64_t>(LOCATION_MZONE) << 8) | seq;
                            push_action(std::move(act));
                        }
                    }
                    for (uint32_t seq = 0; seq < max_s; ++seq) {
                        const uint32_t bit = (1u << (seq + 8u)) << shift;
                        if ((used_mask & bit) == 0) {
                            LegalAction act;
                            act.kind = ActionKind::SELECT_ZONE;
                            act.target_zone = static_cast<int32_t>(side * 10 + 5 + seq);
                            act.engine_raw_code =
                                (static_cast<uint64_t>(target_eng_p) << 16) |
                                (static_cast<uint64_t>(LOCATION_SZONE) << 8) | seq;
                            push_action(std::move(act));
                        }
                    }
                }
            };
            emit_zones(false);
            if (legal_actions_.empty()) {
                emit_zones(true);
            }
            break;
        }

        case PromptType::SORT_CHAIN:
        case PromptType::SORT_CARD: {
            for (uint32_t i = 0; i < pp.candidates.size(); ++i) {
                if (std::find(pp.selected_indices.begin(), pp.selected_indices.end(), i) ==
                    pp.selected_indices.end()) {
                    push_action(make_card_action(ActionKind::SELECT_CARD, pp.candidates[i], i));
                }
            }
            break;
        }

        case PromptType::SELECT_COUNTER: {
            for (uint32_t i = 0; i < pp.candidates.size(); ++i) {
                if (pp.counter_allocs[i] < pp.candidates[i].param) {
                    push_action(make_card_action(ActionKind::SELECT_CARD, pp.candidates[i], i));
                }
            }
            break;
        }

        case PromptType::ANNOUNCE_RACE: {
            for (uint32_t bit = 0; bit < 64; ++bit) {
                const uint64_t mask = 1ULL << bit;
                if ((pp.announce_mask & mask) && !(pp.selected_bits & mask)) {
                    LegalAction act;
                    act.kind = ActionKind::SELECT_RACE;
                    act.announce_value = mask;
                    act.engine_raw_code = mask;
                    push_action(std::move(act));
                }
            }
            break;
        }

        case PromptType::ANNOUNCE_ATTRIB: {
            for (uint32_t bit = 0; bit < 32; ++bit) {
                const uint64_t mask = 1ULL << bit;
                if ((pp.announce_mask & mask) && !(pp.selected_bits & mask)) {
                    LegalAction act;
                    act.kind = ActionKind::SELECT_ATTRIBUTE;
                    act.announce_value = mask;
                    act.engine_raw_code = mask;
                    push_action(std::move(act));
                }
            }
            break;
        }

        case PromptType::ANNOUNCE_CARD: {
            for (uint32_t cid : assets_->legal_card_ids()) {
                const CardRecord* rec = assets_->find_card(cid);
                if (rec != nullptr && eval_announce_card_opcodes(*rec, pp.options)) {
                    LegalAction act;
                    act.kind = ActionKind::SELECT_CARD_NAME;
                    act.announce_value = cid;
                    act.engine_raw_code = cid;
                    push_action(std::move(act));
                }
            }
            break;
        }

        case PromptType::ANNOUNCE_NUMBER: {
            for (std::size_t i = 0; i < pp.options.size(); ++i) {
                LegalAction act;
                act.kind = ActionKind::SELECT_NUMBER;
                act.announce_value = pp.options[i];
                act.engine_raw_code = i;
                push_action(std::move(act));
            }
            break;
        }

        case PromptType::ROCK_PAPER_SCISSORS: {
            // ygopro-core: 1=Scissors, 2=Rock, 3=Paper
            LegalAction rock;
            rock.kind = ActionKind::RPS_ROCK;
            rock.engine_raw_code = 2;
            push_action(std::move(rock));

            LegalAction paper;
            paper.kind = ActionKind::RPS_PAPER;
            paper.engine_raw_code = 3;
            push_action(std::move(paper));

            LegalAction scissors;
            scissors.kind = ActionKind::RPS_SCISSORS;
            scissors.engine_raw_code = 1;
            push_action(std::move(scissors));
            break;
        }

        case PromptType::NONE:
            break;
    }

    prompt_context_ = std::move(ctx);
}

void DuelHarnessImpl::apply_atomic_action(int32_t action_index, bool auto_resolved) {
    PendingPrompt& pp = *pending_prompt_;
    const LegalAction chosen = legal_actions_[static_cast<std::size_t>(action_index)];

    // Log replay command with deterministic pre-step state hash
    ReplayCommand cmd;
    cmd.step_index = step_index_;
    cmd.player = to_ext_player(pp.eng_player);
    cmd.action_index = action_index;
    cmd.prompt_type = pp.type;
    cmd.auto_resolved = auto_resolved;
    cmd.state_hash = compute_state_hash();
    replay_commands_.push_back(std::move(cmd));
    ++step_index_;

    switch (pp.type) {
        case PromptType::IDLE_CMD:
        case PromptType::BATTLE_CMD:
        case PromptType::SELECT_EFFECT_YN:
        case PromptType::SELECT_YES_NO:
        case PromptType::SELECT_OPTION:
        case PromptType::SELECT_POSITION:
        case PromptType::ANNOUNCE_CARD:
        case PromptType::ANNOUNCE_NUMBER:
        case PromptType::ROCK_PAPER_SCISSORS: {
            const int32_t val = static_cast<int32_t>(chosen.engine_raw_code);
            pending_prompt_.reset();
            prompt_context_.reset();
            legal_actions_.clear();
            send_response_i32(val);
            return;
        }

        case PromptType::SELECT_CHAIN: {
            const int32_t val = (chosen.kind == ActionKind::PASS_CHAIN)
                ? -1
                : static_cast<int32_t>(chosen.engine_raw_code);
            pending_prompt_.reset();
            prompt_context_.reset();
            legal_actions_.clear();
            send_response_i32(val);
            return;
        }

        case PromptType::SELECT_UNSELECT_CARD: {
            pending_prompt_.reset();
            prompt_context_.reset();
            legal_actions_.clear();
            if (chosen.kind == ActionKind::FINISH_SELECTION ||
                chosen.kind == ActionKind::CANCEL_SELECTION) {
                send_response_i32(-1);
            } else {
                const int32_t resp[2] = {1, static_cast<int32_t>(chosen.engine_raw_code)};
                send_response_bytes(resp, sizeof(resp));
            }
            return;
        }

        case PromptType::SELECT_CARD: {
            if (chosen.kind == ActionKind::CANCEL_SELECTION) {
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_i32(-1);
                return;
            }
            if (chosen.kind == ActionKind::FINISH_SELECTION) {
                const auto sel = pp.selected_indices;
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_card_indices(sel);
                return;
            }
            const uint32_t idx = static_cast<uint32_t>(chosen.engine_raw_code);
            if (chosen.kind == ActionKind::UNSELECT_CARD) {
                pp.selected_indices.erase(
                    std::remove(pp.selected_indices.begin(), pp.selected_indices.end(), idx),
                    pp.selected_indices.end());
            } else {
                pp.selected_indices.push_back(idx);
            }
            ++pp.substep_index;
            if (pp.selected_indices.size() >= pp.max_select) {
                const auto sel = pp.selected_indices;
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_card_indices(sel);
            }
            return;
        }

        case PromptType::SELECT_TRIBUTE: {
            if (chosen.kind == ActionKind::CANCEL_SELECTION) {
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_i32(-1);
                return;
            }
            if (chosen.kind == ActionKind::FINISH_SELECTION) {
                const auto sel = pp.selected_indices;
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_card_indices(sel);
                return;
            }
            const uint32_t idx = static_cast<uint32_t>(chosen.engine_raw_code);
            if (chosen.kind == ActionKind::UNSELECT_CARD) {
                pp.selected_indices.erase(
                    std::remove(pp.selected_indices.begin(), pp.selected_indices.end(), idx),
                    pp.selected_indices.end());
            } else {
                pp.selected_indices.push_back(idx);
            }
            ++pp.substep_index;
            uint32_t cur_rel = 0;
            for (uint32_t s : pp.selected_indices) {
                cur_rel += pp.candidates[s].param;
            }
            if (cur_rel >= pp.min_select &&
                (pp.selected_indices.size() >= pp.max_select ||
                 pp.selected_indices.size() == pp.candidates.size())) {
                const auto sel = pp.selected_indices;
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_card_indices(sel);
            }
            return;
        }

        case PromptType::SELECT_SUM: {
            if (chosen.kind == ActionKind::FINISH_SELECTION) {
                const auto sel = pp.selected_indices;
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_card_indices(sel);
                return;
            }
            pp.selected_indices.push_back(static_cast<uint32_t>(chosen.engine_raw_code));
            ++pp.substep_index;
            bool any_more = false;
            for (uint32_t i = 0; i < pp.candidates.size(); ++i) {
                if (std::find(pp.selected_indices.begin(), pp.selected_indices.end(), i) ==
                        pp.selected_indices.end() &&
                    can_complete_sum(pp.selected_indices, i)) {
                    any_more = true;
                    break;
                }
            }
            if (!any_more && is_valid_sum(pp.selected_indices)) {
                const auto sel = pp.selected_indices;
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_card_indices(sel);
            }
            return;
        }

        case PromptType::SELECT_PLACE:
        case PromptType::SELECT_DISFIELD: {
            const uint8_t tp = static_cast<uint8_t>((chosen.engine_raw_code >> 16) & 0xffu);
            const uint8_t loc = static_cast<uint8_t>((chosen.engine_raw_code >> 8) & 0xffu);
            const uint8_t seq = static_cast<uint8_t>(chosen.engine_raw_code & 0xffu);
            pp.selected_places.push_back({tp, loc, seq});
            ++pp.substep_index;
            if (pp.selected_places.size() >= pp.place_count) {
                std::vector<uint8_t> bytes;
                bytes.reserve(pp.selected_places.size() * 3);
                for (const auto& sp : pp.selected_places) {
                    bytes.push_back(sp[0]);
                    bytes.push_back(sp[1]);
                    bytes.push_back(sp[2]);
                }
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_bytes(bytes.data(), static_cast<uint32_t>(bytes.size()));
            }
            return;
        }

        case PromptType::SORT_CHAIN:
        case PromptType::SORT_CARD: {
            pp.selected_indices.push_back(static_cast<uint32_t>(chosen.engine_raw_code));
            ++pp.substep_index;
            if (pp.selected_indices.size() >= pp.candidates.size()) {
                std::vector<int8_t> order;
                order.reserve(pp.selected_indices.size());
                for (uint32_t idx : pp.selected_indices) {
                    order.push_back(static_cast<int8_t>(idx));
                }
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_bytes(order.data(), static_cast<uint32_t>(order.size()));
            }
            return;
        }

        case PromptType::SELECT_COUNTER: {
            const uint32_t idx = static_cast<uint32_t>(chosen.engine_raw_code);
            ++pp.counter_allocs[idx];
            ++pp.substep_index;
            uint32_t sum = 0;
            for (uint16_t c : pp.counter_allocs) {
                sum += c;
            }
            if (sum >= pp.counter_total) {
                std::vector<int16_t> resp;
                resp.reserve(pp.counter_allocs.size());
                for (uint16_t c : pp.counter_allocs) {
                    resp.push_back(static_cast<int16_t>(c));
                }
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_bytes(
                    resp.data(), static_cast<uint32_t>(resp.size() * sizeof(int16_t)));
            }
            return;
        }

        case PromptType::ANNOUNCE_RACE: {
            pp.selected_bits |= chosen.engine_raw_code;
            ++pp.substep_index;
            if (__builtin_popcountll(pp.selected_bits) >= pp.announce_count) {
                const uint64_t val = pp.selected_bits;
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_bytes(&val, sizeof(val));
            }
            return;
        }

        case PromptType::ANNOUNCE_ATTRIB: {
            pp.selected_bits |= chosen.engine_raw_code;
            ++pp.substep_index;
            if (__builtin_popcountll(pp.selected_bits) >= pp.announce_count) {
                const uint32_t val = static_cast<uint32_t>(pp.selected_bits);
                pending_prompt_.reset();
                prompt_context_.reset();
                legal_actions_.clear();
                send_response_bytes(&val, sizeof(val));
            }
            return;
        }

        case PromptType::NONE:
            return;
    }
}

void DuelHarnessImpl::send_response_bytes(const void* buf, uint32_t len) {
    OCG_DuelSetResponse(duel_.get(), buf, len);
}

void DuelHarnessImpl::send_response_i32(int32_t val) {
    OCG_DuelSetResponse(duel_.get(), &val, sizeof(val));
}

void DuelHarnessImpl::send_response_card_indices(const std::vector<uint32_t>& indices) {
    // edo9300/ygopro-core v11.0 parse_response_cards type 0 (uint32_t indices)
    std::vector<uint32_t> resp;
    resp.reserve(2 + indices.size());
    resp.push_back(0u);  // type = 0 (uint32_t array)
    resp.push_back(static_cast<uint32_t>(indices.size()));
    for (uint32_t idx : indices) {
        resp.push_back(idx);
    }
    send_response_bytes(resp.data(), static_cast<uint32_t>(resp.size() * sizeof(uint32_t)));
}

std::vector<DuelHarnessImpl::QueriedCard> DuelHarnessImpl::query_location_cards(
    uint8_t eng_player, uint32_t loc) const {
    std::vector<QueriedCard> out;
    if (!duel_) {
        return out;
    }
    OCG_QueryInfo qinfo{};
    qinfo.flags = QUERY_CODE | QUERY_POSITION | QUERY_ALIAS | QUERY_TYPE | QUERY_LEVEL |
                  QUERY_ATTRIBUTE | QUERY_RACE | QUERY_ATTACK | QUERY_DEFENSE |
                  QUERY_EQUIP_CARD | QUERY_COUNTERS | QUERY_OWNER | QUERY_STATUS |
                  QUERY_IS_PUBLIC;
    qinfo.con = eng_player;
    qinfo.loc = loc;
    qinfo.seq = 0;
    qinfo.overlay_seq = 0;

    uint32_t raw_len = 0;
    void* raw_ptr = OCG_DuelQueryLocation(duel_.get(), &raw_len, &qinfo);
    if (raw_ptr == nullptr || raw_len < sizeof(uint32_t)) {
        return out;
    }

    // Immediate memcpy to host buffer before any further OCG_* call
    std::vector<uint8_t> buf(raw_len);
    std::memcpy(buf.data(), raw_ptr, raw_len);

    ByteReader rd(buf.data(), buf.size());
    uint32_t payload_bytes = 0;
    if (!rd.read(payload_bytes)) {
        return out;
    }

    while (rd.remaining() >= sizeof(uint16_t)) {
        uint16_t block_len = 0;
        if (!rd.read(block_len)) {
            break;
        }
        if (block_len == 0) {
            out.push_back(QueriedCard{});  // Empty slot
            continue;
        }

        QueriedCard card;
        card.present = true;
        while (true) {
            if (block_len < sizeof(uint32_t) || rd.remaining() < block_len) {
                return out;
            }
            uint32_t qflag = 0;
            rd.read(qflag);
            const std::size_t body_len = block_len - sizeof(uint32_t);

            if (qflag == QUERY_END) {
                if (body_len > 0) rd.skip(body_len);
                break;
            }

            switch (qflag) {
                case QUERY_CODE:
                    rd.read(card.code);
                    break;
                case QUERY_POSITION:
                    rd.read(card.position);
                    break;
                case QUERY_ALIAS:
                    rd.read(card.alias);
                    break;
                case QUERY_TYPE:
                    rd.read(card.type);
                    break;
                case QUERY_LEVEL:
                    rd.read(card.level);
                    break;
                case QUERY_ATTRIBUTE:
                    rd.read(card.attribute);
                    break;
                case QUERY_RACE:
                    rd.read(card.race);
                    break;
                case QUERY_ATTACK:
                    rd.read(card.attack);
                    break;
                case QUERY_DEFENSE:
                    rd.read(card.defense);
                    break;
                case QUERY_EQUIP_CARD: {
                    LocInfoWire eq{};
                    if (rd.read_loc_info(eq) && eq.loc != 0) {
                        card.has_equip_target = true;
                        card.equip_con = eq.con;
                        card.equip_loc = eq.loc;
                        card.equip_seq = eq.seq;
                    }
                    break;
                }
                case QUERY_COUNTERS: {
                    uint32_t cnt_n = 0;
                    if (rd.read(cnt_n)) {
                        for (uint32_t i = 0; i < cnt_n; ++i) {
                            uint32_t packed = 0;
                            if (!rd.read(packed)) break;
                            const uint16_t ctype = static_cast<uint16_t>(packed & 0xffffu);
                            const uint16_t cval = static_cast<uint16_t>(packed >> 16);
                            if (cval > 0) {
                                card.counters[format_counter_key(ctype)] = static_cast<int32_t>(cval);
                            }
                        }
                    }
                    break;
                }
                case QUERY_OWNER:
                    rd.read(card.owner);
                    break;
                case QUERY_STATUS:
                    rd.read(card.status);
                    break;
                case QUERY_IS_PUBLIC: {
                    uint8_t pub = 0;
                    rd.read(pub);
                    card.is_public = (pub != 0);
                    break;
                }
                default:
                    rd.skip(body_len);
                    break;
            }

            if (rd.remaining() < sizeof(uint16_t)) {
                break;
            }
            rd.read(block_len);
        }
        out.push_back(std::move(card));
    }

    return out;
}

CardInstance DuelHarnessImpl::make_card_instance(
    const QueriedCard& qc,
    int32_t instance_id,
    uint8_t eng_con,
    Location schema_loc,
    int32_t sequence,
    bool redact) const {
    CardInstance ci;
    ci.instance_id = instance_id;
    ci.controller = to_ext_player(eng_con);
    ci.owner = to_ext_player(qc.owner & 1u);
    ci.location = schema_loc;
    ci.sequence = sequence;
    ci.position = engine_pos_to_schema(qc.position);
    if (schema_loc == Location::HAND || schema_loc == Location::DECK ||
        schema_loc == Location::FUSION_DECK) {
        ci.position = Position::NONE;
    }

    const bool public_flag = qc.is_public && !is_facedown_pos(ci.position) &&
                             schema_loc != Location::DECK && schema_loc != Location::FUSION_DECK &&
                             schema_loc != Location::HAND;
    const bool is_gy = (schema_loc == Location::GRAVEYARD);
    ci.is_public = redact ? false : (is_gy ? true : public_flag);

    if (redact) {
        ci.card_id = 0;
        ci.official_passcode = 0;
        ci.is_public = false;
        ci.is_token = false;
        ci.atk = 0;
        ci.defense = 0;
        ci.level = 0;
        ci.attribute = 0;
        ci.race = 0;
        ci.card_type = 0;
        ci.counters.clear();
        ci.equip_target_id = std::nullopt;
        ci.turn_set_or_summoned = 0;
        ci.attacked_this_turn = false;
        ci.can_change_position = false;
        ci.effect_negated = false;
        return ci;
    }

    ci.card_id = qc.code;
    ci.official_passcode = assets_->to_official_passcode(qc.code);
    ci.is_token = (qc.type & TYPE_TOKEN) != 0;
    ci.atk = qc.attack;
    ci.defense = qc.defense;
    ci.level = static_cast<int32_t>(qc.level & 0xffu);
    ci.attribute = qc.attribute;
    ci.race = qc.race;
    ci.card_type = qc.type;
    ci.counters = qc.counters;
    if (qc.has_equip_target) {
        ci.equip_target_id = lookup_instance_id(qc.equip_con, qc.equip_loc, qc.equip_seq);
    }
    if (auto it = instance_turn_entered_field_.find(instance_id);
        it != instance_turn_entered_field_.end()) {
        ci.turn_set_or_summoned = it->second;
    }
    ci.attacked_this_turn = attacked_instances_this_turn_.count(instance_id) > 0;
    ci.can_change_position = repositionable_instances_.count(instance_id) > 0;
    ci.effect_negated = (qc.status & STATUS_DISABLED) != 0;
    return ci;
}

PlayerState DuelHarnessImpl::build_state(ViewMode mode, uint8_t perspective_ext) const {
    const bool is_player_view = (mode == ViewMode::PLAYER);
    const uint8_t self_eng = to_eng_player(perspective_ext);
    const uint8_t opp_eng = static_cast<uint8_t>(1u - self_eng);

    PlayerState ps;
    ps.schema_version = std::string(SCHEMA_VERSION);
    ps.view_mode = mode;
    ps.duel_id = duel_id_;
    ps.step_index = step_index_;
    ps.perspective_player = perspective_ext;
    ps.turn_player = to_ext_player(eng_turn_player_);
    ps.turn_count = turn_count_;
    ps.phase = phase_;
    ps.is_first_turn = (turn_count_ <= 1);
    ps.normal_summon_remaining = normal_summon_remaining_;

    auto populate_board = [&](uint8_t eng_p, bool is_self, PlayerBoardState& board) {
        board.lp = std::max<int32_t>(0, eng_lp_[eng_p]);
        board.deck_count = static_cast<int32_t>(
            OCG_DuelQueryCount(duel_.get(), eng_p, LOCATION_DECK));
        board.fusion_deck_count = static_cast<int32_t>(
            OCG_DuelQueryCount(duel_.get(), eng_p, LOCATION_EXTRA));
        board.hand_count = static_cast<int32_t>(
            OCG_DuelQueryCount(duel_.get(), eng_p, LOCATION_HAND));

        if (pending_prompt_.has_value()) {
            board.has_priority = (pending_prompt_->eng_player == eng_p);
        } else {
            board.has_priority = (eng_turn_player_ == eng_p);
        }

        // Monster Zones (0..4)
        const auto mzones = query_location_cards(eng_p, LOCATION_MZONE);
        for (std::size_t i = 0; i < MONSTER_ZONE_COUNT && i < mzones.size(); ++i) {
            if (!mzones[i].present) {
                board.monster_zones[i] = std::nullopt;
                continue;
            }
            const int32_t iid = mzone_ids_[eng_p][i];
            const Position pos = engine_pos_to_schema(mzones[i].position);
            const bool hidden = !is_self && is_player_view &&
                                (!mzones[i].is_public || is_facedown_pos(pos));
            board.monster_zones[i] = make_card_instance(
                mzones[i], iid, eng_p, Location::MONSTER_ZONE, static_cast<int32_t>(i), hidden);
        }

        // Spell/Trap Zones (0..4) + Field Zone (slot 5)
        const auto szones = query_location_cards(eng_p, LOCATION_SZONE);
        for (std::size_t i = 0; i < SPELL_TRAP_ZONE_COUNT && i < szones.size(); ++i) {
            if (!szones[i].present) {
                board.spell_trap_zones[i] = std::nullopt;
                continue;
            }
            const int32_t iid = szone_ids_[eng_p][i];
            const Position pos = engine_pos_to_schema(szones[i].position);
            const bool hidden = !is_self && is_player_view &&
                                (!szones[i].is_public || is_facedown_pos(pos));
            board.spell_trap_zones[i] = make_card_instance(
                szones[i], iid, eng_p, Location::SPELL_TRAP_ZONE, static_cast<int32_t>(i), hidden);
        }
        if (szones.size() > 5 && szones[5].present) {
            const int32_t iid = szone_ids_[eng_p][5];
            const Position pos = engine_pos_to_schema(szones[5].position);
            const bool hidden = !is_self && is_player_view &&
                                (!szones[5].is_public || is_facedown_pos(pos));
            board.field_zone = make_card_instance(
                szones[5], iid, eng_p, Location::FIELD_ZONE, 0, hidden);
        } else {
            board.field_zone = std::nullopt;
        }

        // Hand
        const auto hand = query_location_cards(eng_p, LOCATION_HAND);
        board.hand.reserve(hand.size());
        for (std::size_t i = 0; i < hand.size(); ++i) {
            if (!hand[i].present) continue;
            const int32_t iid = (i < hand_ids_[eng_p].size()) ? hand_ids_[eng_p][i] : 0;
            const bool redact_hand = !is_self && is_player_view;
            board.hand.push_back(make_card_instance(
                hand[i], iid, eng_p, Location::HAND, static_cast<int32_t>(i), redact_hand));
        }

        // Graveyard (always public)
        const auto gy = query_location_cards(eng_p, LOCATION_GRAVE);
        board.graveyard.reserve(gy.size());
        for (std::size_t i = 0; i < gy.size(); ++i) {
            if (!gy[i].present) continue;
            const int32_t iid = (i < grave_ids_[eng_p].size()) ? grave_ids_[eng_p][i] : 0;
            board.graveyard.push_back(make_card_instance(
                gy[i], iid, eng_p, Location::GRAVEYARD, static_cast<int32_t>(i), false));
        }

        // Banished
        const auto rem = query_location_cards(eng_p, LOCATION_REMOVED);
        board.banished.reserve(rem.size());
        for (std::size_t i = 0; i < rem.size(); ++i) {
            if (!rem[i].present) continue;
            const int32_t iid = (i < banished_ids_[eng_p].size()) ? banished_ids_[eng_p][i] : 0;
            const Position pos = engine_pos_to_schema(rem[i].position);
            const bool hidden = !is_self && is_player_view &&
                                (!rem[i].is_public || is_facedown_pos(pos));
            board.banished.push_back(make_card_instance(
                rem[i], iid, eng_p, Location::BANISHED, static_cast<int32_t>(i), hidden));
        }

        // Fusion Deck (visible to self & GodView; MUST be empty for opponent in PlayerView)
        if (!is_player_view || is_self) {
            const auto ex = query_location_cards(eng_p, LOCATION_EXTRA);
            board.fusion_deck.reserve(ex.size());
            for (std::size_t i = 0; i < ex.size(); ++i) {
                if (!ex[i].present) continue;
                const int32_t iid = (i < extra_ids_[eng_p].size()) ? extra_ids_[eng_p][i] : 0;
                board.fusion_deck.push_back(make_card_instance(
                    ex[i], iid, eng_p, Location::FUSION_DECK, static_cast<int32_t>(i), false));
            }
        }

        // Main Deck (MUST be empty for both players in PlayerView; populated only in GodView)
        if (!is_player_view) {
            const auto dk = query_location_cards(eng_p, LOCATION_DECK);
            board.deck.reserve(dk.size());
            for (std::size_t i = 0; i < dk.size(); ++i) {
                if (!dk[i].present) continue;
                const int32_t iid = (i < deck_ids_[eng_p].size()) ? deck_ids_[eng_p][i] : 0;
                board.deck.push_back(make_card_instance(
                    dk[i], iid, eng_p, Location::DECK, static_cast<int32_t>(i), false));
            }
        }
    };

    populate_board(self_eng, true, ps.self_state);
    populate_board(opp_eng, false, ps.opponent_state);

    ps.chain_stack = chain_stack_;
    ps.used_opt_card_ids = used_opt_card_ids_;

    // Known opponent hand & unknown_hand_count invariant:
    // opponent_state.hand_count == len(known_opponent_hand) + unknown_hand_count
    const auto& opp_known = known_hand_[opp_eng];
    const int32_t opp_hc = ps.opponent_state.hand_count;
    for (std::size_t i = 0; i < opp_known.size() && static_cast<int32_t>(i) < opp_hc; ++i) {
        RevealedCard rc;
        rc.card_id = opp_known[i].card_id;
        rc.official_passcode = opp_known[i].official_passcode;
        rc.revealed_turn = opp_known[i].revealed_turn;
        rc.reason = opp_known[i].reason;
        ps.known_opponent_hand.push_back(std::move(rc));
    }
    ps.unknown_hand_count = std::max<int32_t>(
        0, opp_hc - static_cast<int32_t>(ps.known_opponent_hand.size()));

    // Recent events (redact opponent hidden draw/move card_ids in PlayerView)
    ps.recent_events.reserve(recent_events_.size());
    for (const auto& ev : recent_events_) {
        DuelEvent copy = ev;
        if (is_player_view && copy.player != perspective_ext) {
            const bool hidden_dest = (copy.to_location == Location::HAND ||
                                      copy.to_location == Location::DECK ||
                                      copy.to_location == Location::FUSION_DECK);
            const bool hidden_src = (copy.from_location == Location::HAND ||
                                     copy.from_location == Location::DECK ||
                                     copy.from_location == Location::FUSION_DECK ||
                                     copy.from_location == Location::UNKNOWN);
            if (copy.event_type == "DRAW" || (hidden_src && hidden_dest)) {
                copy.card_id = 0;
            }
        }
        ps.recent_events.push_back(std::move(copy));
    }

    ps.prompt = prompt_context_;
    return ps;
}

PlayerState DuelHarnessImpl::get_player_state(uint8_t perspective_player) const {
    if (!active_ || !duel_) {
        throw std::runtime_error("DuelHarness is not initialized; call reset() first");
    }
    if (perspective_player > 1) {
        throw std::invalid_argument("perspective_player must be 0 or 1");
    }
    return build_state(ViewMode::PLAYER, perspective_player);
}

PlayerState DuelHarnessImpl::get_god_state() const {
    if (!active_ || !duel_) {
        throw std::runtime_error("DuelHarness is not initialized; call reset() first");
    }
    return build_state(ViewMode::GOD, 0);
}

std::vector<LegalAction> DuelHarnessImpl::get_legal_actions() const {
    if (!active_ || !duel_) {
        throw std::runtime_error("DuelHarness is not initialized; call reset() first");
    }
    if (done_ || !prompt_context_.has_value()) {
        return {};
    }
    return legal_actions_;
}

Replay DuelHarnessImpl::export_replay() const {
    Replay r;
    r.schema_version = std::string(SCHEMA_VERSION);
    r.duel_format = std::string(DEFAULT_FORMAT_ID);
    r.core_commit_sha = assets_->core_commit_sha();
    r.assets_manifest_hash = assets_->assets_manifest_hash();
    r.duel_flags_hex = "0x7f80d072c";
    r.rng_seed = rng_seed_;
    r.decks = original_decks_;
    r.starting_player = starting_player_;
    r.commands = replay_commands_;
    r.result = result_;
    if (!done_) {
        r.result.reason = DuelResultReason::IN_PROGRESS;
        r.result.total_turns = turn_count_;
        r.result.total_agent_steps = agent_steps_;
        r.result.final_lp = {
            std::max<int32_t>(0, eng_lp_[to_eng_player(0)]),
            std::max<int32_t>(0, eng_lp_[to_eng_player(1)]),
        };
    }
    return r;
}

StepOutcome DuelHarnessImpl::restore_snapshot(
    const Replay& replay, std::optional<int32_t> up_to_step) {
    StepOutcome out = reset(replay.decks, replay.rng_seed, replay.starting_player);
    const int32_t limit = up_to_step.value_or(static_cast<int32_t>(replay.commands.size()));

    for (const auto& cmd : replay.commands) {
        if (cmd.step_index >= limit) {
            break;
        }
        if (cmd.auto_resolved) {
            // Auto-resolved substeps are replayed internally during reset()/step().
            continue;
        }
        if (out.done) {
            break;
        }
        out = step(cmd.action_index);
    }
    return out;
}

// ---------------------------------------------------------------------------
// Zone Instance Tracking & Bookkeeping Helpers
// ---------------------------------------------------------------------------

std::optional<int32_t> DuelHarnessImpl::lookup_instance_id(
    uint8_t eng_con, uint8_t eng_loc, uint32_t eng_seq) const noexcept {
    if (eng_con > 1) {
        return std::nullopt;
    }
    if (eng_loc & LOCATION_FZONE) {
        const int32_t iid = szone_ids_[eng_con][5];
        return (iid > 0) ? std::optional<int32_t>(iid) : std::nullopt;
    }
    switch (eng_loc) {
        case LOCATION_DECK:
            if (eng_seq < deck_ids_[eng_con].size()) return deck_ids_[eng_con][eng_seq];
            break;
        case LOCATION_HAND:
            if (eng_seq < hand_ids_[eng_con].size()) return hand_ids_[eng_con][eng_seq];
            break;
        case LOCATION_GRAVE:
            if (eng_seq < grave_ids_[eng_con].size()) return grave_ids_[eng_con][eng_seq];
            break;
        case LOCATION_REMOVED:
            if (eng_seq < banished_ids_[eng_con].size()) return banished_ids_[eng_con][eng_seq];
            break;
        case LOCATION_EXTRA:
            if (eng_seq < extra_ids_[eng_con].size()) return extra_ids_[eng_con][eng_seq];
            break;
        case LOCATION_MZONE:
            if (eng_seq < mzone_ids_[eng_con].size() && mzone_ids_[eng_con][eng_seq] > 0) {
                return mzone_ids_[eng_con][eng_seq];
            }
            break;
        case LOCATION_SZONE:
            if (eng_seq < szone_ids_[eng_con].size() && szone_ids_[eng_con][eng_seq] > 0) {
                return szone_ids_[eng_con][eng_seq];
            }
            break;
        default:
            break;
    }
    return std::nullopt;
}

void DuelHarnessImpl::on_card_moved(
    uint32_t code,
    uint8_t prev_con,
    uint8_t prev_loc,
    uint32_t prev_seq,
    uint32_t /*prev_pos*/,
    uint8_t cur_con,
    uint8_t cur_loc,
    uint32_t cur_seq,
    uint32_t /*cur_pos*/) {
    int32_t iid = 0;

    // Remove from source zone
    if (prev_con <= 1 && prev_loc != 0) {
        auto pop_vec = [&](std::vector<int32_t>& vec, uint32_t seq) {
            if (seq < vec.size()) {
                iid = vec[seq];
                vec.erase(vec.begin() + static_cast<std::ptrdiff_t>(seq));
            }
        };
        if (prev_loc == LOCATION_DECK) {
            pop_vec(deck_ids_[prev_con], prev_seq);
        } else if (prev_loc == LOCATION_HAND) {
            pop_vec(hand_ids_[prev_con], prev_seq);
            remove_known_hand_card(prev_con, iid);
            if (iid == 0 && code != 0) {
                // Fallback match by card_id if hand was shuffled
                auto& kh = known_hand_[prev_con];
                auto it = std::find_if(kh.begin(), kh.end(), [code](const KnownHandEntry& e) {
                    return e.card_id == code;
                });
                if (it != kh.end()) kh.erase(it);
            }
        } else if (prev_loc == LOCATION_GRAVE) {
            pop_vec(grave_ids_[prev_con], prev_seq);
        } else if (prev_loc == LOCATION_REMOVED) {
            pop_vec(banished_ids_[prev_con], prev_seq);
        } else if (prev_loc == LOCATION_EXTRA) {
            pop_vec(extra_ids_[prev_con], prev_seq);
        } else if (prev_loc == LOCATION_MZONE && prev_seq < mzone_ids_[prev_con].size()) {
            iid = mzone_ids_[prev_con][prev_seq];
            mzone_ids_[prev_con][prev_seq] = 0;
        } else if (prev_loc == LOCATION_SZONE && prev_seq < szone_ids_[prev_con].size()) {
            iid = szone_ids_[prev_con][prev_seq];
            szone_ids_[prev_con][prev_seq] = 0;
        }
    }

    if (iid == 0) {
        iid = alloc_instance_id();
    }

    // Insert into destination zone
    if (cur_con <= 1 && cur_loc != 0) {
        auto insert_vec = [&](std::vector<int32_t>& vec, uint32_t seq) {
            if (seq <= vec.size()) {
                vec.insert(vec.begin() + static_cast<std::ptrdiff_t>(seq), iid);
            } else {
                vec.push_back(iid);
            }
        };
        if (cur_loc == LOCATION_DECK) {
            insert_vec(deck_ids_[cur_con], cur_seq);
        } else if (cur_loc == LOCATION_HAND) {
            insert_vec(hand_ids_[cur_con], cur_seq);
        } else if (cur_loc == LOCATION_GRAVE) {
            insert_vec(grave_ids_[cur_con], cur_seq);
        } else if (cur_loc == LOCATION_REMOVED) {
            insert_vec(banished_ids_[cur_con], cur_seq);
        } else if (cur_loc == LOCATION_EXTRA) {
            insert_vec(extra_ids_[cur_con], cur_seq);
        } else if (cur_loc == LOCATION_MZONE && cur_seq < mzone_ids_[cur_con].size()) {
            mzone_ids_[cur_con][cur_seq] = iid;
            instance_turn_entered_field_[iid] = turn_count_;
        } else if (cur_loc == LOCATION_SZONE && cur_seq < szone_ids_[cur_con].size()) {
            szone_ids_[cur_con][cur_seq] = iid;
            instance_turn_entered_field_[iid] = turn_count_;
        }
    }
}

void DuelHarnessImpl::on_cards_swapped(
    uint8_t con1, uint8_t loc1, uint32_t seq1,
    uint8_t con2, uint8_t loc2, uint32_t seq2) {
    if (con1 > 1 || con2 > 1) return;
    int32_t* p1 = nullptr;
    int32_t* p2 = nullptr;
    if (loc1 == LOCATION_MZONE && seq1 < mzone_ids_[con1].size()) p1 = &mzone_ids_[con1][seq1];
    if (loc1 == LOCATION_SZONE && seq1 < szone_ids_[con1].size()) p1 = &szone_ids_[con1][seq1];
    if (loc2 == LOCATION_MZONE && seq2 < mzone_ids_[con2].size()) p2 = &mzone_ids_[con2][seq2];
    if (loc2 == LOCATION_SZONE && seq2 < szone_ids_[con2].size()) p2 = &szone_ids_[con2][seq2];
    if (p1 && p2) {
        std::swap(*p1, *p2);
    }
}

void DuelHarnessImpl::record_known_hand_card(
    uint8_t eng_owner, int32_t instance_id, uint32_t goat_code, const std::string& reason) {
    if (eng_owner > 1 || goat_code == 0) return;
    auto& vec = known_hand_[eng_owner];
    if (instance_id != 0) {
        for (const auto& e : vec) {
            if (e.instance_id == instance_id) return;
        }
    }
    KnownHandEntry entry;
    entry.instance_id = instance_id;
    entry.card_id = goat_code;
    entry.official_passcode = assets_->to_official_passcode(goat_code);
    entry.revealed_turn = turn_count_;
    entry.reason = reason;
    vec.push_back(std::move(entry));
}

void DuelHarnessImpl::remove_known_hand_card(uint8_t eng_owner, int32_t instance_id) {
    if (eng_owner > 1 || instance_id == 0) return;
    auto& vec = known_hand_[eng_owner];
    auto it = std::find_if(vec.begin(), vec.end(), [instance_id](const KnownHandEntry& e) {
        return e.instance_id == instance_id;
    });
    if (it != vec.end()) {
        vec.erase(it);
    }
}

void DuelHarnessImpl::sync_zone_sizes_from_engine() {
    if (!duel_) return;
    for (uint8_t p = 0; p < 2; ++p) {
        auto sync_vec = [&](std::vector<int32_t>& ids, uint32_t loc) {
            const uint32_t cnt = OCG_DuelQueryCount(duel_.get(), p, loc);
            while (ids.size() < cnt) ids.push_back(alloc_instance_id());
            if (ids.size() > cnt) ids.resize(cnt);
        };
        sync_vec(deck_ids_[p], LOCATION_DECK);
        sync_vec(hand_ids_[p], LOCATION_HAND);
        sync_vec(grave_ids_[p], LOCATION_GRAVE);
        sync_vec(banished_ids_[p], LOCATION_REMOVED);
        sync_vec(extra_ids_[p], LOCATION_EXTRA);

        const auto mz = query_location_cards(p, LOCATION_MZONE);
        for (std::size_t i = 0; i < mzone_ids_[p].size() && i < mz.size(); ++i) {
            if (mz[i].present && mzone_ids_[p][i] == 0) mzone_ids_[p][i] = alloc_instance_id();
            if (!mz[i].present) mzone_ids_[p][i] = 0;
        }
        const auto sz = query_location_cards(p, LOCATION_SZONE);
        for (std::size_t i = 0; i < szone_ids_[p].size() && i < sz.size(); ++i) {
            if (sz[i].present && szone_ids_[p][i] == 0) szone_ids_[p][i] = alloc_instance_id();
            if (!sz[i].present) szone_ids_[p][i] = 0;
        }
        if (known_hand_[p].size() > hand_ids_[p].size()) {
            known_hand_[p].resize(hand_ids_[p].size());
        }
    }
}

void DuelHarnessImpl::push_event(DuelEvent ev) {
    if (recent_events_.size() >= MAX_RECENT_EVENTS) {
        recent_events_.erase(recent_events_.begin());
    }
    recent_events_.push_back(std::move(ev));
}

std::string DuelHarnessImpl::compute_state_hash() const {
    uint64_t h = 14695981039346656037ULL;
    fnv1a_mix(h, static_cast<uint64_t>(turn_count_));
    fnv1a_mix(h, static_cast<uint64_t>(phase_));
    fnv1a_mix(h, static_cast<uint64_t>(eng_turn_player_));
    fnv1a_mix(h, static_cast<uint64_t>(eng_lp_[0]));
    fnv1a_mix(h, static_cast<uint64_t>(eng_lp_[1]));
    fnv1a_mix(h, static_cast<uint64_t>(chain_stack_.size()));
    for (uint8_t p = 0; p < 2; ++p) {
        fnv1a_mix(h, OCG_DuelQueryCount(duel_.get(), p, LOCATION_DECK));
        fnv1a_mix(h, OCG_DuelQueryCount(duel_.get(), p, LOCATION_HAND));
        fnv1a_mix(h, OCG_DuelQueryCount(duel_.get(), p, LOCATION_GRAVE));
        fnv1a_mix(h, OCG_DuelQueryCount(duel_.get(), p, LOCATION_REMOVED));
        fnv1a_mix(h, OCG_DuelQueryCount(duel_.get(), p, LOCATION_EXTRA));
        for (const auto& c : query_location_cards(p, LOCATION_MZONE)) {
            fnv1a_mix(h, c.present ? c.code : 0u);
            fnv1a_mix(h, c.present ? c.position : 0u);
        }
        for (const auto& c : query_location_cards(p, LOCATION_SZONE)) {
            fnv1a_mix(h, c.present ? c.code : 0u);
            fnv1a_mix(h, c.present ? c.position : 0u);
        }
    }
    return format_hex64(h);
}

void DuelHarnessImpl::finish_duel(
    std::optional<uint8_t> ext_winner, DuelResultReason reason) {
    done_ = true;
    pending_prompt_.reset();
    prompt_context_.reset();
    legal_actions_.clear();
    result_.winner = ext_winner;
    result_.reason = reason;
    result_.total_turns = turn_count_;
    result_.total_agent_steps = agent_steps_;
    result_.final_lp = {
        std::max<int32_t>(0, eng_lp_[to_eng_player(0)]),
        std::max<int32_t>(0, eng_lp_[to_eng_player(1)]),
    };
}

bool DuelHarnessImpl::is_valid_sum(const std::vector<uint32_t>& selected) const {
    const PendingPrompt& pp = *pending_prompt_;
    if (pp.sum_mode == 0) {
        if (selected.size() < pp.min_select || selected.size() > pp.max_select) {
            return false;
        }
        std::vector<int32_t> oparam;
        oparam.reserve(pp.must_candidates.size() + selected.size());
        for (const auto& c : pp.must_candidates) oparam.push_back(static_cast<int32_t>(c.param));
        for (uint32_t idx : selected) oparam.push_back(static_cast<int32_t>(pp.candidates[idx].param));
        return select_sum_check_exact(oparam, 0, static_cast<int32_t>(pp.sum_target));
    } else {
        int32_t sum = 0, mx = 0, mn = 0x7fffffff;
        auto add_card = [&](uint32_t param) {
            const int32_t op = static_cast<int32_t>(param);
            const int32_t o1 = op & 0xffff;
            const int32_t o2 = op >> 16;
            const int32_t ms = (o2 && o2 < o1) ? o2 : o1;
            sum += ms;
            mx += (o2 > o1) ? o2 : o1;
            if (ms < mn) mn = ms;
        };
        for (const auto& c : pp.must_candidates) add_card(c.param);
        for (uint32_t idx : selected) add_card(pp.candidates[idx].param);
        return mx >= static_cast<int32_t>(pp.sum_target) &&
               (sum - mn) < static_cast<int32_t>(pp.sum_target);
    }
}

bool DuelHarnessImpl::can_complete_sum(
    const std::vector<uint32_t>& selected, std::size_t extra_candidate) const {
    const PendingPrompt& pp = *pending_prompt_;
    std::vector<uint32_t> next_sel = selected;
    next_sel.push_back(static_cast<uint32_t>(extra_candidate));
    if (pp.sum_mode == 0 && next_sel.size() > pp.max_select) {
        return false;
    }
    if (is_valid_sum(next_sel)) {
        return true;
    }
    // Depth-bounded DFS check if remaining candidates can reach a valid sum
    std::vector<uint32_t> rem;
    for (uint32_t i = 0; i < pp.candidates.size(); ++i) {
        if (std::find(next_sel.begin(), next_sel.end(), i) == next_sel.end()) {
            rem.push_back(i);
        }
    }
    int32_t budget = 1024;
    auto dfs = [&](auto&& self, std::size_t pos) -> bool {
        if (--budget <= 0) return true;  // Conservative fallback on very large candidate pools
        if (is_valid_sum(next_sel)) return true;
        if (pp.sum_mode == 0 && next_sel.size() >= pp.max_select) return false;
        for (std::size_t i = pos; i < rem.size(); ++i) {
            next_sel.push_back(rem[i]);
            if (self(self, i + 1)) {
                next_sel.pop_back();
                return true;
            }
            next_sel.pop_back();
        }
        return false;
    };
    return dfs(dfs, 0);
}

bool DuelHarnessImpl::eval_announce_card_opcodes(
    const CardRecord& cd, const std::vector<uint64_t>& opcodes) const {
    if (opcodes.empty()) {
        return true;
    }
    std::stack<int64_t> st;
    bool alias = false;
    bool token = false;

    auto bin_op = [&](auto fn) {
        if (st.size() >= 2) {
            const int64_t rhs = st.top(); st.pop();
            const int64_t lhs = st.top(); st.pop();
            st.push(fn(lhs, rhs));
        }
    };
    auto un_op = [&](auto fn) {
        if (!st.empty()) {
            const int64_t v = st.top(); st.pop();
            st.push(fn(v));
        }
    };

    for (uint64_t op : opcodes) {
        switch (op) {
            case OPCODE_ADD: bin_op([](int64_t a, int64_t b) { return a + b; }); break;
            case OPCODE_SUB: bin_op([](int64_t a, int64_t b) { return a - b; }); break;
            case OPCODE_MUL: bin_op([](int64_t a, int64_t b) { return a * b; }); break;
            case OPCODE_DIV: bin_op([](int64_t a, int64_t b) { return b ? a / b : 0; }); break;
            case OPCODE_AND: bin_op([](int64_t a, int64_t b) { return (a && b) ? 1 : 0; }); break;
            case OPCODE_OR: bin_op([](int64_t a, int64_t b) { return (a || b) ? 1 : 0; }); break;
            case OPCODE_NEG: un_op([](int64_t v) { return -v; }); break;
            case OPCODE_NOT: un_op([](int64_t v) { return !v ? 1 : 0; }); break;
            case OPCODE_BAND: bin_op([](int64_t a, int64_t b) { return a & b; }); break;
            case OPCODE_BOR: bin_op([](int64_t a, int64_t b) { return a | b; }); break;
            case OPCODE_BXOR: bin_op([](int64_t a, int64_t b) { return a ^ b; }); break;
            case OPCODE_BNOT: un_op([](int64_t v) { return ~v; }); break;
            case OPCODE_LSHIFT: bin_op([](int64_t a, int64_t b) { return a << b; }); break;
            case OPCODE_RSHIFT: bin_op([](int64_t a, int64_t b) { return a >> b; }); break;
            case OPCODE_ISCODE:
                un_op([&](int64_t v) { return cd.code == static_cast<uint32_t>(v) ? 1 : 0; });
                break;
            case OPCODE_ISTYPE:
                un_op([&](int64_t v) { return (cd.type & static_cast<uint32_t>(v)) ? 1 : 0; });
                break;
            case OPCODE_ISRACE:
                un_op([&](int64_t v) { return (cd.race & static_cast<uint64_t>(v)) ? 1 : 0; });
                break;
            case OPCODE_ISATTRIBUTE:
                un_op([&](int64_t v) { return (cd.attribute & static_cast<uint32_t>(v)) ? 1 : 0; });
                break;
            case OPCODE_GETCODE: st.push(static_cast<int64_t>(cd.code)); break;
            case OPCODE_GETTYPE: st.push(static_cast<int64_t>(cd.type)); break;
            case OPCODE_GETRACE: st.push(static_cast<int64_t>(cd.race)); break;
            case OPCODE_GETATTRIBUTE: st.push(static_cast<int64_t>(cd.attribute)); break;
            case OPCODE_ISSETCARD: {
                if (!st.empty()) {
                    const int32_t sc_arg = static_cast<int32_t>(st.top());
                    st.pop();
                    const uint16_t settype = static_cast<uint16_t>(sc_arg & 0xfff);
                    const uint16_t setsub = static_cast<uint16_t>(sc_arg & 0xf000);
                    bool found = false;
                    for (uint16_t sc : cd.setcodes) {
                        if (sc == 0) break;
                        if ((sc & 0xfff) == settype && (sc & 0xf000 & setsub) == setsub) {
                            found = true;
                            break;
                        }
                    }
                    st.push(found ? 1 : 0);
                }
                break;
            }
            case OPCODE_ALLOW_ALIASES: alias = true; break;
            case OPCODE_ALLOW_TOKENS: token = true; break;
            default: st.push(static_cast<int64_t>(op)); break;
        }
    }
    if (st.size() != 1 || st.top() == 0) {
        return false;
    }
    const bool is_tok = (cd.type & (TYPE_MONSTER | TYPE_TOKEN)) == (TYPE_MONSTER | TYPE_TOKEN);
    return (alias || cd.alias == 0) && (token || !is_tok);
}

}  // namespace ygo_goat::core
