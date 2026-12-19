#include "canonical.hpp"
#include "ranges.hpp"
#include <leveldb/env.h>
#include "deflate.hpp"
#include <zstd.h>
#include <leveldb/db.h>
#include <leveldb/cache.h>
#include <leveldb/decompress_allocator.h>
#include <leveldb/filter_policy.h>
#include <leveldb/write_batch.h>

#include <algorithm>
#include <array>
#include <chrono>
#include <cstdlib>
#include <thread>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <fcntl.h>
#include <io.h>
#else
#include <unistd.h>
#include <cerrno>
#endif
#include <filesystem>
#include <fstream>
#include <iostream>
#include <queue>
#include <vector>

namespace {
using endkeep::require;
std::filesystem::path path_arg(const char* text) {
    return std::filesystem::u8path(text);
}
std::string db_path(const std::filesystem::path& path) {
    const auto utf8 = path.u8string();
    return std::string(utf8.begin(), utf8.end());
}
using endkeep::StateHash;
using namespace std::string_view_literals;
constexpr auto run_magic = "ENDKEEP\0RUN\1"sv;

void zcheck(std::size_t code) {
    if (ZSTD_isError(code)) throw std::runtime_error(ZSTD_getErrorName(code));
}

class Input {
    std::ifstream file_;
    std::unique_ptr<ZSTD_DCtx, decltype(&ZSTD_freeDCtx)> ctx_{ZSTD_createDCtx(), ZSTD_freeDCtx};
    std::vector<char> input_ = std::vector<char>(ZSTD_DStreamInSize());
    std::vector<char> output_ = std::vector<char>(ZSTD_DStreamOutSize());
    ZSTD_inBuffer in_{input_.data(), 0, 0};
    std::size_t pos_ = 0, end_ = 0, remaining_ = 1;
    bool eof_ = false;
    StateHash* compressed_hash_ = nullptr;
    std::uint64_t compressed_bytes_ = 0;

    bool fill() {
        while (pos_ == end_) {
            if (in_.pos == in_.size && !eof_) {
                file_.read(input_.data(), static_cast<std::streamsize>(input_.size()));
                require(!file_.bad() && (file_.good() || file_.eof()), "compressed input read failed");
                in_ = {input_.data(), static_cast<std::size_t>(file_.gcount()), 0};
                eof_ = file_.eof();
                if (compressed_hash_) {
                    compressed_hash_->update(input_.data(), in_.size);
                    compressed_bytes_ += in_.size;
                }
            }
            if (in_.pos == in_.size && eof_ && remaining_ == 0) return false;
            ZSTD_outBuffer out{output_.data(), output_.size(), 0};
            remaining_ = ZSTD_decompressStream(ctx_.get(), &out, &in_);
            zcheck(remaining_);
            pos_ = 0;
            end_ = out.pos;
            if (end_ == 0 && in_.pos == in_.size && eof_) {
                require(remaining_ == 0, "truncated Zstd stream");
                return false;
            }
        }
        return true;
    }

public:
    explicit Input(const std::filesystem::path& path, StateHash* compressed_hash = nullptr)
        : file_(path, std::ios::binary), compressed_hash_(compressed_hash) {
        require(file_.is_open() && ctx_, "cannot open compressed input");
    }

    void unpack() {
#ifdef _WIN32
        require(_setmode(_fileno(stdout), _O_BINARY) != -1, "cannot set binary mode");
#endif
        while (fill()) {
            std::cout.write(output_.data() + pos_, static_cast<std::streamsize>(end_ - pos_));
            require(std::cout.good(), "unpack write failed");
            pos_ = end_;
        }
        std::cout.flush();
        require(std::cout.good(), "unpack flush failed");
    }

    std::uint64_t hash_remaining(StateHash& hash) {
        std::uint64_t size = 0;
        while (fill()) {
            const auto count = end_ - pos_;
            hash.update(output_.data() + pos_, count);
            size += count;
            pos_ = end_;
        }
        return size;
    }

    std::uint64_t compressed_bytes() const { return compressed_bytes_; }

    int byte() {
        if (!fill()) return -1;
        return static_cast<unsigned char>(output_[pos_++]);
    }

