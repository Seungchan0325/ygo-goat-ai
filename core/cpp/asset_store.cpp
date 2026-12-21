#include "asset_store.hpp"

#include <charconv>
#include <cstring>
#include <fstream>
#include <iterator>
#include <utility>

namespace ygo_goat::core {

void AssetStore::add_card_record(CardRecord record) {
    if (record.setcodes.empty() || record.setcodes.back() != 0) {
        record.setcodes.push_back(0);
    }
    const uint32_t code = record.code;
    cards_[code] = std::move(record);
}

void AssetStore::set_id_maps(
    std::unordered_map<uint32_t, uint32_t> official_to_goat,
    std::unordered_map<uint32_t, uint32_t> goat_to_official,
    std::vector<uint32_t> legal_card_ids) {
    official_to_goat_ = std::move(official_to_goat);
    goat_to_official_ = std::move(goat_to_official);
    legal_card_ids_ = std::move(legal_card_ids);
}

void AssetStore::set_script_dirs(std::vector<std::filesystem::path> dirs) {
    script_dirs_ = std::move(dirs);
    std::lock_guard<std::mutex> lock(script_cache_mu_);
    script_cache_.clear();
}

void AssetStore::set_provenance(std::string core_commit_sha, std::string assets_manifest_hash) {
    core_commit_sha_ = std::move(core_commit_sha);
    assets_manifest_hash_ = std::move(assets_manifest_hash);
}

const CardRecord* AssetStore::find_card(uint32_t code) const noexcept {
    auto it = cards_.find(code);
    if (it == cards_.end()) {
        return nullptr;
    }
    return &it->second;
}

uint32_t AssetStore::to_goat_id(uint32_t code) const noexcept {
    if (goat_to_official_.find(code) != goat_to_official_.end()) {
        return code;
    }
    if (auto it = official_to_goat_.find(code); it != official_to_goat_.end()) {
        return it->second;
    }
    return code;
}

uint32_t AssetStore::to_official_passcode(uint32_t goat_id) const noexcept {
    if (auto it = goat_to_official_.find(goat_id); it != goat_to_official_.end()) {
        return it->second;
    }
    if (const auto* rec = find_card(goat_id); rec != nullptr && rec->alias != 0) {
        return rec->alias;
    }
    return goat_id;
}

void AssetStore::ocg_card_reader(void* payload, uint32_t code, OCG_CardData* data) noexcept {
    if (data == nullptr) {
        return;
    }
    std::memset(data, 0, sizeof(OCG_CardData));
    if (payload == nullptr) {
        return;
    }
    const auto* store = static_cast<const AssetStore*>(payload);
    const CardRecord* rec = store->find_card(code);
    if (rec == nullptr) {
        return;
    }
    data->code = rec->code;
    data->alias = rec->alias;
    // Pointer stays valid across the entire lifetime of immutable AssetStore.
    data->setcodes = const_cast<uint16_t*>(rec->setcodes.data());
    data->type = rec->type;
    data->level = rec->level;
    data->attribute = rec->attribute;
    data->race = rec->race;
    data->attack = rec->attack;
    data->defense = rec->defense;
    data->lscale = rec->lscale;
    data->rscale = rec->rscale;
    data->link_marker = rec->link_marker;
}

void AssetStore::ocg_card_reader_done(void* /*payload*/, OCG_CardData* data) noexcept {
    if (data != nullptr) {
        data->setcodes = nullptr;
    }
}

std::optional<std::filesystem::path> AssetStore::find_script_file(
    std::string_view filename) const {
    for (const auto& dir : script_dirs_) {
        std::filesystem::path candidate = dir / filename;
        std::error_code ec;
        if (std::filesystem::is_regular_file(candidate, ec) && !ec) {
            return candidate;
        }
    }
    return std::nullopt;
}

std::optional<std::string> AssetStore::read_script_bytes(std::string_view name) const {
    const std::string key(name);
    {
        std::lock_guard<std::mutex> lock(script_cache_mu_);
        if (auto it = script_cache_.find(key); it != script_cache_.end()) {
            return it->second;
        }
    }

    // Priority 1: Search all script_dirs_ in order for exact requested filename (c<id>.lua or utility).
    std::optional<std::filesystem::path> found = find_script_file(name);

    // Priority 2: If c<id>.lua was not found anywhere, fall back to c<alias>.lua across script_dirs_.
    if (!found.has_value() && name.size() > 5 && name.front() == 'c' &&
        name.substr(name.size() - 4) == ".lua") {
        uint32_t card_id = 0;
        const char* first = name.data() + 1;
        const char* last = name.data() + name.size() - 4;
        auto res = std::from_chars(first, last, card_id);
        if (res.ec == std::errc{} && res.ptr == last) {
            if (const CardRecord* rec = find_card(card_id);
                rec != nullptr && rec->alias != 0 && rec->alias != card_id) {
                const std::string alias_name = "c" + std::to_string(rec->alias) + ".lua";
                found = find_script_file(alias_name);
            }
        }
    }

    std::optional<std::string> content = std::nullopt;
    if (found.has_value()) {
        std::ifstream ifs(*found, std::ios::binary);
        if (ifs) {
            content.emplace(
                (std::istreambuf_iterator<char>(ifs)),
                std::istreambuf_iterator<char>());
        }
    }

    {
        std::lock_guard<std::mutex> lock(script_cache_mu_);
        script_cache_.emplace(key, content);
    }
    return content;
}

int AssetStore::ocg_script_reader(void* payload, OCG_Duel duel, const char* name) noexcept {
    if (payload == nullptr || duel == nullptr || name == nullptr || *name == '\0') {
        return 0;
    }
    try {
        const auto* store = static_cast<const AssetStore*>(payload);
        auto bytes = store->read_script_bytes(name);
        if (!bytes.has_value()) {
            return 0;
        }
        return OCG_LoadScript(
            duel,
            bytes->data(),
            static_cast<uint32_t>(bytes->size()),
            name);
    } catch (...) {
        return 0;
    }
}

}  // namespace ygo_goat::core
