#pragma once

#include <chrono>
#include <fcitx-utils/event.h>
#include <fcitx/inputcontext.h>
#include <functional>
#include <string>

namespace suzu::fcitx5 {

// A single private connection per engine. No wait for Python, the compositor,
// or an animated frame on Fcitx's key processing path.
class PanelClient {
public:
    static constexpr int Fallback = -3;
    using Callback = std::function<void(uint64_t, int)>;
    PanelClient(fcitx::EventLoop &loop, std::string path, Callback callback);
    ~PanelClient();
    void start();
    void configure(bool enabled);
    void stop();
    bool present(fcitx::InputContext &ic, uint64_t serial, const std::string &state);
    void move(fcitx::InputContext &ic);
    void hide();

private:
    std::string cursor(fcitx::InputContext &ic);
    bool sendMessage(const std::string &data);
    bool readEvent();
    void failed();

    fcitx::EventLoop &loop_;
    std::string path_;
    Callback callback_;
    int fd_ = -1;
    pid_t pid_ = -1;
    bool ready_ = false;
    uint64_t visible_ = 0;
    std::string position_;
    std::unique_ptr<fcitx::EventSourceIO> reader_;
    std::unique_ptr<fcitx::EventSourceTime> deadline_;
    std::chrono::steady_clock::time_point retry_{};
};
} // namespace suzu::fcitx5
