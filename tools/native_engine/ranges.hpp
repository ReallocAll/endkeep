#pragma once

#include "canonical.hpp"
#include <filesystem>
#include <fstream>
#include <optional>

namespace endkeep {
// Disposable, local index. Each entry covers (previous end, end]. The footer
// binds all boundaries and hashes to the state reported to the repository.
class RangeWriter {
    std::ofstream out_;
    StateHash checksum_;
    std::optional<StateHash> hash_;
    std::string last_;
    std::size_t count_ = 0, bytes_ = 0;

    void write(const void* data, std::size_t size) {
        checksum_.update(data, size);
        out_.write(static_cast<const char*>(data), size);
    }

public:
    static constexpr std::size_t records = 256, bytes = 4 * 1024 * 1024;

    explicit RangeWriter(const std::filesystem::path& path) : out_(path, std::ios::binary) {
        write("EKR1", 4);
    }

    void emit(std::string_view end, const std::string& digest) {
        const auto size = static_cast<std::uint32_t>(end.size());
        write(&size, sizeof size);
        write(end.data(), end.size());
        write(digest.data(), digest.size());
    }

    void flush() {
        if (!count_) return;
        emit(last_, hash_->digest());
        hash_.reset();
        count_ = bytes_ = 0;
    }

    void add(std::string_view key, std::string_view value) {
        if (!hash_) hash_.emplace();
        hash_->record(key, value);
        last_ = key;
        bytes_ += key.size() + value.size();
        if (++count_ >= records || bytes_ >= bytes) flush();
    }

    void finish(const std::string& state, std::uint64_t count, std::uint64_t size) {
        flush();
        const std::uint32_t footer = UINT32_MAX;
        write(&footer, sizeof footer);
        write(state.data(), state.size());
        write(&count, sizeof count);
        write(&size, sizeof size);
        out_ << checksum_.digest();
        out_.close();  // An incomplete cache file will fail verification on reuse.
    }
};

class RangeReader {
    std::ifstream in_;
    StateHash checksum_;

    void read(void* data, std::size_t size) {
        require(bool(in_.read(static_cast<char*>(data), size)), "truncated range index");
        checksum_.update(data, size);
    }

    std::string field(std::size_t size) {
        std::string value(size, '\0');
        read(value.data(), size);
        return value;
    }

public:
    std::string end, digest, state;
    std::uint64_t records = 0, bytes = 0;

    explicit RangeReader(const std::filesystem::path& path) : in_(path, std::ios::binary) {
        require(field(4) == "EKR1", "unknown range index");
    }

    bool next() {
        std::uint32_t size;
        read(&size, sizeof size);
        if (size == UINT32_MAX) {
            state = field(64);
            read(&records, sizeof records);
            read(&bytes, sizeof bytes);
            const auto expected = checksum_.digest();
            std::string actual(64, '\0');
            require(in_.read(actual.data(), 64) && actual == expected && in_.peek() == EOF,
                    "range index checksum mismatch");
            return false;
        }
        require(size <= 1024 * 1024, "oversized range key");
        end = field(size);
        digest = field(64);
        return true;
    }
};
}
