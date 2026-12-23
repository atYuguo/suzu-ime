#pragma once

#include "cursor_swap_ipc.h"
#include <chrono>
#include <fcitx-utils/event.h>
#include <fcitx-utils/trackableobject.h>
#include <fcitx/inputcontext.h>
#include <functional>
#include <memory>
#include <optional>
#include <string>
#include <vector>

namespace fcitx {
class CandidateList;
}

namespace suzu::fcitx5 {

struct SwapContext {
    fcitx::InputContext *ic;
    uint64_t version;
    bool horizontal = true;
};

class CursorSwap : public fcitx::TrackableObject<CursorSwap> {
public:
    // read() supplies a live, authorized, non-composing input context or
    // nullopt. Recheck on every transition, including a candidate click.
    CursorSwap(fcitx::EventLoop &loop, std::function<bool(const SwapRequest &)> send,
               std::function<std::optional<SwapContext>()> read, std::function<void(bool)> replacing);
    void onMove();
    void revalidate();
    bool key(fcitx::KeyEvent &event); // true skips ordinary Rime dispatch
    void receive(const SwapReply &reply);
    void cancel();

private:
    struct Snapshot {
        fcitx::TrackableObjectReference<fcitx::InputContext> ic;
        uint64_t version;
        unsigned int caret;
        size_t bytes;
        SwapRequest request;
    };
    struct Option {
        int offset, length;
        std::string word;
    };

    bool begin(fcitx::InputContext *manual);
    bool query();
    std::optional<SwapContext> match(const Snapshot &snapshot) const;
    bool parse(const SwapReply &reply);
    void choose(fcitx::InputContext *ic, uint64_t token, size_t index);

    std::function<bool(const SwapRequest &)> send_;
    std::function<std::optional<SwapContext>()> read_;
    std::function<void(bool)> replacing_;
    std::unique_ptr<fcitx::EventSourceTime> timer_;
    std::chrono::steady_clock::time_point deadline_;
    uint64_t token_ = 0;
    std::optional<Snapshot> current_;
    bool querying_ = false;
    std::vector<Option> options_;
    std::weak_ptr<fcitx::CandidateList> menu_;
};

} // namespace suzu::fcitx5