    int required_byte() {
        const int c = byte();
        require(c >= 0, "truncated canonical stream");
        return c;
    }

    std::uint64_t varint(int first) {
        std::uint64_t result = 0;
        for (unsigned i = 0; i < 10; ++i) {
            unsigned byte = i == 0 ? static_cast<unsigned>(first) : required_byte();
            require(i != 9 || byte <= 1, "varint exceeds 64-bit range");
            result |= std::uint64_t(byte & 127) << (7 * i);
            if ((byte & 128) == 0) {
                require(i == 0 || byte != 0, "non-canonical varint");
                return result;
            }
        }
        throw std::runtime_error("varint too long");
    }

    void bytes(std::uint64_t size, std::string& result) {
        result.clear();
        while (size) {
            require(fill(), "truncated canonical field");
            const auto count = static_cast<std::size_t>(std::min<std::uint64_t>(size, end_ - pos_));
            result.append(output_.data() + pos_, count);
            pos_ += count;
            size -= count;
        }
    }

    void field(std::string& result, int first) { bytes(varint(first), result); }
    void field(std::string& result) { field(result, required_byte()); }
};

void inspect_object(const std::filesystem::path& path) {
    StateHash compressed, logical;
    Input input(path, &compressed);
    const auto size = input.hash_remaining(logical);
    std::cout << "{\"logical_sha256\":\"" << logical.digest()
              << "\",\"compressed_sha256\":\"" << compressed.digest()
              << "\",\"logical_bytes\":" << size
              << ",\"compressed_bytes\":" << input.compressed_bytes() << "}\n";
}

class Output {
    std::ofstream file_;
    std::unique_ptr<ZSTD_CCtx, decltype(&ZSTD_freeCCtx)> ctx_{ZSTD_createCCtx(), ZSTD_freeCCtx};
    std::vector<char> output_ = std::vector<char>(ZSTD_CStreamOutSize());
    std::vector<char> buffer_ = std::vector<char>(128 * 1024);
    std::size_t used_ = 0;
    StateHash logical_hash_;
    StateHash compressed_hash_;
    std::uint64_t logical_bytes_ = 0, compressed_bytes_ = 0;

    void compress(const void* data, std::size_t size, ZSTD_EndDirective mode) {
        ZSTD_inBuffer in{data, size, 0};
        std::size_t remaining;
        do {
            ZSTD_outBuffer out{output_.data(), output_.size(), 0};
            remaining = ZSTD_compressStream2(ctx_.get(), &out, &in, mode);
            zcheck(remaining);
            file_.write(output_.data(), static_cast<std::streamsize>(out.pos));
            require(file_.good(), "compressed output write failed");
            compressed_hash_.update(output_.data(), out.pos);
            compressed_bytes_ += out.pos;
        } while (in.pos < in.size || (mode == ZSTD_e_end && remaining != 0));
    }

    void flush() {
        if (used_) compress(buffer_.data(), used_, ZSTD_e_continue);
        used_ = 0;
    }

public:
    explicit Output(const std::filesystem::path& path, std::string_view magic = run_magic, int level = 1, int threads = 0) {
        require(!std::filesystem::exists(path), "output already exists");
        file_.open(path, std::ios::binary);
        require(file_.is_open() && ctx_, "cannot open compressed output");
        zcheck(ZSTD_CCtx_setParameter(ctx_.get(), ZSTD_c_compressionLevel, level));
        zcheck(ZSTD_CCtx_setParameter(ctx_.get(), ZSTD_c_nbWorkers, threads));
        write(magic);
    }

    void write(std::string_view data) {
        logical_hash_.update(data.data(), data.size());
        logical_bytes_ += data.size();
        if (data.size() > buffer_.size() - used_) flush();
        if (data.size() >= buffer_.size()) compress(data.data(), data.size(), ZSTD_e_continue);
        else {
            std::copy(data.begin(), data.end(), buffer_.begin() + used_);
            used_ += data.size();
        }
    }

    void field(std::string_view data) {
        std::array<unsigned char, 10> bytes;
        const auto count = endkeep::encode_varint(data.size(), bytes.data());
        write({reinterpret_cast<const char*>(bytes.data()), count});
        write(data);
    }

