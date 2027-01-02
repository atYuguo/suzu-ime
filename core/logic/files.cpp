#include "logic/files.h"

#include <cstdio>
#include <filesystem>
#include <fstream>
#ifndef _WIN32
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace suzu::logic {
namespace {
std::FILE * private_file(const std::string & path, bool append) {
#ifdef _WIN32
    return _wfopen(std::filesystem::u8path(path).c_str(), append ? L"ab" : L"wbx");
#else
    const int flags = O_WRONLY | O_CLOEXEC | O_CREAT | O_NOFOLLOW | (append ? O_APPEND : O_EXCL);
    const int fd = ::open(path.c_str(), flags, 0600);
    if (fd < 0) return nullptr;
    struct stat st{};
    if (::fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_nlink == 1 &&
        ((st.st_mode & 077) == 0 || ::fchmod(fd, 0600) == 0)) {
        if (auto * f = ::fdopen(fd, append ? "ab" : "wb")) return f;
    }
    ::close(fd);
    return nullptr;
#endif
}
}  // namespace

bool file_exists(const std::string & path) {
    std::FILE * f = std::fopen(path.c_str(), "r");
    if (!f) return false;
    std::fclose(f);
    return true;
}

long long file_size(const std::string & path) {
    std::FILE * f = std::fopen(path.c_str(), "rb");
    if (!f) return -1;
    std::fseek(f, 0, SEEK_END);
    long long s = std::ftell(f);
    std::fclose(f);
    return s;
}

bool append_text(const std::string & path, const std::string & text, long long * size_before) {
    std::FILE * f = private_file(path, true);   // 二进制：Windows 上也写 \n，不转成 \r\n
    if (!f) { if (size_before) *size_before = -1; return false; }
    if (size_before) {
        std::fseek(f, 0, SEEK_END);
        *size_before = std::ftell(f);
    }
    const bool ok = std::fwrite(text.data(), 1, text.size(), f) == text.size();
    return std::fclose(f) == 0 && ok;
}

bool replace_file(const std::string & src, const std::string & dst) {
    // 保留既有文件直至原子替换成功，包括目标被占用或磁盘出错的情况。
    std::error_code ec;
    std::filesystem::rename(std::filesystem::u8path(src), std::filesystem::u8path(dst), ec);
    return !ec;
}

bool read_lines(const std::string & path, std::vector<std::string> & out) {
    std::ifstream in(path, std::ios::binary);
    if (!in) return false;
    std::string line;
    while (std::getline(in, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        out.push_back(line);
    }
    return in.eof() && !in.bad();
}

bool replace_text(const std::string & path, const std::string & text) {
    if (path.empty()) return false;
    const std::string tmp = path + ".nv-tmp";
    std::FILE * f = private_file(tmp, false);
    if (!f) return false;
    const bool complete = std::fwrite(text.data(), 1, text.size(), f) == text.size();
    if (std::fclose(f) == 0 && complete && replace_file(tmp, path)) return true;
    std::error_code ec;
    std::filesystem::remove(std::filesystem::u8path(tmp), ec);
    return false;
}

bool remove_recent_line(const std::string & path, const std::string & line) {
    std::vector<std::string> lines;
    if (path.empty() || !read_lines(path, lines)) return false;
    const size_t stop = lines.size() > 64 ? lines.size() - 64 : 0;
    for (size_t i = lines.size(); i > stop; i--) {
        if (lines[i - 1] != line) continue;
        lines.erase(lines.begin() + static_cast<std::ptrdiff_t>(i - 1));
        std::string text;
        for (const auto & x : lines) text += x + "\n";
        return replace_text(path, text);
    }
    return false;
}

}  // namespace suzu::logic
