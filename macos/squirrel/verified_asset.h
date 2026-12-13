#pragma once

#include <CommonCrypto/CommonDigest.h>
#include <algorithm>
#include <cstdio>
#include <memory>
#include <fcntl.h>
#include <sstream>
#include <sys/stat.h>
#include <unistd.h>

#include <string>

namespace suzu {
namespace {
using LocalFile = std::unique_ptr<FILE, decltype(&std::fclose)>;

LocalFile open_asset(const std::string &path, const std::string &size, const char *digest, std::string *bytes) {
    LocalFile file(nullptr, &std::fclose);
    int fd = open(path.c_str(), O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) return file;
    file.reset(fdopen(fd, "rb"));
    if (!file) {
        close(fd);
        return file;
    }
    struct stat st{};
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) || (st.st_mode & 0022) ||
        std::to_string(st.st_size) != size) {
        file.reset();
        return file;
    }
    CC_SHA256_CTX ctx;
    CC_SHA256_Init(&ctx);
    unsigned char buffer[65536], hash[CC_SHA256_DIGEST_LENGTH];
    for (off_t left = st.st_size; left > 0;) {
        const auto n = std::min<off_t>(sizeof buffer, left);
        if (std::fread(buffer, 1, n, file.get()) != static_cast<size_t>(n)) {
            file.reset();
            return file;
        }
        CC_SHA256_Update(&ctx, buffer, static_cast<CC_LONG>(n));
        if (bytes) bytes->append(reinterpret_cast<char *>(buffer), n);
        left -= n;
    }
    CC_SHA256_Final(hash, &ctx);
    const char hex[] = "0123456789abcdef";
    std::string actual;
    for (auto b : hash) {
        actual += hex[b >> 4];
        actual += hex[b & 15];
    }
    if (actual != digest || std::fseek(file.get(), 0, SEEK_SET)) file.reset();
    return file;
}

}  // namespace
}  // namespace suzu
