#include "sync/userdb_sync.h"

#include <filesystem>
#include <fstream>
#include <sstream>
#include <vector>
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

namespace fs = std::filesystem;

namespace suzu::input::sync {

namespace {

fs::path upath(const std::string & s) { return fs::u8path(s); }

bool read_file(const fs::path & p, std::string * out, int64_t limit = kMaxSnapshotBytes) {
    std::error_code ec;
    const auto size = fs::file_size(p, ec);
    if (ec || static_cast<int64_t>(size) > limit) return false;
    std::ifstream in(p, std::ios::binary);
    if (!in) return false;
    std::ostringstream o;
    o << in.rdbuf();
    *out = o.str();
    return true;
}

bool write_atomic(const fs::path & p, const std::string & text) {
    std::error_code ec;
    fs::create_directories(p.parent_path(), ec);
    fs::path tmp = p;
    tmp += ".tmp";
    {
        std::ofstream out(tmp, std::ios::binary | std::ios::trunc);
        if (!out) return false;
        out << text;
        out.flush();
        if (!out) {
            fs::remove(tmp, ec);
            return false;
        }
    }
    fs::rename(tmp, p, ec);
    if (ec) {
        fs::remove(tmp, ec);
        return false;
    }
    return true;
}

std::string trim(const std::string & s) {
    size_t a = 0, b = s.size();
    while (a < b && (s[a] == ' ' || s[a] == '\t' || s[a] == '\r')) a++;
    while (b > a && (s[b - 1] == ' ' || s[b - 1] == '\t' || s[b - 1] == '\r')) b--;
    return s.substr(a, b - a);
}

bool valid_id(const std::string & id) {
    if (id.empty() || id.size() > 128) return false;
    for (unsigned char c : id)
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '_'))
            return false;
    return true;
}

bool valid_db_name(const std::string & name) { return valid_id(name); }

}  // namespace

std::string installation_value(const std::string & user_dir, const std::string & key) {
    std::string text;
    if (!read_file(upath(user_dir) / "installation.yaml", &text, 1 << 20)) return {};
    std::istringstream in(text);
    std::string line;
    while (std::getline(in, line)) {
        if (line.rfind(key + ":", 0) != 0) continue;
        std::string v = trim(line.substr(key.size() + 1));
        if (v.size() >= 2 && v.front() == '"' && v.back() == '"') {
            std::string out;
            for (size_t i = 1; i + 1 < v.size(); i++) {
                if (v[i] == '\\' && i + 2 < v.size()) i++;
                out += v[i];
            }
            return out;
        }
        if (v.size() >= 2 && v.front() == '\'' && v.back() == '\'') return v.substr(1, v.size() - 2);
        return v;
    }
    return {};
}

bool local_item(const fs::path & path) {
    if (path.empty()) return false;
#ifdef _WIN32
    if (path.native().rfind(L"\\\\", 0) == 0) return false;
    const auto attr = GetFileAttributesW(path.c_str());
    if (attr != INVALID_FILE_ATTRIBUTES) return (attr & FILE_ATTRIBUTE_REPARSE_POINT) == 0;
    const auto e = GetLastError();
    return e == ERROR_FILE_NOT_FOUND || e == ERROR_PATH_NOT_FOUND;
#else
    std::error_code ec;
    const auto status = fs::symlink_status(path, ec);
    return ec == std::errc::no_such_file_or_directory || (!ec && !fs::is_symlink(status));
#endif
}

bool local_snapshot(const fs::path & file) {
    const auto dir = file.parent_path(), root = dir.parent_path();
    auto tmp = file;
    tmp += ".tmp";
    return valid_id(dir.filename().u8string()) && local_item(root) && local_item(dir) &&
           local_item(file) && local_item(tmp);
}

std::string installation_id(const std::string & user_dir) {
    const auto id = installation_value(user_dir, "installation_id");
    return valid_id(id) ? id : std::string();
}

std::string sync_dir(const std::string & user_dir) {
    return (upath(user_dir) / "sync").u8string();
}

