#include "deflate.hpp"

#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>

using namespace endkeep::deflate;

static void check(bool condition, const char* message) {
    if (!condition) throw std::runtime_error(message);
}

int main() {
    try {
        // Produced independently by Python's standard zlib implementation.
        const unsigned char raw[] = {0xcb, 0xcc, 0x4b, 0x49, 0x2d, 0x48, 0x05, 0x12, 0x79, 0x25, 0x0a, 0xe5, 0x45, 0x89, 0x05, 0x05, 0xa9, 0x29, 0x0a, 0x2e, 0xae, 0x6e, 0x3e, 0x8e, 0x21, 0xae, 0x0a, 0x69, 0x99, 0x15, 0x25, 0xa5, 0x45, 0xa9, 0x0c, 0xff, 0x33, 0xa9, 0xa6, 0x08, 0x00};
        const unsigned char wrapped[] = {0x78, 0x9c, 0xcb, 0xcc, 0x4b, 0x49, 0x2d, 0x48, 0x05, 0x12, 0x79, 0x25, 0x0a, 0xe5, 0x45, 0x89, 0x05, 0x05, 0xa9, 0x29, 0x0a, 0x2e, 0xae, 0x6e, 0x3e, 0x8e, 0x21, 0xae, 0x0a, 0x69, 0x99, 0x15, 0x25, 0xa5, 0x45, 0xa9, 0x0c, 0xff, 0x33, 0xa9, 0xa6, 0x08, 0x00, 0x1a, 0xdf, 0x29, 0x95};
        const std::string expected = std::string("independent wrapped DEFLATE fixture\x00\xff", 37)
            + std::string("independent wrapped DEFLATE fixture\x00\xff", 37)
            + std::string("independent wrapped DEFLATE fixture\x00\xff", 37);
        std::string decoded;
        check(decompress_block(reinterpret_cast<const char*>(raw), sizeof(raw), &decoded, true),
              "independent raw DEFLATE decode");
        check(decoded == expected, "independent raw contents");
        decoded.clear();
        check(decompress_block(reinterpret_cast<const char*>(wrapped), sizeof(wrapped), &decoded, false),
              "independent wrapped zlib decode");
        check(decoded == expected, "independent wrapped contents");
        std::string corrupted(reinterpret_cast<const char*>(wrapped), sizeof(wrapped));
        corrupted.back() ^= 1;
        decoded.clear();
        check(!decompress_block(corrupted.data(), corrupted.size(), &decoded, false), "invalid Adler-32");
        // Exercise expansion beyond the initial decoder buffer and both compression formats.
        std::string input(2 * 1024 * 1024, 'a');
        for (auto profile : {"fast", "balanced", "compact"}) {
            const int level = select_restore_profile(profile);
            for (bool raw_format : {true, false}) {
                std::string compressed;
                decoded.clear();
                check(compress_block(level, input.data(), input.size(), &compressed, raw_format),
                      "compress block");
                check(decompress_block(compressed.data(), compressed.size(), &decoded, raw_format),
                      "decompress block");
                check(decoded == input, "roundtrip mismatch");
            }
        }
        std::cout << "native DEFLATE contracts passed\n";
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
