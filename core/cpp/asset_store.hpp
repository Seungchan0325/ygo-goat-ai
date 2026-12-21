#pragma once

#include <cstdint>
#include <filesystem>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

#include "ocgapi.h"

namespace ygo_goat::core {

struct CardRecord {
    uint32_t code = 0;
    uint32_t alias = 0;
    std::vector<uint16_t> setcodes{0};  // Null-terminated for OCG_CardData::setcodes
    uint32_t type = 0;
    uint32_t level = 0;
    uint32_t attribute = 0;
    uint64_t race = 0;
    int32_t attack = 0;
    int32_t defense = 0;
    uint32_t lscale = 0;
    uint32_t rscale = 0;
    uint32_t link_marker = 0;
};

/**
 * Immutable, thread-safe shared store of GOAT Format card databases,
 * official<->GOAT passcode mappings, banlist whitelist, and cached Lua scripts.
 *
 * Designed to be constructed once and shared across any number of concurrent
 * OCG_Duel instances without duplicating DB or script memory.
 */
class AssetStore {
public:
    AssetStore() = default;

    void add_card_record(CardRecord record);

    void set_id_maps(
        std::unordered_map<uint32_t, uint32_t> official_to_goat,
        std::unordered_map<uint32_t, uint32_t> goat_to_official,
        std::vector<uint32_t> legal_card_ids);

    void set_script_dirs(std::vector<std::filesystem::path> dirs);

    void set_provenance(std::string core_commit_sha, std::string assets_manifest_hash);

    [[nodiscard]] const CardRecord* find_card(uint32_t code) const noexcept;

    [[nodiscard]] uint32_t to_goat_id(uint32_t code) const noexcept;

    [[nodiscard]] uint32_t to_official_passcode(uint32_t goat_id) const noexcept;

    [[nodiscard]] const std::vector<uint32_t>& legal_card_ids() const noexcept {
        return legal_card_ids_;
    }

    [[nodiscard]] const std::string& core_commit_sha() const noexcept {
        return core_commit_sha_;
    }

    [[nodiscard]] const std::string& assets_manifest_hash() const noexcept {
        return assets_manifest_hash_;
    }

    [[nodiscard]] std::size_t card_count() const noexcept { return cards_.size(); }

    // Pure-C OCG_* callbacks (payload = const AssetStore*)
    static void ocg_card_reader(void* payload, uint32_t code, OCG_CardData* data) noexcept;
    static void ocg_card_reader_done(void* payload, OCG_CardData* data) noexcept;
    static int ocg_script_reader(void* payload, OCG_Duel duel, const char* name) noexcept;

    [[nodiscard]] std::optional<std::string> read_script_bytes(std::string_view name) const;

private:
    [[nodiscard]] std::optional<std::filesystem::path> find_script_file(
        std::string_view filename) const;

    std::unordered_map<uint32_t, CardRecord> cards_;
    std::unordered_map<uint32_t, uint32_t> official_to_goat_;
    std::unordered_map<uint32_t, uint32_t> goat_to_official_;
    std::vector<uint32_t> legal_card_ids_;
    std::vector<std::filesystem::path> script_dirs_;
    std::string core_commit_sha_;
    std::string assets_manifest_hash_;

    mutable std::mutex script_cache_mu_;
    mutable std::unordered_map<std::string, std::optional<std::string>> script_cache_;
};

}  // namespace ygo_goat::core
