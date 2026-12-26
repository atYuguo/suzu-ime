#include "settings/assets.h"

#include <cmath>
#include <ctime>
#include <filesystem>
#include <map>
#include <mutex>
#include <tuple>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <sys/stat.h>
#endif

#include "settings/models/model_manager.h"

namespace fs = std::filesystem;

namespace suzu::input::assets {

namespace {

// 仅复用本进程算出的摘要。旧版用户目录里的 .asset_hashes 可以被改写，不作为信任来源。
// 同路径文件被替换或者还原了修改时间，也要检查文件标识与元数据变更时间。
struct Stamp {
    uint64_t size, device, id, mtime, change;
    bool operator==(const Stamp & o) const {
        return std::tie(size, device, id, mtime, change) == std::tie(o.size, o.device, o.id, o.mtime, o.change);
    }
};

bool stamp_of(const fs::path & p, Stamp * out) {
#ifdef _WIN32
    HANDLE file = CreateFileW(p.c_str(), FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                              nullptr, OPEN_EXISTING, 0, nullptr);
    if (file == INVALID_HANDLE_VALUE) return false;
    BY_HANDLE_FILE_INFORMATION info{};
    FILE_BASIC_INFO basic{};
    const bool ok = GetFileType(file) == FILE_TYPE_DISK && GetFileInformationByHandle(file, &info) &&
                    GetFileInformationByHandleEx(file, FileBasicInfo, &basic, sizeof basic);
    CloseHandle(file);
    if (!ok || (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) return false;
    *out = {(uint64_t(info.nFileSizeHigh) << 32) | info.nFileSizeLow, info.dwVolumeSerialNumber,
            (uint64_t(info.nFileIndexHigh) << 32) | info.nFileIndexLow,
            uint64_t(basic.LastWriteTime.QuadPart), uint64_t(basic.ChangeTime.QuadPart)};
#else
    struct stat st{};
    if (::stat(p.c_str(), &st) || !S_ISREG(st.st_mode)) return false;
    const auto ns = [](const timespec & t) { return uint64_t(t.tv_sec) * 1000000000 + t.tv_nsec; };
#ifdef __APPLE__
    const auto mtime = ns(st.st_mtimespec), change = ns(st.st_ctimespec);
#else
    const auto mtime = ns(st.st_mtim), change = ns(st.st_ctim);
#endif
    *out = {uint64_t(st.st_size), uint64_t(st.st_dev), uint64_t(st.st_ino), mtime, change};
#endif
    return true;
}

bool matches(const fs::path & p, const Stamp & st, const std::string & sha) {
    static std::mutex mu;
    static std::map<std::string, std::pair<Stamp, std::string>> cache;
    const auto key = p.generic_u8string();
    bool cacheable = st.change != 0 && st.id != 0;
    // 部分文件系统的变更时间会按时钟节拍取整。刚写完又被覆盖的文件不能命中同一时间戳。
#ifdef _WIN32
    FILETIME now{};
    GetSystemTimeAsFileTime(&now);
    const auto ticks = (uint64_t(now.dwHighDateTime) << 32) | now.dwLowDateTime;
    cacheable = cacheable && ticks > st.change && ticks - st.change > 10000000;
#else
    const auto now = std::time(nullptr);
    cacheable = cacheable && now > 0 && uint64_t(now) > st.change / 1000000000 + 1;
#endif
    if (cacheable) {
        std::lock_guard<std::mutex> lock(mu);
        auto hit = cache.find(key);
        if (hit != cache.end() && hit->second.first == st) return hit->second.second == sha;
    }
    std::string hex;
    uint64_t n = 0;
    Stamp after;
    if (!models::sha256_file(p.u8string(), &hex, &n) || n != st.size ||
        !stamp_of(p, &after) || !(st == after)) return false;
    if (cacheable) {
        std::lock_guard<std::mutex> lock(mu);
        if (cache.size() >= 128) cache.clear();
        cache[key] = {st, hex};
    }
    return hex == sha;
}

std::string lower(std::string s) {
    for (auto & ch : s) if (ch >= 'A' && ch <= 'F') ch = (char)(ch - 'A' + 'a');
    return s;
}

}  // namespace

bool plain_name(const std::string & name) {
    return !name.empty() && name != "." && name != ".." && name.find_first_of("/\\:") == std::string::npos &&
           name.find('\0') == std::string::npos;
}

uint64_t byte_count(double size) {
    return size >= 1 && size <= 10'000'000'000 && std::floor(size) == size ? static_cast<uint64_t>(size) : 0;
}

bool complete(uint64_t size, const std::string & sha256, uint64_t vocab_size, const std::string & vocab_sha256) {
    const auto digest = [](const std::string & s) {
        return s.size() == 64 && s.find_first_not_of("0123456789abcdefABCDEF") == std::string::npos;
    };
    return size && size <= 10'000'000'000 && vocab_size && vocab_size <= 10'000'000 && digest(sha256) && digest(vocab_sha256);
}

bool verified(const std::string & path, uint64_t size, const std::string & sha256) {
    const auto p = fs::u8path(path);
    Stamp st;
    return size && sha256.size() == 64 && stamp_of(p, &st) && st.size == size && matches(p, st, lower(sha256));
}

std::string locate(const Want & want, const std::string & own_dir, const std::vector<std::string> & other_dirs) {
    std::error_code ec;
    const std::string sha = lower(want.sha256);
    const bool known = sha.size() == 64 && want.size != 0;
    std::string found;
    if (!want.name.empty() && !own_dir.empty()) {
        const fs::path own = fs::u8path(own_dir) / fs::u8path(want.name);
        Stamp st;
        // 自己目录里的文件：大小已知时要一致；有摘要时还要校验值一致。不合格的不算，继续在其他目录里找
        if (stamp_of(own, &st) && (want.size == 0 || st.size == want.size) &&
            (sha.empty() || (known && matches(own, st, sha))))
            found = own.generic_u8string();
    }
    if (found.empty() && known) {
        for (const auto & d : other_dirs) {
            if (d.empty()) continue;
            fs::directory_iterator it(fs::u8path(d), ec), end;
            if (ec) { ec.clear(); continue; }
            for (; it != end && found.empty(); it.increment(ec)) {
                if (ec) break;
                Stamp st;
                if (!stamp_of(it->path(), &st) || st.size != want.size) continue;
                if (matches(it->path(), st, sha)) found = it->path().generic_u8string();
            }
            if (!found.empty()) break;
        }
    }
    return found;
}

bool inside(const std::string & path, const std::string & dir) {
    if (path.empty() || dir.empty()) return false;
    std::error_code ec;
    const fs::path p = fs::weakly_canonical(fs::u8path(path), ec);
    if (ec) return false;
    const fs::path d = fs::weakly_canonical(fs::u8path(dir), ec);
    if (ec) return false;
    auto pi = p.begin();
    for (auto di = d.begin(); di != d.end(); ++di, ++pi) {
        if (pi == p.end()) return false;
        if (*di == fs::path()) continue;
        if (*pi != *di) return false;
    }
    return pi != p.end();
}

}  // namespace suzu::input::assets