    void finish() {
        flush();
        compress(nullptr, 0, ZSTD_e_end);
        file_.close();
        require(!file_.fail(), "compressed output close failed");
    }

    void print_metadata() {
        std::cout << ",\"logical_sha256\":\"" << logical_hash_.digest()
                  << "\",\"compressed_sha256\":\"" << compressed_hash_.digest()
                  << "\",\"logical_bytes\":" << logical_bytes_
                  << ",\"compressed_bytes\":" << compressed_bytes_;
    }
};

// A grouped transition preserves the first operation's precondition and final state.
struct Transition {
    std::string key, value;
    bool put = false, requires_present = false;
};

class Reader {
    Input input_;
    enum class Kind { base, delta, run };
    Kind kind_;
    bool first_ = true;
    std::string previous_;

public:
    Transition record;
    explicit Reader(const std::filesystem::path& path, bool base) : input_(path) {
        std::string magic;
        input_.bytes(8, magic);
        require(magic == "ENDKEEP\0"sv, "invalid logical magic");
        std::string type;
        do {
            const int byte = input_.required_byte();
            if (byte == 1) break;
            require(type.size() < 5, "invalid logical magic/version");
            type.push_back(static_cast<char>(byte));
        } while (true);
        if (base && type == "BASE") kind_ = Kind::base;
        else if (!base && type == "DELTA") kind_ = Kind::delta;
        else if (!base && type == "RUN") kind_ = Kind::run;
        else throw std::runtime_error("unexpected logical stream type");
    }

    bool next() {
        const int first = input_.byte();
        if (first == -1) return false;
        if (kind_ == Kind::base) {
            record.put = true;
            record.requires_present = false;
            input_.field(record.key, first);
        } else {
            require(first <= (kind_ == Kind::delta ? 1 : 3), "invalid operation code");
            record.put = (first & 1) != 0;
            record.requires_present = kind_ == Kind::delta ? !record.put : (first & 2) != 0;
            input_.field(record.key);
        }
        require(first_ || previous_ < record.key, "logical records not strictly increasing");
        first_ = false;
        previous_ = record.key;
        if (record.put) input_.field(record.value);
        else record.value.clear();
        return true;
    }
};

class Transitions {
    std::vector<std::unique_ptr<Reader>> readers_;
    struct Compare {
        const std::vector<std::unique_ptr<Reader>>* readers;
        bool operator()(std::size_t a, std::size_t b) const {
            const auto& left = (*readers)[a]->record.key;
            const auto& right = (*readers)[b]->record.key;
            return left == right ? a > b : left > right;
        }
    };
    std::priority_queue<std::size_t, std::vector<std::size_t>, Compare> heap_{Compare{&readers_}};

public:
    explicit Transitions(const std::vector<std::filesystem::path>& paths) {
        for (const auto& path : paths) {
            readers_.push_back(std::make_unique<Reader>(path, false));
            if (readers_.back()->next()) heap_.push(readers_.size() - 1);
        }
    }

    bool next(Transition& result) {
        if (heap_.empty()) return false;
        result.key = readers_[heap_.top()]->record.key;
        bool first = true;
        while (!heap_.empty() && readers_[heap_.top()]->record.key == result.key) {
            const auto index = heap_.top();
            heap_.pop();
            auto& reader = *readers_[index];
            auto& op = reader.record;
            if (first) {
                result.requires_present = op.requires_present;
                first = false;
            } else {
                require(!op.requires_present || result.put, "DELTA deletes absent key");
            }
            result.put = op.put;
            if (op.put) result.value.swap(op.value);
            else result.value.clear();
            if (reader.next()) heap_.push(index);
        }
        return true;
    }
};

void summarize(const std::filesystem::path& output, const std::vector<std::filesystem::path>& paths) {
    Output writer(output);
    Transitions transitions(paths);
    Transition next;
    std::uint64_t count = 0;
    while (transitions.next(next)) {
        const char opcode = static_cast<char>((next.put ? 1 : 0) | (next.requires_present ? 2 : 0));
        writer.write({&opcode, 1});
        writer.field(next.key);
        if (next.put) writer.field(next.value);
        ++count;
    }
    writer.finish();
    std::cout << "{\"transitions\":" << count << "}\n";
}

// One pull-based state cursor shared by replay and semantic diff.
class StateReader {
    Reader base_;
    Transitions transitions_;
    Transition pending_;
    bool have_base_, have_delta_, advance_base_ = false;

public:
    Transition record;
    StateReader(const std::filesystem::path& base, const std::vector<std::filesystem::path>& deltas)
        : base_(base, true), transitions_(deltas),
          have_base_(base_.next()), have_delta_(transitions_.next(pending_)) {}

