#pragma once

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
    static constexpr int Resume = -4;
    using Callback = std::function<void(uint64_t, int)>;
    PanelClient(fcitx::EventLoop &loop, std::string path, Callback callback);
    ~PanelClient();
    void start();
    void configure(bool enabled);
    bool present(fcitx::InputContext &ic, uint64_t serial, const std::string &state);
    void move(fcitx::InputContext &ic);
    void hide();

private:
    bool launch(const char *address);
    void disconnect();
    void conceal();
    std::string cursor(fcitx::InputContext &ic);
    bool sendMessage(const std::string &data);
    bool readEvent();
    void failed(const char *reason);

    fcitx::EventLoop &loop_;
    std::string path_;
    Callback callback_;
    int fd_ = -1;
    pid_t pid_ = -1;
    bool ready_ = false;
    bool waiting_ = false;
    // A desired page can temporarily be shown by Fcitx. Only a visible
    // frame can acknowledge a draw or send a selection back.
    uint64_t desired_ = 0;
    uint64_t visible_ = 0;
    std::string position_;
    std::unique_ptr<fcitx::EventSourceIO> reader_;
    std::unique_ptr<fcitx::EventSourceTime> deadline_;
    std::unique_ptr<fcitx::EventSourceTime> retry_;
    static constexpr uint64_t firstRetryUsec = 250000;
    uint64_t retryDelay_ = firstRetryUsec;
};
} // namespace suzu::fcitx5