bool normalize_snapshot(const std::string & in, const std::string & db_name, std::string * out, std::string * err) {
    if (!valid_db_name(db_name)) {
        *err = "词典名不合法";
        return false;
    }
    std::string text;
    text.reserve(in.size());
    for (char c : in)
        if (c != '\r') text += c;
    bool is_userdb = false, has_name = false;
    std::string o;
    o.reserve(text.size() + 32);
    size_t s = 0;
    while (s < text.size()) {
        size_t e = text.find('\n', s);
        if (e == std::string::npos) e = text.size();
        std::string line = text.substr(s, e - s);
        if (line.rfind("#@/db_type\t", 0) == 0) is_userdb = line.substr(11) == "userdb";
        if (line.rfind("#@/db_name\t", 0) == 0) {
            line = "#@/db_name\t" + db_name;
            has_name = true;
        }
        o += line;
        o += '\n';
        s = e + 1;
    }
    if (!is_userdb || !has_name) {
        *err = "不是 Rime 用户词典快照";
        return false;
    }
    *out = std::move(o);
    return true;
}

SuzuStatus stage_peer_snapshot(const std::string & user_dir, const std::string & peer_id, const std::string & db_name,
                               const std::string & snapshot, std::string * err) {
    err->clear();
    if (!valid_id(peer_id)) {
        *err = "设备 id 不合法";
        return SUZU_E_INVALID_ARGUMENT;
    }
    if (peer_id == installation_id(user_dir)) {
        *err = "不能用本机的 id";
        return SUZU_E_INVALID_ARGUMENT;
    }
    if (static_cast<int64_t>(snapshot.size()) > kMaxSnapshotBytes) {
        *err = "快照过大";
        return SUZU_E_INVALID_ARGUMENT;
    }
    std::string text;
    if (!normalize_snapshot(snapshot, db_name, &text, err)) return SUZU_E_VALIDATION;
    const fs::path file = upath(sync_dir(user_dir)) / peer_id / (db_name + ".userdb.txt");
    if (!local_snapshot(file) || !write_atomic(file, text)) {
        *err = "写不进同步目录";
        return SUZU_E_IO;
    }
    return SUZU_OK;
}

void remove_peer_snapshot(const std::string & user_dir, const std::string & peer_id) {
    if (!valid_id(peer_id) || peer_id == installation_id(user_dir)) return;
    std::error_code ec;
    const auto dir = upath(sync_dir(user_dir)) / peer_id;
    if (local_item(dir.parent_path()) && local_item(dir)) fs::remove_all(dir, ec);
    if (!local_item(upath(user_dir) / "suzu_sync") || !local_item(upath(sent_snapshot_dir(user_dir)))) return;
    for (const char * name : {".txt", ".prev.txt"}) fs::remove(upath(sent_snapshot_dir(user_dir)) / (peer_id + name), ec);
}

std::string sent_snapshot_dir(const std::string & user_dir) { return (upath(user_dir) / "suzu_sync" / "sent").u8string(); }

std::string read_peer_snapshot(const std::string & user_dir, const std::string & peer_id, const std::string & db_name) {
    std::string out;
    if (!valid_id(peer_id) || !valid_db_name(db_name) || peer_id == installation_id(user_dir)) return {};
    const auto file = upath(sync_dir(user_dir)) / peer_id / (db_name + ".userdb.txt");
    if (!local_snapshot(file) || !read_file(file, &out)) return {};
    return out;
}

SuzuStatus read_own_snapshot(const std::string & user_dir, const std::string & db_name, std::string * out) {
    const std::string id = installation_id(user_dir);
    if (!valid_id(id) || !valid_db_name(db_name)) return SUZU_E_NOT_READY;
    const fs::path file = upath(sync_dir(user_dir)) / id / (db_name + ".userdb.txt");
    std::error_code ec;
    if (!local_snapshot(file)) return SUZU_E_IO;
    if (!fs::exists(file, ec)) return SUZU_E_NOT_FOUND;
    return read_file(file, out) ? SUZU_OK : SUZU_E_IO;
}

}  // namespace suzu::input::sync
