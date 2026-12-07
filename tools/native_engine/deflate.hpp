#pragma once
#include <cstddef>
#include <string>
#include <string_view>

namespace endkeep::deflate {
int select_restore_profile(std::string_view profile);
bool compress_block(int level, const char* input, std::size_t length, std::string* output, bool raw);
bool decompress_block(const char* input, std::size_t length, std::string* output, bool raw);
}
