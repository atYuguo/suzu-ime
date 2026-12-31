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
    Client(fcitx::EventLoop &loop, std::string worker, std::function<void(int32_t)> refresh,
           std::function<void(const SwapReply &)> swap, std::function<void()> disconnected);
    ~Client();
    Client(const Client &) = delete;
    Client &operator=(const Client &) = delete;
    Status call(Request req, Response &result);
    bool recovering() const { return repliesToDiscard_ != 0; }
    bool update(const ContextUpdate &context);
    bool sendSwap(const SwapRequest &request);

private:
    bool start();
    void stop(bool shutdown = false);
    bool recover();
    bool readEvent();
    void cancelNotices();
    bool schedule(const void *packet, ssize_t size);
    fcitx::EventLoop &loop_;
    std::unique_ptr<fcitx::EventSourceIO> reader_;
    std::unique_ptr<fcitx::EventSource> deferred_;
    std::unique_ptr<fcitx::EventSourceTime> recoveryTimer_;
    std::function<void()> disconnected_;
    int repliesToDiscard_ = 0;
    int32_t token_ = 0;
    SwapReply swapReply_{};
    std::string path_;
    int fd_ = -1;
    pid_t pid_ = -1;
    std::chrono::steady_clock::time_point retry_{};
};
} // namespace suzu::fcitx5
