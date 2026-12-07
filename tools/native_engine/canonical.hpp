#pragma once

// Only SHA-256 is needed. Use the fixed-function API so a static link does
// not pull in EVP providers, TLS, entropy sources or optional zlib support.
// OpenSSL 3 still exposes these APIs; do not replace them with a custom hash.
#define OPENSSL_SUPPRESS_DEPRECATED
#include <openssl/sha.h>
#include <array>
#include <cstdint>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>

namespace endkeep {
inline void require(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}

inline std::size_t encode_varint(std::uint64_t value, unsigned char* bytes) {
    std::size_t count = 0;
    while (value >= 128) {
        bytes[count++] = static_cast<unsigned char>((value & 127) | 128);
        value >>= 7;
    }
    bytes[count++] = static_cast<unsigned char>(value);
    return count;
}

class StateHash {
    SHA256_CTX ctx_{};

public:
    void update(const void* data, std::size_t size) {
        require(SHA256_Update(&ctx_, data, size) == 1, "SHA-256 update failed");
    }

private:
    void field(std::string_view value) {
        std::array<unsigned char, 10> bytes;
        update(bytes.data(), encode_varint(value.size(), bytes.data()));
        update(value.data(), value.size());
    }

public:
    StateHash() {
        require(SHA256_Init(&ctx_) == 1, "SHA-256 initialization failed");
    }

    StateHash(const StateHash&) = delete;
    StateHash& operator=(const StateHash&) = delete;
    void record(std::string_view key, std::string_view value) {
        field(key);
        field(value);
    }

    std::string digest() {
        constexpr unsigned length = SHA256_DIGEST_LENGTH;
        static_assert(length == 32);
        std::array<unsigned char, length> hash{};
        require(SHA256_Final(hash.data(), &ctx_) == 1, "SHA-256 finalization failed");
        constexpr char hex[] = "0123456789abcdef";
        std::string text(length * 2, '0');
        for (unsigned i = 0; i < length; ++i) {
            text[2 * i] = hex[hash[i] >> 4];
            text[2 * i + 1] = hex[hash[i] & 15];
        }
        return text;
    }
};
}