    bool next() {
        if (advance_base_) {
            have_base_ = base_.next();
            advance_base_ = false;
        }
        while (have_base_ || have_delta_) {
            if (have_base_ && (!have_delta_ || base_.record.key < pending_.key)) {
                record.key.swap(base_.record.key);
                record.value.swap(base_.record.value);
                advance_base_ = true;
                return true;
            }
            const bool exists = have_base_ && base_.record.key == pending_.key;
            require(!pending_.requires_present || exists, "DELTA deletes absent key");
            const bool put = pending_.put;
            if (put) {
                record.key.swap(pending_.key);
                record.value.swap(pending_.value);
            }
            if (exists) have_base_ = base_.next();
            have_delta_ = transitions_.next(pending_);
            if (put) return true;
        }
        return false;
    }
};

// Recovery can reuse the number of an obsolete table still present in RAW.
// Detach the clone's directory entry before LevelDB truncates the output.
class CloneEnv final : public leveldb::EnvWrapper {
public:
    CloneEnv() : EnvWrapper(leveldb::Env::Default()) {}

    leveldb::Status NewWritableFile(const std::string& name, leveldb::WritableFile** file) override {
        if (name.ends_with(".ldb") || name.ends_with(".sst")) {
            std::error_code error;
            std::filesystem::remove(path_arg(name.c_str()), error);
            if (error) return leveldb::Status::IOError(name, error.message());
        }
        return target()->NewWritableFile(name, file);
    }
};

class Database {
    CloneEnv env_;
    std::unique_ptr<leveldb::Cache> cache_{leveldb::NewLRUCache(40 * 1024 * 1024)};
    std::unique_ptr<const leveldb::FilterPolicy> filter_{leveldb::NewBloomFilterPolicy(10)};
    leveldb::DecompressAllocator allocator_;
    std::unique_ptr<leveldb::DB> db_;
    std::unique_ptr<leveldb::Iterator> it_;

    static void check_status(const leveldb::Status& status) {
        if (!status.ok()) throw std::runtime_error(status.ToString());
    }

public:
    explicit Database(const std::filesystem::path& path) {
        leveldb::Options options;
        options.env = &env_;
        options.create_if_missing = false;
        options.paranoid_checks = true;
        options.disable_seek_autocompaction = true;
        options.block_cache = cache_.get();
        options.filter_policy = filter_.get();
        options.write_buffer_size = 4 * 1024 * 1024;
        options.block_size = 163840;
        options.compression = leveldb::kZlibRawCompression;
        leveldb::DB* db = nullptr;
        check_status(leveldb::DB::Open(options, db_path(path), &db));
        db_.reset(db);
        leveldb::ReadOptions read;
        read.fill_cache = false;
        read.verify_checksums = true;
        read.decompress_allocator = &allocator_;
        it_.reset(db_->NewIterator(read));
        it_->SeekToFirst();
    }

