#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <array>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <optional>
#include <string>
#include <unordered_map>
#include <vector>

#include "asset_store.hpp"
#include "duel_harness.hpp"
#include "ygo_goat/schema.hpp"

namespace py = pybind11;
using namespace ygo_goat::core;
using namespace ygo_goat::schema;

namespace {

// Convert C++ schema structs directly into JSON-compatible py::dict payloads
// so Python `ygo_goat_core.schema.from_dict()` builds canonical Python dataclasses
// with zero duplicate enum/class definitions across the C++/Python boundary.

py::dict card_instance_to_py(const CardInstance& c) {
    py::dict d;
    d["instance_id"] = c.instance_id;
    d["card_id"] = c.card_id;
    d["official_passcode"] = c.official_passcode;
    d["controller"] = c.controller;
    d["owner"] = c.owner;
    d["location"] = std::string(to_string(c.location));
    d["sequence"] = c.sequence;
    d["position"] = std::string(to_string(c.position));
    d["is_public"] = c.is_public;
    d["is_token"] = c.is_token;
    d["atk"] = c.atk;
    d["defense"] = c.defense;
    d["level"] = c.level;
    d["attribute"] = c.attribute;
    d["race"] = c.race;
    d["card_type"] = c.card_type;
    py::dict counters;
    for (const auto& [k, v] : c.counters) {
        counters[py::str(k)] = v;
    }
    d["counters"] = counters;
    d["equip_target_id"] = c.equip_target_id.has_value() ? py::cast(*c.equip_target_id) : py::none();
    d["turn_set_or_summoned"] = c.turn_set_or_summoned;
    d["attacked_this_turn"] = c.attacked_this_turn;
    d["can_change_position"] = c.can_change_position;
    d["effect_negated"] = c.effect_negated;
    return d;
}

py::dict board_state_to_py(const PlayerBoardState& b) {
    py::dict d;
    d["lp"] = b.lp;
    d["deck_count"] = b.deck_count;
    d["fusion_deck_count"] = b.fusion_deck_count;
    d["hand_count"] = b.hand_count;
    d["has_priority"] = b.has_priority;

    py::list mzones;
    for (const auto& slot : b.monster_zones) {
        mzones.append(slot.has_value() ? py::object(card_instance_to_py(*slot)) : py::none());
    }
    d["monster_zones"] = mzones;

    py::list szones;
    for (const auto& slot : b.spell_trap_zones) {
        szones.append(slot.has_value() ? py::object(card_instance_to_py(*slot)) : py::none());
    }
    d["spell_trap_zones"] = szones;

    d["field_zone"] = b.field_zone.has_value()
        ? py::object(card_instance_to_py(*b.field_zone))
        : py::none();

    auto list_cards = [](const std::vector<CardInstance>& vec) {
        py::list lst;
        for (const auto& c : vec) lst.append(card_instance_to_py(c));
        return lst;
    };
    d["hand"] = list_cards(b.hand);
    d["graveyard"] = list_cards(b.graveyard);
    d["banished"] = list_cards(b.banished);
    d["fusion_deck"] = list_cards(b.fusion_deck);
    d["deck"] = list_cards(b.deck);
    return d;
}

py::dict chain_link_to_py(const ChainLink& cl) {
    py::dict d;
    d["chain_index"] = cl.chain_index;
    d["triggering_player"] = cl.triggering_player;
    d["instance_id"] = cl.instance_id.has_value() ? py::cast(*cl.instance_id) : py::none();
    d["card_id"] = cl.card_id;
    d["official_passcode"] = cl.official_passcode;
    d["effect_desc_id"] = cl.effect_desc_id;
    d["location"] = std::string(to_string(cl.location));
    d["sequence"] = cl.sequence;
    d["target_instance_ids"] = cl.target_instance_ids;
    d["negated"] = cl.negated;
    return d;
}

py::dict prompt_context_to_py(const PromptContext& pc) {
    py::dict d;
    d["prompt_type"] = std::string(to_string(pc.prompt_type));
    d["acting_player"] = pc.acting_player;
    d["reason_card_id"] = pc.reason_card_id;
    d["reason_desc_id"] = pc.reason_desc_id;
    d["substep_index"] = pc.substep_index;
    d["min_select"] = pc.min_select;
    d["max_select"] = pc.max_select;
    d["selected_instance_ids"] = pc.selected_instance_ids;
    d["can_finish"] = pc.can_finish;
    d["can_cancel"] = pc.can_cancel;
    return d;
}

py::dict player_state_to_py(const PlayerState& ps) {
    py::dict d;
    d["schema_version"] = ps.schema_version;
    d["view_mode"] = std::string(to_string(ps.view_mode));
    d["duel_id"] = ps.duel_id;
    d["step_index"] = ps.step_index;
    d["perspective_player"] = ps.perspective_player;
    d["turn_player"] = ps.turn_player;
    d["turn_count"] = ps.turn_count;
    d["phase"] = std::string(to_string(ps.phase));
    d["is_first_turn"] = ps.is_first_turn;
    d["normal_summon_remaining"] = ps.normal_summon_remaining;
    d["self_state"] = board_state_to_py(ps.self_state);
    d["opponent_state"] = board_state_to_py(ps.opponent_state);

    py::list chains;
    for (const auto& cl : ps.chain_stack) chains.append(chain_link_to_py(cl));
    d["chain_stack"] = chains;

    d["used_opt_card_ids"] = ps.used_opt_card_ids;

    py::list known;
    for (const auto& rc : ps.known_opponent_hand) {
        py::dict rd;
        rd["card_id"] = rc.card_id;
        rd["official_passcode"] = rc.official_passcode;
        rd["revealed_turn"] = rc.revealed_turn;
        rd["reason"] = rc.reason;
        known.append(rd);
    }
    d["known_opponent_hand"] = known;
    d["unknown_hand_count"] = ps.unknown_hand_count;

    py::list events;
    for (const auto& ev : ps.recent_events) {
        py::dict ed;
        ed["event_type"] = ev.event_type;
        ed["turn_count"] = ev.turn_count;
        ed["phase"] = std::string(to_string(ev.phase));
        ed["player"] = ev.player;
        ed["card_id"] = ev.card_id;
        ed["instance_id"] = ev.instance_id.has_value() ? py::cast(*ev.instance_id) : py::none();
        ed["from_location"] = std::string(to_string(ev.from_location));
        ed["to_location"] = std::string(to_string(ev.to_location));
        ed["value"] = ev.value;
        events.append(ed);
    }
    d["recent_events"] = events;
    d["prompt"] = ps.prompt.has_value()
        ? py::object(prompt_context_to_py(*ps.prompt))
        : py::none();
    return d;
}

py::dict legal_action_to_py(const LegalAction& act) {
    py::dict d;
    d["action_index"] = act.action_index;
    d["kind"] = std::string(to_string(act.kind));
    d["source_instance_id"] = act.source_instance_id.has_value()
        ? py::cast(*act.source_instance_id)
        : py::none();
    d["source_card_id"] = act.source_card_id;
    d["source_location"] = std::string(to_string(act.source_location));
    d["source_sequence"] = act.source_sequence;
    d["target_instance_id"] = act.target_instance_id.has_value()
        ? py::cast(*act.target_instance_id)
        : py::none();
    d["target_zone"] = act.target_zone.has_value() ? py::cast(*act.target_zone) : py::none();
    d["effect_desc_id"] = act.effect_desc_id;
    d["position_value"] = std::string(to_string(act.position_value));
    d["phase_target"] = act.phase_target.has_value()
        ? py::cast(std::string(to_string(*act.phase_target)))
        : py::none();
    d["announce_value"] = act.announce_value;
    d["engine_raw_code"] = act.engine_raw_code;
    return d;
}

py::dict duel_result_to_py(const DuelResult& r) {
    py::dict d;
    d["winner"] = r.winner.has_value() ? py::cast(*r.winner) : py::none();
    d["reason"] = std::string(to_string(r.reason));
    d["total_turns"] = r.total_turns;
    d["total_agent_steps"] = r.total_agent_steps;
    py::list lps;
    lps.append(r.final_lp[0]);
    lps.append(r.final_lp[1]);
    d["final_lp"] = lps;
    return d;
}

py::dict deck_list_to_py(const DeckList& dl) {
    py::dict d;
    d["name"] = dl.name;
    d["format_id"] = dl.format_id;
    d["main_deck"] = dl.main_deck;
    d["fusion_deck"] = dl.fusion_deck;
    d["side_deck"] = dl.side_deck;
    if (dl.source_ydk_passcodes.has_value()) {
        py::dict src;
        for (const auto& [k, v] : *dl.source_ydk_passcodes) {
            src[py::str(k)] = v;
        }
        d["source_ydk_passcodes"] = src;
    } else {
        d["source_ydk_passcodes"] = py::none();
    }
    return d;
}

DeckList py_to_deck_list(const py::dict& d) {
    DeckList dl;
    if (d.contains("name")) dl.name = d["name"].cast<std::string>();
    if (d.contains("format_id")) dl.format_id = d["format_id"].cast<std::string>();
    if (d.contains("main_deck")) dl.main_deck = d["main_deck"].cast<std::vector<uint32_t>>();
    if (d.contains("fusion_deck")) dl.fusion_deck = d["fusion_deck"].cast<std::vector<uint32_t>>();
    if (d.contains("side_deck")) dl.side_deck = d["side_deck"].cast<std::vector<uint32_t>>();
    if (d.contains("source_ydk_passcodes") && !d["source_ydk_passcodes"].is_none()) {
        dl.source_ydk_passcodes =
            d["source_ydk_passcodes"].cast<std::map<std::string, std::vector<uint32_t>>>();
    }
    return dl;
}

PromptType prompt_type_from_str(const std::string& s) {
    for (uint8_t i = 0; i <= static_cast<uint8_t>(PromptType::NONE); ++i) {
        const auto pt = static_cast<PromptType>(i);
        if (to_string(pt) == s) return pt;
    }
    return PromptType::NONE;
}

py::dict replay_to_py(const Replay& r) {
    py::dict d;
    d["schema_version"] = r.schema_version;
    d["duel_format"] = r.duel_format;
    d["core_commit_sha"] = r.core_commit_sha;
    d["assets_manifest_hash"] = r.assets_manifest_hash;
    d["duel_flags_hex"] = r.duel_flags_hex;
    py::list seed;
    for (uint64_t w : r.rng_seed) seed.append(w);
    d["rng_seed"] = seed;
    py::list decks;
    decks.append(deck_list_to_py(r.decks[0]));
    decks.append(deck_list_to_py(r.decks[1]));
    d["decks"] = decks;
    d["starting_player"] = r.starting_player;
    py::list cmds;
    for (const auto& c : r.commands) {
        py::dict cd;
        cd["step_index"] = c.step_index;
        cd["player"] = c.player;
        cd["action_index"] = c.action_index;
        cd["prompt_type"] = std::string(to_string(c.prompt_type));
        cd["auto_resolved"] = c.auto_resolved;
        cd["state_hash"] = c.state_hash;
        cmds.append(cd);
    }
    d["commands"] = cmds;
    d["result"] = duel_result_to_py(r.result);
    return d;
}

Replay py_to_replay(const py::dict& d) {
    Replay r;
    if (d.contains("schema_version")) r.schema_version = d["schema_version"].cast<std::string>();
    if (d.contains("duel_format")) r.duel_format = d["duel_format"].cast<std::string>();
    if (d.contains("core_commit_sha")) r.core_commit_sha = d["core_commit_sha"].cast<std::string>();
    if (d.contains("assets_manifest_hash")) {
        r.assets_manifest_hash = d["assets_manifest_hash"].cast<std::string>();
    }
    if (d.contains("duel_flags_hex")) r.duel_flags_hex = d["duel_flags_hex"].cast<std::string>();
    auto seed_vec = d["rng_seed"].cast<std::vector<uint64_t>>();
    if (seed_vec.size() != 4) {
        throw std::invalid_argument("Replay.rng_seed must have length 4");
    }
    for (int i = 0; i < 4; ++i) r.rng_seed[i] = seed_vec[i];
    auto decks_list = d["decks"].cast<py::list>();
    if (decks_list.size() != 2) {
        throw std::invalid_argument("Replay.decks must have length 2");
    }
    r.decks[0] = py_to_deck_list(decks_list[0].cast<py::dict>());
    r.decks[1] = py_to_deck_list(decks_list[1].cast<py::dict>());
    r.starting_player = d["starting_player"].cast<uint8_t>();
    if (d.contains("commands")) {
        for (const auto& item : d["commands"].cast<py::list>()) {
            const auto cd = item.cast<py::dict>();
            ReplayCommand rc;
            rc.step_index = cd["step_index"].cast<int32_t>();
            rc.player = cd["player"].cast<uint8_t>();
            rc.action_index = cd["action_index"].cast<int32_t>();
            rc.prompt_type = prompt_type_from_str(cd["prompt_type"].cast<std::string>());
            rc.auto_resolved = cd["auto_resolved"].cast<bool>();
            rc.state_hash = cd["state_hash"].cast<std::string>();
            r.commands.push_back(std::move(rc));
        }
    }
    return r;
}

py::dict step_outcome_to_py(const StepOutcome& out) {
    py::dict d;
    d["done"] = out.done;
    d["result"] = out.result.has_value()
        ? py::object(duel_result_to_py(*out.result))
        : py::none();
    d["acting_player"] = out.acting_player.has_value()
        ? py::cast(*out.acting_player)
        : py::none();
    d["step_index"] = out.step_index;
    d["auto_resolved_steps"] = out.auto_resolved_steps;
    return d;
}

}  // namespace

