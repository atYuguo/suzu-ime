#pragma once

#include "protocol.h"
#include <chrono>
#include <fcitx-utils/event.h>
#include <functional>
#include <memory>
#include <string>
#include <sys/types.h>

namespace suzu::fcitx5 {

class Client {
public:
    Client(fcitx::EventLoop &loop, std::string worker, std::function<void(int32_t)> refresh);
    ~Client();
    Client(const Client &) = delete;
    Client &operator=(const Client &) = delete;
    Status call(Request req, Response &result);

private:
    bool start();
    void stop(bool shutdown = false);
    void schedule(RefreshNotice notice);
    fcitx::EventLoop &loop_;
    std::unique_ptr<fcitx::EventSourceIO> reader_;
    std::unique_ptr<fcitx::EventSource> deferred_;
    int32_t token_ = 0;
    std::string path_;
    int fd_ = -1;
    pid_t pid_ = -1;
    std::chrono::steady_clock::time_point retry_{};
};
} // namespace suzu::fcitx5