    bool valid() {
        if (!it_->Valid()) check_status(it_->status());
        return it_->Valid();
    }
    void seek(const std::string& key) { it_->Seek(key); }
    void next() { it_->Next(); }
    std::string_view key() const { auto s = it_->key(); return {s.data(), s.size()}; }
    std::string_view value() const { auto s = it_->value(); return {s.data(), s.size()}; }
};

void replay(const std::filesystem::path& base_path, const std::vector<std::filesystem::path>& paths) {
    const auto started = std::chrono::steady_clock::now();
    StateReader state(base_path, paths);
    StateHash hash;
    std::uint64_t count = 0, value_bytes = 0;
    while (state.next()) {
        hash.record(state.record.key, state.record.value);
        ++count;
        value_bytes += state.record.value.size();
    }
    const auto digest = hash.digest();
    const double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
    std::cout << "{\"records\":" << count << ",\"value_bytes\":" << value_bytes
              << ",\"sha256\":\"" << digest << "\",\"wall_seconds\":" << seconds << "}\n";
}

void materialize_base(const std::filesystem::path& output, int level, int threads,
                      const std::vector<std::filesystem::path>& history) {
    require(!history.empty(), "materialize requires a BASE");
    StateReader state(history.front(), {history.begin()+1, history.end()});
    Output writer(output, "ENDKEEP\0BASE\1"sv, level, threads);
    StateHash hash;
    std::uint64_t count = 0, bytes = 0;
    while (state.next()) {
        const auto& key = state.record.key;
        const auto& value = state.record.value;
        hash.record(key, value);
        writer.field(key);
        writer.field(value);
        ++count;
        bytes += value.size();
    }
    writer.finish();
    std::cout << "{\"records\":" << count << ",\"value_bytes\":" << bytes
              << ",\"sha256\":\"" << hash.digest() << "\"";
    writer.print_metadata();
    std::cout << "}\n";
}

void bridge(const std::filesystem::path& output, int level, int threads,
            const std::vector<std::filesystem::path>& history) {
    require(history.size() >= 3, "bridge requires predecessor and two DELTAs");
    StateReader state(history.front(), {history.begin()+1, history.end()-2});
    Transitions ops({history.end()-2, history.end()});
    Output writer(output, "ENDKEEP\0DELTA\1"sv, level, threads);
    StateHash before, after;
    Transition change;
    std::uint64_t count=0, bytes=0, old_count=0, old_bytes=0;
    bool have_state = state.next(), have_op = ops.next(change);
    while (have_state || have_op) {
        if (have_state && (!have_op || state.record.key < change.key)) {
            before.record(state.record.key, state.record.value);
            after.record(state.record.key, state.record.value);
            ++count; ++old_count;
            bytes += state.record.value.size(); old_bytes += state.record.value.size();
            have_state = state.next();
            continue;
        }
        const bool exists = have_state && state.record.key == change.key;
        require(!change.requires_present || exists, "DELTA deletes absent key");
        if (exists) {
            before.record(state.record.key, state.record.value);
            ++old_count; old_bytes += state.record.value.size();
        }
        if (change.put) {
            after.record(change.key, change.value);
            ++count; bytes += change.value.size();
            if (!exists || state.record.value != change.value) {
                writer.write("\1"sv);
                writer.field(change.key);
                writer.field(change.value);
            }
        } else if (exists) {
            writer.write("\0"sv);
            writer.field(change.key);
        }
        if (exists) have_state = state.next();
        have_op = ops.next(change);
    }
    writer.finish();
    std::cout << "{\"records\":" << count << ",\"value_bytes\":" << bytes
              << ",\"sha256\":\"" << after.digest() << "\",\"previous_sha256\":\"" << before.digest()
              << "\",\"previous_records\":" << old_count << ",\"previous_value_bytes\":" << old_bytes;
    writer.print_metadata();
    std::cout << "}\n";
}

void scan_database(const std::filesystem::path& path) {
    Database db(path);
    StateHash hash;
    std::uint64_t count = 0, bytes = 0;
    for (; db.valid(); db.next()) {
        hash.record(db.key(), db.value());
        ++count;
        bytes += db.value().size();
    }
    std::cout << "{\"records\":" << count << ",\"value_bytes\":" << bytes
              << ",\"sha256\":\"" << hash.digest() << "\"}\n";
}

void restore(const std::filesystem::path& destination, std::size_t batch_bytes,
             const std::vector<std::filesystem::path>& history, int profile_level) {
    require(!history.empty() && batch_bytes > 0, "restore requires history and positive batch size");
    require(!std::filesystem::exists(destination), "restore destination already exists");
    std::filesystem::create_directories(destination.parent_path());
    StateReader state(history.front(), {history.begin()+1, history.end()});
    std::unique_ptr<leveldb::Cache> cache(leveldb::NewLRUCache(8 * 1024 * 1024));
    std::unique_ptr<const leveldb::FilterPolicy> filter(leveldb::NewBloomFilterPolicy(10));
    leveldb::Options options;
    options.create_if_missing = true;
    options.error_if_exists = true;
    options.paranoid_checks = true;
    options.disable_seek_autocompaction = true;
    options.block_cache = cache.get();
    options.filter_policy = filter.get();
    options.write_buffer_size = 4 * 1024 * 1024;
    options.block_size = 163840;
    options.zlib_compression_level = profile_level;
    options.compression = leveldb::kZlibRawCompression;
    leveldb::DB* raw = nullptr;
    auto status = leveldb::DB::Open(options, db_path(destination), &raw);
    require(status.ok(), status.ToString().c_str());
    std::unique_ptr<leveldb::DB> db(raw);
    leveldb::WriteBatch batch;
    StateHash hash;
    std::uint64_t count = 0, value_bytes = 0;
    std::size_t pending = 0;
    auto flush = [&]() {
        if (!pending) return;
        auto status = db->Write(leveldb::WriteOptions{}, &batch);
        require(status.ok(), status.ToString().c_str());
        batch.Clear();
        pending = 0;
    };
    while (state.next()) {
        const auto& key = state.record.key;
        const auto& value = state.record.value;
        const auto bytes = key.size() + value.size() + 32;
        if (pending && bytes > batch_bytes - std::min(batch_bytes, pending)) flush();
        batch.Put(key, value);
        pending += bytes;
        ++count;
        value_bytes += value.size();
        hash.record(key, value);
        if (pending >= batch_bytes) flush();
    }
    flush();
    db.reset();
    std::cout << "{\"records\":" << count << ",\"value_bytes\":" << value_bytes
              << ",\"sha256\":\"" << hash.digest() << "\"}\n";
}

void logicalize(const std::filesystem::path& output, const std::filesystem::path& db_path,
                int level, int threads, const std::vector<std::filesystem::path>& history,
                const std::filesystem::path& cached_db, const std::filesystem::path& index) {
    const bool delta = !history.empty() || !cached_db.empty();
    Database current(db_path);
    std::unique_ptr<StateReader> previous;
    std::unique_ptr<Database> cached;
    if (!history.empty()) {
        previous = std::make_unique<StateReader>(history.front(),
            std::vector<std::filesystem::path>(history.begin()+1, history.end()));
    } else if (!cached_db.empty()) cached = std::make_unique<Database>(cached_db);
    std::optional<endkeep::RangeWriter> ranges;
    std::optional<endkeep::RangeReader> prior;
    if (!index.empty()) {
        ranges.emplace(index);
        const auto input = cached_db.parent_path() / "ranges.idx";
        if (cached && std::filesystem::exists(input)) prior.emplace(input);
    }
    bool old_valid = previous ? previous->next() : cached && !prior && cached->valid();
    auto old_key = [&]() -> std::string_view { return previous ? std::string_view(previous->record.key) : cached->key(); };
    auto old_value = [&]() -> std::string_view { return previous ? std::string_view(previous->record.value) : cached->value(); };
    Output writer(output, delta ? "ENDKEEP\0DELTA\1"sv : "ENDKEEP\0BASE\1"sv, level, threads);
    StateHash hash, old_hash;
    std::uint64_t count=0, value_bytes=0, old_count=0, old_bytes=0, unchanged=0, changed=0, inserted=0, deleted=0;
    std::optional<StateHash> range_hash;
    auto advance_old = [&]() {
        (range_hash ? *range_hash : old_hash).record(old_key(), old_value());
        ++old_count;
        old_bytes += old_value().size();
        if (previous) old_valid = previous->next();
        else { cached->next(); old_valid = cached->valid(); }
    };
    auto erase = [&]() {
        writer.write("\0"sv);
        writer.field(old_key());
        ++deleted;
        advance_old();
    };
    auto account = [&](std::string_view key, std::string_view value) {
        hash.record(key, value);
        ++count;
        value_bytes += value.size();
    };
    auto compare = [&](std::string_view key, std::string_view value) {
        while (old_valid && old_key() < key) erase();
        const bool exists = old_valid && old_key() == key;
        const bool same = exists && old_value() == value;
        if (same) ++unchanged;
        else {
            if (delta) writer.write("\1"sv);
            writer.field(key);
            writer.field(value);
            if (exists) ++changed;
            else ++inserted;
        }
        if (exists) advance_old();
    };

    std::uint64_t skipped = 0;
    if (prior) {
        std::optional<std::string> last;
        std::vector<std::pair<std::string, std::string>> buffer;
        while (prior->next()) {
            StateHash check;
            std::size_t size = 0;
            buffer.clear();
            while (current.valid() && current.key() <= prior->end) {
                const auto key = current.key(), value = current.value();
                size += key.size() + value.size();
                // Large insertions can swamp an old interval. Retry via history
                // instead of buffering an unbounded fraction of the world.
                require(size <= 32 * 1024 * 1024 && buffer.size() < 65536, "range grew too large");
                account(key, value);
                check.record(key, value);
                buffer.emplace_back(key, value);
                current.next();
            }
            const auto digest = check.digest();
            if (buffer.size() > 2 * ranges->records || size > 2 * ranges->bytes) {
                for (const auto& [key, value] : buffer) ranges->add(key, value);
                ranges->flush();
            } else if (!buffer.empty()) {
                ranges->emit(buffer.back().first, digest);
            }

            if (digest == prior->digest) {
                unchanged += buffer.size();
                skipped += buffer.size();
            } else {
                if (last) {
                    cached->seek(*last);
                    if (cached->valid() && cached->key() == *last) cached->next();
                }
                old_valid = cached->valid();
                range_hash.emplace();
                for (const auto& [key, value] : buffer) compare(key, value);
                while (old_valid && old_key() <= prior->end) erase();
                require(range_hash->digest() == prior->digest, "cached range mismatch");
            }
            last = prior->end;
        }
        // The suffix beyond the final indexed key consists solely of inserts.
        old_valid = false;
        old_count = prior->records;
        old_bytes = prior->bytes;
    }
    while (current.valid()) {
        const auto key = current.key(), value = current.value();
        account(key, value);
        if (ranges) ranges->add(key, value);
        compare(key, value);
        current.next();
    }
    while (old_valid) erase();
    writer.finish();
    const auto state = hash.digest();
    if (ranges) ranges->finish(state, count, value_bytes);
    const auto previous_state = prior ? prior->state : old_hash.digest();
    std::cout << "{\"records\":" << count << ",\"value_bytes\":" << value_bytes
              << ",\"sha256\":\"" << state << "\",\"previous_sha256\":\"" << previous_state
              << "\",\"previous_records\":" << old_count << ",\"previous_value_bytes\":" << old_bytes
              << ",\"skipped_records\":" << skipped << ",\"unchanged\":" << unchanged << ",\"changed\":" << changed
              << ",\"inserted\":" << inserted << ",\"deleted\":" << deleted;
    writer.print_metadata();
    std::cout << "}\n";
}
}