PYBIND11_MODULE(_ygo_goat_core, m) {
    m.doc() = "C++17 pybind11 harness for edo9300/ygopro-core v11.0 (2005.04 GOAT Format)";

    m.def("ocg_version", &DuelHarnessImpl::ocg_version,
          "Return (major, minor) tuple from OCG_GetVersion()");
    m.def("duel_mode_goat_flags", &DuelHarnessImpl::duel_mode_goat_flags,
          "Return symbolically bound 17-flag DUEL_MODE_GOAT uint64 bitmask (0x7F80D072C)");

    py::class_<AssetStore, std::shared_ptr<AssetStore>>(m, "AssetStore")
        .def(py::init<>())
        .def("add_card_records_bulk", [](AssetStore& self, const py::list& records) {
            for (const auto& item : records) {
                const auto t = item.cast<py::tuple>();
                CardRecord rec;
                rec.code = t[0].cast<uint32_t>();
                rec.alias = t[1].cast<uint32_t>();
                const uint64_t raw_setcode = t[2].cast<uint64_t>();
                rec.setcodes.clear();
                for (int i = 0; i < 4; ++i) {
                    const uint16_t sc = static_cast<uint16_t>((raw_setcode >> (i * 16)) & 0xffffu);
                    if (sc != 0) rec.setcodes.push_back(sc);
                }
                rec.setcodes.push_back(0);
                rec.type = t[3].cast<uint32_t>();
                const uint32_t raw_level = t[4].cast<uint32_t>();
                rec.level = raw_level & 0xffu;
                rec.lscale = (raw_level >> 24) & 0xffu;
                rec.rscale = (raw_level >> 16) & 0xffu;
                rec.attribute = t[5].cast<uint32_t>();
                rec.race = t[6].cast<uint64_t>();
                rec.attack = t[7].cast<int32_t>();
                const int32_t raw_def = t[8].cast<int32_t>();
                if (rec.type & TYPE_LINK) {
                    rec.link_marker = static_cast<uint32_t>(raw_def);
                    rec.defense = 0;
                } else {
                    rec.defense = raw_def;
                }
                self.add_card_record(std::move(rec));
            }
        })
        .def("set_id_maps", [](AssetStore& self,
                               const std::unordered_map<uint32_t, uint32_t>& off_to_goat,
                               const std::unordered_map<uint32_t, uint32_t>& goat_to_off,
                               const std::vector<uint32_t>& legal_ids) {
            self.set_id_maps(off_to_goat, goat_to_off, legal_ids);
        })
        .def("set_script_dirs", [](AssetStore& self, const std::vector<std::string>& dirs) {
            std::vector<std::filesystem::path> paths;
            paths.reserve(dirs.size());
            for (const auto& d : dirs) paths.emplace_back(d);
            self.set_script_dirs(std::move(paths));
        })
        .def("set_provenance", &AssetStore::set_provenance)
        .def("to_goat_id", &AssetStore::to_goat_id)
        .def("to_official_passcode", &AssetStore::to_official_passcode)
        .def("card_count", &AssetStore::card_count);

    py::class_<HarnessConfig>(m, "HarnessConfig")
        .def(py::init<>())
        .def_readwrite("starting_lp", &HarnessConfig::starting_lp)
        .def_readwrite("starting_hand", &HarnessConfig::starting_hand)
        .def_readwrite("draw_count", &HarnessConfig::draw_count)
        .def_readwrite("enable_unsafe_lua_libraries", &HarnessConfig::enable_unsafe_lua_libraries)
        .def_readwrite("auto_resolve_single_action", &HarnessConfig::auto_resolve_single_action)
        .def_readwrite("max_turns", &HarnessConfig::max_turns)
        .def_readwrite("max_steps_per_turn", &HarnessConfig::max_steps_per_turn)
        .def_readwrite("max_same_chain_repeat", &HarnessConfig::max_same_chain_repeat)
        .def_readwrite("shuffle_decks", &HarnessConfig::shuffle_decks);

    py::class_<DuelHarnessImpl>(m, "NativeDuelHarness")
        .def(py::init<std::shared_ptr<AssetStore>, HarnessConfig>(),
             py::arg("assets"),
             py::arg("config") = HarnessConfig{})
        .def("reset", [](DuelHarnessImpl& self,
                         const py::list& decks_list,
                         const std::vector<uint64_t>& rng_seed,
                         uint8_t starting_player) {
            if (decks_list.size() != 2) {
                throw std::invalid_argument("decks must contain exactly 2 DeckList dicts");
            }
            if (rng_seed.size() != 4) {
                throw std::invalid_argument("rng_seed must contain exactly 4 uint64 words");
            }
            std::array<DeckList, 2> decks{
                py_to_deck_list(decks_list[0].cast<py::dict>()),
                py_to_deck_list(decks_list[1].cast<py::dict>()),
            };
            std::array<uint64_t, 4> seed{rng_seed[0], rng_seed[1], rng_seed[2], rng_seed[3]};
            return step_outcome_to_py(self.reset(decks, seed, starting_player));
        }, py::arg("decks"), py::arg("rng_seed"), py::arg("starting_player") = 0)
        .def("step", [](DuelHarnessImpl& self, int32_t action_index) {
            return step_outcome_to_py(self.step(action_index));
        }, py::arg("action_index"))
        .def("get_player_state", [](const DuelHarnessImpl& self, uint8_t player) {
            return player_state_to_py(self.get_player_state(player));
        }, py::arg("player"))
        .def("get_god_state", [](const DuelHarnessImpl& self) {
            return player_state_to_py(self.get_god_state());
        })
        .def("get_legal_actions", [](const DuelHarnessImpl& self) {
            py::list out;
            for (const auto& act : self.get_legal_actions()) {
                out.append(legal_action_to_py(act));
            }
            return out;
        })
        .def("export_replay", [](const DuelHarnessImpl& self) {
            return replay_to_py(self.export_replay());
        })
        .def("restore_snapshot", [](DuelHarnessImpl& self,
                                    const py::dict& replay_dict,
                                    std::optional<int32_t> up_to_step) {
            return step_outcome_to_py(self.restore_snapshot(py_to_replay(replay_dict), up_to_step));
        }, py::arg("replay"), py::arg("up_to_step") = std::nullopt)
        .def("engine_logs", &DuelHarnessImpl::engine_logs);
}
