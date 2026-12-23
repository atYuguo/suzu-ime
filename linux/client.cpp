#include "client.h"

#include <cerrno>
#include <cstdlib>
#include <fcntl.h>
#include <poll.h>
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>
#include <utility>

namespace suzu::fcitx5 {
using namespace std::chrono;

Client::Client(fcitx::EventLoop &loop, std::string worker, std::function<void(int32_t)> refresh,
               std::function<void(const SwapReply &)> swap)
    : loop_(loop), path_(std::move(worker)) {
    deferred_ = loop_.addDeferEvent([this, refresh = std::move(refresh), swap = std::move(swap)](fcitx::EventSource *) {
        if (token_) refresh(std::exchange(token_, 0));
        if (swapReply_.token) swap(std::exchange(swapReply_, {}));
        return true;
    });
    deferred_->setEnabled(false);
}
Client::~Client() { stop(true); }

bool Client::schedule(const void *packet, ssize_t size) {
    // Never re-enter the input method from a synchronous key request.
    if (size == sizeof(RefreshNotice)) {
        RefreshNotice notice{};
        std::memcpy(&notice, packet, sizeof notice);
        if (notice.token <= 0) return false;
        token_ = notice.token;
    } else if (size == sizeof swapReply_) {
        std::memcpy(&swapReply_, packet, sizeof swapReply_);
    } else return false;
    deferred_->setOneShot();
    return true;
}

bool Client::update(const ContextUpdate &context) {
    if (fd_ < 0) return false;
    if (send(fd_, &context, sizeof context, MSG_DONTWAIT | MSG_NOSIGNAL) == sizeof context) return true;
    // Never keep the old text after a missed invalidation.
    stop();
    return false;
}

bool Client::sendSwap(const SwapRequest &request) {
    swapReply_ = {};
    return fd_ >= 0 && send(fd_, &request, sizeof request, MSG_DONTWAIT | MSG_NOSIGNAL) == sizeof request;
}

bool Client::start() {
    if (path_.empty() || path_[0] != '/') return false;
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair)) return false;
    posix_spawn_file_actions_t actions;
    bool ok = false;
    if (!posix_spawn_file_actions_init(&actions)) {
        char option[] = "--refresh";
        char *argv[] = {path_.data(), option, nullptr};
        // Only pass the data locations. Never forward the desktop's D-Bus address,
        // display name, IM variables or unrelated environment to the worker.
        std::string home = "HOME=", data = "XDG_DATA_HOME=";
        if (const auto *value = std::getenv("HOME")) home += value;
        if (const auto *value = std::getenv("XDG_DATA_HOME")) data += value;
        char locale[] = "LANG=C.UTF-8";
        char *env[] = {home.data(), data.data(), locale, nullptr};
        // Only fd 0 is used for IPC. Do not inherit desktop sockets or logs.
        ok = !posix_spawn_file_actions_adddup2(&actions, pair[1], STDIN_FILENO) &&
             !posix_spawn_file_actions_addopen(&actions, 1, "/dev/null", O_WRONLY, 0) &&
             !posix_spawn_file_actions_adddup2(&actions, 1, 2) &&
             !posix_spawn_file_actions_addclosefrom_np(&actions, 3) &&
             !posix_spawn(&pid_, path_.c_str(), &actions, nullptr, argv, env);
        posix_spawn_file_actions_destroy(&actions);
    }
    close(pair[1]);
    if (!ok) {
        close(pair[0]);
        return false;
    }
    fd_ = pair[0];
    using namespace fcitx;
    reader_ = loop_.addIOEvent(fd_, IOEventFlags{IOEventFlag::In, IOEventFlag::Hup, IOEventFlag::Err},
        [this](EventSourceIO *, int, IOEventFlags) {
            SwapReply buffer{};
            const auto n = recv(fd_, &buffer, sizeof buffer, MSG_DONTWAIT | MSG_TRUNC);
            if (!schedule(&buffer, n) && (n >= 0 || (errno != EINTR && errno != EAGAIN))) stop();
            return true;
        });
    return true;
}

void Client::stop(bool shutdown) {
    reader_.reset();
    deferred_->setEnabled(false);
    token_ = 0;
    swapReply_ = {};
    if (fd_ < 0) return;
    close(fd_);
    fd_ = -1;
    // On normal shutdown allow Frost and the inference pool time to finalize.
    // Keep the short recovery bound for a failed interactive request.
    for (int i = 0; i < (shutdown ? 400 : 20); ++i) {
        const auto result = waitpid(pid_, nullptr, WNOHANG);
        if (result == pid_ || (result < 0 && errno == ECHILD)) return;
        usleep(5000);
    }
    kill(pid_, SIGKILL);
    while (waitpid(pid_, nullptr, 0) < 0 && errno == EINTR) {}
}

Status Client::call(Request req, Response &result) {
    if (req.op == Op::Clear || req.op == Op::Activate) {
        token_ = 0;
        swapReply_ = {};
    }
    const bool cold = fd_ < 0;
    if (cold && (req.op != Op::Activate || steady_clock::now() < retry_)) return Status::Failed;
    if ((!cold || start()) && sendPacket(fd_, req)) {
        pollfd pfd{fd_, POLLIN, 0};
        // Recreating a Rime session after focus/reset can load the same
        // dictionaries as the first activation. Keep key requests bounded.
        const auto deadline = steady_clock::now() + (req.op == Op::Activate ? 600ms : 250ms);
        do {
            const auto left = ceil<milliseconds>(deadline - steady_clock::now()).count();
            if (left <= 0) break;
            int n = poll(&pfd, 1, static_cast<int>(left));
            if (n < 0 && errno == EINTR) continue;
            if (n > 0 && (pfd.revents & POLLIN)) {
                const auto size = recv(fd_, &result, sizeof result, MSG_TRUNC);
                if (schedule(&result, size)) continue;
                if (size == sizeof result && result.valid() &&
                    (result.status == Status::Ready || result.status == Status::Deploying))
                    return result.status;
            }
            break;
        } while (true);
    }
    // Never replay a key after a timeout. A late commit belongs to the old focus.
    stop();
    retry_ = steady_clock::now() + 1s;
    return Status::Failed;
}
} // namespace suzu::fcitx5
