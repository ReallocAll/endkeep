#include "deflate.hpp"

#include <libdeflate.h>
#include <igzip_lib.h>
#include <stdexcept>
#include <string_view>

#include <cstdint>
#include <limits>
#include <memory>
#include <vector>

namespace endkeep::deflate {
namespace {
// Set once before opening a restore database or starting LevelDB threads.
bool fast_restore = false;
}

int select_restore_profile(std::string_view profile) {
    fast_restore = profile == "fast";
    if (fast_restore) return 2;
    if (profile == "balanced") return 1;
    if (profile == "compact") return 6;
    throw std::invalid_argument("unknown restore profile");
}

bool compress_block(int level, const char* input, std::size_t length, std::string* output, bool raw) {
    if (length == 0) return false;
    if (fast_restore && raw) {
        if (length > std::numeric_limits<std::uint32_t>::max()) return false;
        thread_local std::vector<unsigned char> level_buffer(ISAL_DEF_LVL2_DEFAULT);
        isal_zstream stream{};
        isal_deflate_stateless_init(&stream);
        stream.level = 2;
        stream.level_buf = level_buffer.data();
        stream.level_buf_size = static_cast<std::uint32_t>(level_buffer.size());
        stream.end_of_stream = 1;
        stream.next_in = reinterpret_cast<unsigned char*>(const_cast<char*>(input));
        stream.avail_in = static_cast<std::uint32_t>(length);
        output->resize(length);
        stream.next_out = reinterpret_cast<unsigned char*>(output->data());
        stream.avail_out = static_cast<std::uint32_t>(length);
        const bool ok = isal_deflate_stateless(&stream) == COMP_OK;
        output->resize(ok ? stream.total_out : 0);
        return ok && stream.total_out != 0;
    }
    if (level < 0) level = 6;
    thread_local int previous_level = -1;
    thread_local std::unique_ptr<libdeflate_compressor, decltype(&libdeflate_free_compressor)> compressor(
        nullptr, libdeflate_free_compressor);
    if (previous_level != level) {
        compressor.reset(libdeflate_alloc_compressor(level));
        previous_level = level;
    }
    if (!compressor) return false;
    output->resize(length);
    const auto written = raw
        ? libdeflate_deflate_compress(compressor.get(), input, length, output->data(), length)
        : libdeflate_zlib_compress(compressor.get(), input, length, output->data(), length);
    output->resize(written);
    return written != 0;
}

bool decompress_block(const char* input, std::size_t length, std::string* output, bool raw) {
    thread_local std::vector<unsigned char> buffer(256 * 1024);
    thread_local std::unique_ptr<libdeflate_decompressor, decltype(&libdeflate_free_decompressor)> decoder(
        libdeflate_alloc_decompressor(), libdeflate_free_decompressor);
    if (!decoder) return false;
    for (;;) {
        std::size_t actual = 0;
        const auto status = raw
            ? libdeflate_deflate_decompress(decoder.get(), input, length, buffer.data(), buffer.size(), &actual)
            : libdeflate_zlib_decompress(decoder.get(), input, length, buffer.data(), buffer.size(), &actual);
        if (status == LIBDEFLATE_SUCCESS) {
            output->append(reinterpret_cast<char*>(buffer.data()), actual);
            return true;
        }
        if (status != LIBDEFLATE_INSUFFICIENT_SPACE) return false;
        if (buffer.size() > std::numeric_limits<std::uint32_t>::max() / 2) return false;
        buffer.resize(buffer.size() * 2);
    }
}
}
