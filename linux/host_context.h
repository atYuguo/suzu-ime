#pragma once

#include "protocol.h"
#include <chrono>
#include <fcitx/surroundingtext.h>
#include <optional>
#include <string>
#include <string_view>

namespace suzu::fcitx5 {

// The full document remains owned by Fcitx. Keep a bounded prefix of the
// caret only for the lifetime of this focus. Offsets from Fcitx count scalars.
struct HostSample {
    std::string before;
    unsigned cursor;
    size_t bytes;
    static std::optional<HostSample> read(const fcitx::SurroundingText &text);
    bool operator==(const HostSample &) const = default;
};

class HostContext {
public:
    struct Change {
        ContextUpdate message;
        bool moved = false;
    };

    std::optional<Change> observe(const fcitx::SurroundingText &text);
    std::optional<Change> commit(std::string_view word);
    std::optional<Change> invalidate(bool resetHistory);
    bool confirmed() const { return last_ && !predicted_ && !waiting_; }
    bool matches(const fcitx::SurroundingText &text) const {
        return confirmed() && last_ == HostSample::read(text);
    }

private:
    Change update(const std::string &text, bool resetHistory, bool moved = false);
    uint64_t sequence_ = 0;
    std::optional<HostSample> last_, predicted_;
    std::chrono::steady_clock::time_point echoUntil_{};
    bool waiting_ = false;
};

} // namespace suzu::fcitx5
