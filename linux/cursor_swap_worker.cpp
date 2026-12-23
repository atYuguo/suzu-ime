#include "cursor_swap_worker.h"
#include "logic/utf8.h"
#include "suzu_core.h"

#include <cstring>
#include <sys/socket.h>
#include <utility>

namespace suzu::fcitx5 {

SwapWorker::SwapWorker(SuzuCore *core, int fd) : core_(core), fd_(fd) {}

SwapWorker::~SwapWorker() {
    if (!thread_.joinable()) return;
    cancel();
    {
        std::lock_guard lock(mutex_);
        stopping_ = true;
    }
    wake_.notify_one();
    thread_.join();
}

void SwapWorker::cancel() {
    std::lock_guard lock(mutex_);
    next_ = {};
    if (active_) {
        active_ = 0;
        suzu_core_cursor_swap_cancel(core_);
    }
}

void SwapWorker::submit(const SwapRequest &request) {
    cancel();
    if (!request.token || request.cursor < 0 || request.cursor > swapBefore ||
        request.text[sizeof request.text - 1]) return;
    const int length = logic::utf8_len(request.text);
    if (length <= request.cursor || length > request.cursor + swapAfter) return;

    if (!thread_.joinable()) {
        try {
            thread_ = std::thread(&SwapWorker::run, this);
        } catch (const std::system_error &) {
            return; // A failed background lookup must not interrupt typing.
        }
    }
    {
        std::lock_guard lock(mutex_);
        next_ = request;
    }
    wake_.notify_one();
}

void SwapWorker::run() {
    std::unique_lock lock(mutex_);
    while (true) {
        wake_.wait(lock, [this] { return stopping_ || next_.token; });
        if (stopping_) return;
        auto request = std::exchange(next_, SwapRequest{});
        active_ = request.token;
        lock.unlock();

        // This API only uses the inference engine. Never access a Rime session
        // here or wait for the socket to drain on behalf of a stale offer.
        SwapReply reply{request.token, {}};
        char *lines = nullptr;
        const auto status = suzu_core_cursor_swap(core_, request.text, request.cursor, &lines);
        if (status == SUZU_OK && lines && std::strlen(lines) < sizeof reply.lines)
            std::memcpy(reply.lines, lines, std::strlen(lines));
        suzu_string_free(lines);
        lock.lock();
        if (active_ == request.token)
            send(fd_, &reply, sizeof reply, MSG_DONTWAIT | MSG_NOSIGNAL);
        active_ = 0;
    }
}

} // namespace suzu::fcitx5
