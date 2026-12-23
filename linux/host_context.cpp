#include "host_context.h"

#include <fcitx-utils/utf8.h>

namespace suzu::fcitx5 {
using namespace std::chrono;
namespace {
// Walk backwards over the validated prefix without copying the document.
std::string clipped(std::string_view prefix) {
    size_t start = prefix.size();
    int units = contextLimit;
    while (start && units) {
        size_t i = start - 1;
        while (i && (prefix[i] & 0xc0) == 0x80) --i;
        units -= (start - i == 4) ? 2 : 1;
        if (units < 0 || !prefix[i]) break;
        start = i;
    }
    return std::string(prefix.substr(start));
}
} // namespace

std::optional<HostSample> HostSample::read(const fcitx::SurroundingText &s) {
    if (!s.isValid() || s.cursor() != s.anchor()) return {};
    const auto &text = s.text();
    auto it = text.begin();
    for (unsigned i = 0; i < s.cursor(); ++i) {
        if (it == text.end()) return {};
        uint32_t cp;
        it = fcitx::utf8::getNextChar(it, text.end(), &cp);
        if (!fcitx::utf8::isValidChar(cp)) return {};
    }
    return HostSample{clipped(std::string_view(text.data(), it - text.begin())), s.cursor(), text.size()};
}

HostContext::Change HostContext::update(const std::string &text, bool resetHistory, bool moved) {
    Change result{};
    result.message.generation = ++sequence_;
    result.message.resetHistory = resetHistory;
    text.copy(result.message.before, sizeof result.message.before - 1);
    result.moved = moved;
    return result;
}

std::optional<HostContext::Change> HostContext::observe(const fcitx::SurroundingText &text) {
    auto now = HostSample::read(text);
    if (!now) {
        // An active selection, invalid snapshot or deleted field is not usable.
        if (!last_ && waiting_) return {};
        last_.reset();
        predicted_.reset();
        waiting_ = true;
        return update({}, true);
    }
    // Some clients report the old caret before echoing our commit. Never
    // replace newer local text with that echo or treat it as a mouse click.
    if (now == last_ && ((!waiting_ && !predicted_) || steady_clock::now() < echoUntil_)) return {};
    const bool echo = now == predicted_;
    const bool moved = last_ && !predicted_ && last_->bytes == now->bytes && last_->cursor != now->cursor;
    const bool edited = last_.has_value() && !echo;
    last_ = std::move(now);
    waiting_ = false;
    predicted_.reset();
    if (echo) return {};
    return update(last_->before, edited, moved);
}

std::optional<HostContext::Change> HostContext::commit(std::string_view word) {
    if (waiting_ || !last_ || word.empty()) return {};
    auto count = fcitx::utf8::lengthValidated(word);
    if (count == fcitx::utf8::INVALID_LENGTH) return invalidate(true);
    const auto &base = predicted_ ? *predicted_ : *last_;
    predicted_ = HostSample{clipped(base.before + std::string(word)), base.cursor + static_cast<unsigned>(count),
                            base.bytes + word.size()};
    echoUntil_ = steady_clock::now() + milliseconds(600);
    return update(predicted_->before, false);
}

std::optional<HostContext::Change> HostContext::invalidate(bool resetHistory) {
    // Do not sample Fcitx again until the application actually reports an
    // update. The shared core already estimates ordinary BackSpace / Delete.
    if (!resetHistory && (waiting_ || !last_)) return {};
    if (resetHistory) last_.reset();
    predicted_.reset();
    waiting_ = true;
    echoUntil_ = {};
    return update({}, resetHistory);
}

} // namespace suzu::fcitx5
