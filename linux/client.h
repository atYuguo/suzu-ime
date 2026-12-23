#pragma once

#include "protocol.h"
#include <chrono>
#include <string>
#include <sys/types.h>

namespace suzu::fcitx5 {

class Client {
public:
    explicit Client(std::string worker);
    ~Client();
    Client(const Client &) = delete;
    Client &operator=(const Client &) = delete;
    Status call(Request req, Response &result);

private:
    bool start();
    void stop(bool shutdown = false);
    std::string path_;
    int fd_ = -1;
    pid_t pid_ = -1;
    std::chrono::steady_clock::time_point retry_{};
};
} // namespace suzu::fcitx5