int run_main(int argc, char** argv) {
    try {
        if (argc > 1 && std::string_view(argv[1]) == "--parent-watch") {
            // The launching Python process owns the only write end of stdin.
            // EOF means it exited; do not leave a native writer running after
            // BDS dies. The engine only writes disposable files, never HEAD.
            std::thread([] {
                char byte;
#ifdef _WIN32
                DWORD count = 0;
                (void)ReadFile(GetStdHandle(STD_INPUT_HANDLE), &byte, 1, &count, nullptr);
#else
                while (read(STDIN_FILENO, &byte, 1) < 0 && errno == EINTR) {}
#endif
                std::_Exit(EXIT_FAILURE);
            }).detach();
            --argc;
            ++argv;
        }
        if (argc == 3 && std::string_view(argv[1]) == "--unpack") {
            Input(path_arg(argv[2])).unpack();
            return 0;
        }
        if (argc == 3 && std::string_view(argv[1]) == "--inspect-object") {
            inspect_object(path_arg(argv[2]));
            return 0;
        }
        if (argc > 1 && std::string_view(argv[1]) == "--bridge") {
            require(argc >= 8, "usage: --bridge OUTPUT LEVEL THREADS BASE [DELTA ...] FIRST SECOND");
            std::vector<std::filesystem::path> history;
            for (int i = 5; i < argc; ++i) history.emplace_back(path_arg(argv[i]));
            bridge(path_arg(argv[2]), std::stoi(argv[3]), std::stoi(argv[4]), history);
            return 0;
        }
        if (argc > 1 && std::string_view(argv[1]) == "--materialize-base") {
            require(argc >= 6, "usage: --materialize-base OUTPUT LEVEL THREADS BASE [DELTA ...]");
            std::vector<std::filesystem::path> history;
            for (int i = 5; i < argc; ++i) history.emplace_back(path_arg(argv[i]));
            materialize_base(path_arg(argv[2]), std::stoi(argv[3]), std::stoi(argv[4]), history);
            return 0;
        }
        if (argc == 3 && std::string_view(argv[1]) == "--scan") {
            scan_database(path_arg(argv[2]));
            return 0;
        }
        if (argc > 1 && std::string_view(argv[1]) == "--restore-profile") {
            require(argc >= 6, "usage: --restore-profile DB BATCH_BYTES PROFILE BASE [DELTA ...]");
            const int level = endkeep::deflate::select_restore_profile(argv[4]);
            std::vector<std::filesystem::path> history;
            for (int i = 5; i < argc; ++i) history.emplace_back(path_arg(argv[i]));
            restore(path_arg(argv[2]), std::stoull(argv[3]), history, level);
            return 0;
        }
        const std::string_view mode = argc > 1 ? argv[1] : "";
        // Older engines must reject linked clones before opening the database.
        const bool linked = mode == "--logicalize-linked" || mode == "--logicalize-linked-cache";
        if (linked || mode == "--logicalize" || mode == "--logicalize-cache") {
            const bool cache = mode.ends_with("-cache");
            const int start = linked ? 3 : 2;
            require(argc >= start + 4 && (!cache || argc == start + 5), "invalid logicalize arguments");
            std::vector<std::filesystem::path> history;
            if (!cache) for (int i = start + 4; i < argc; ++i) history.emplace_back(path_arg(argv[i]));
            logicalize(path_arg(argv[start]), path_arg(argv[start + 1]), std::stoi(argv[start + 2]),
                       std::stoi(argv[start + 3]), history, cache ? path_arg(argv[start + 4]) : std::filesystem::path{},
                       linked && std::string_view(argv[2]) != "-" ? path_arg(argv[2]) : std::filesystem::path{});
            return 0;
        }
        const bool summary = argc > 1 && std::string_view(argv[1]) == "--summarize";
        const int start = summary ? 3 : 2;
        require(argc >= start + (summary ? 1 : 0),
                "usage: endkeep-replay BASE [DELTA/RUN ...] | --summarize OUTPUT DELTA/RUN ...");
        std::vector<std::filesystem::path> paths;
        for (int i = start; i < argc; ++i) paths.emplace_back(path_arg(argv[i]));
        if (summary) summarize(path_arg(argv[2]), paths);
        else replay(path_arg(argv[1]), paths);
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}


#ifdef _WIN32
int wmain(int argc, wchar_t** argv) {
    std::vector<std::string> storage;
    storage.reserve(argc);
    for (int i = 0; i < argc; ++i) {
        const int size = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, argv[i], -1, nullptr, 0, nullptr, nullptr);
        if (!size) return EXIT_FAILURE;
        std::string utf8(size, '\0');
        if (!WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, argv[i], -1, utf8.data(), size, nullptr, nullptr))
            return EXIT_FAILURE;
        utf8.resize(size - 1);
        storage.push_back(std::move(utf8));
    }
    std::vector<char*> args;
    for (auto& value : storage) args.push_back(value.data());
    return run_main(argc, args.data());
}
#else
int main(int argc, char** argv) {
    return run_main(argc, argv);
}
#endif
