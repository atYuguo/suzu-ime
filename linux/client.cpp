#include "client.h"

#include <cerrno>
#include <cstdlib>
#include <fcitx-utils/log.h>
#include <fcntl.h>
#include <poll.h>
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>
#include <utility>

namespace suzu::fcitx5 {
using namespace std::chrono;

Client::Client(fcitx::EventLoop &loop, std::string worker, std::function<void(int32_t)> refresh,
               std::function<void(const SwapReply &)> swap, std::function<void()> disconnected)
    : loop_(loop), disconnected_(std::move(disconnected)), path_(std::move(worker)) {
    deferred_ = loop_.addDeferEvent([this, refresh = std::move(refresh), swap = std::move(swap)](fcitx::EventSource *) {
        if (token_) refresh(std::exchange(token_, 0));
        if (swapReply_.token) swap(std::exchange(swapReply_, {}));
        return true;
    });
    deferred_->setEnabled(false);
    recoveryTimer_ = loop_.addTimeEvent(CLOCK_MONOTONIC, 0, 5000,
        [this](fcitx::EventSourceTime *, uint64_t) {
            FCITX_WARN() << "Suzu worker recovery timed out";
            stop();
            return true;
        });
    recoveryTimer_->setEnabled(false);
}
Client::~Client() { stop(true); }

void Client::cancelNotices() {
    deferred_->setEnabled(false);
    token_ = 0;
    swapReply_ = {};
}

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
    if (fd_ < 0 || recovering()) return false;
    if (send(fd_, &context, sizeof context, MSG_DONTWAIT | MSG_NOSIGNAL) == sizeof context) return true;
    // Never keep the old text after a missed invalidation.
    stop();
    return false;
}

bool Client::sendSwap(const SwapRequest &request) {
    swapReply_ = {};
    return fd_ >= 0 && !recovering() &&
           send(fd_, &request, sizeof request, MSG_DONTWAIT | MSG_NOSIGNAL) == sizeof request;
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
        [this](EventSourceIO *, int, IOEventFlags) { return readEvent(); });
    return true;
}

bool Client::recover() {
    // One request is outstanding. Clear destroys the old session without
    // committing. Drain both ordered replies before allowing a new activation.
    cancelNotices();
    const Request clear{Op::Clear};
    if (send(fd_, &clear, sizeof clear, MSG_DONTWAIT | MSG_NOSIGNAL) != sizeof clear) return false;
    repliesToDiscard_ = 2;
    recoveryTimer_->setNextInterval(2000000);
    recoveryTimer_->setOneShot();
    return true;
}

bool Client::readEvent() {
    Response buffer;
    const auto n = recv(fd_, &buffer, sizeof buffer, MSG_DONTWAIT | MSG_TRUNC);
    if (n < 0 && (errno == EINTR || errno == EAGAIN)) return true;
    if (recovering()) {
        if (n == sizeof(RefreshNotice) || n == sizeof(SwapReply)) return true;
        if (n == sizeof buffer && buffer.valid() &&
            (repliesToDiscard_ > 1 || buffer.status == Status::Ready)) {
            if (--repliesToDiscard_ == 0) {
                recoveryTimer_->setEnabled(false);
                FCITX_INFO() << "Suzu worker recovered";
            }
            return true;
        }
    } else if (schedule(&buffer, n)) return true;
    // Unexpected exit between keys: invalidate the page now, so the next
    // key starts a fresh session instead of being sent to a dead child.
    stop();
    disconnected_();
    return true;
}

void Client::stop(bool shutdown) {
    reader_.reset();
    recoveryTimer_->setEnabled(false);
    repliesToDiscard_ = 0;
    cancelNotices();
    if (fd_ < 0) return;
    close(fd_);
    fd_ = -1;
    // On normal shutdown allow Frost and the inference pool time to finalize.
    // Keep the short recovery bound for a failed interactive request.
    const auto pid = std::exchange(pid_, -1);
    int status = 0;
    pid_t result;
    for (int i = 0; ; ++i) {
        result = waitpid(pid, &status, WNOHANG);
        if (result == pid || (result < 0 && errno != EINTR)) break;
        if (i >= (shutdown ? 400 : 20)) {
            FCITX_WARN() << "Suzu worker did not exit after disconnect, terminating";
            kill(pid, SIGKILL);
            do { result = waitpid(pid, &status, 0); } while (result < 0 && errno == EINTR);
            break;
        }
        usleep(5000);
    }
    if (result == pid && WIFSIGNALED(status)) {
        FCITX_WARN() << "Suzu worker exited on signal " << WTERMSIG(status);
    } else if (result == pid && WIFEXITED(status) && (!shutdown || WEXITSTATUS(status))) {
        FCITX_WARN() << "Suzu worker exited with status " << WEXITSTATUS(status);
    }
}

Status Client::call(Request req, Response &result) {
    if (recovering()) return Status::Failed;
    if (req.op == Op::Clear || req.op == Op::Activate) cancelNotices();
    const bool cold = fd_ < 0;
    if (cold && (req.op != Op::Activate || steady_clock::now() < retry_)) return Status::Failed;
    if ((!cold || start()) && send(fd_, &req, sizeof req, MSG_DONTWAIT | MSG_NOSIGNAL) == sizeof req) {
        pollfd pfd{fd_, POLLIN, 0};
        // Allow a transient scheduling delay on edits. Background refresh and
        // focus cleanup keep their shorter budget. Normal replies return at once.
        const auto deadline = steady_clock::now() +
            (req.op == Op::Clear || req.op == Op::Refresh ? 250ms : 600ms);
        do {
            const auto left = ceil<milliseconds>(deadline - steady_clock::now()).count();
            int n = left > 0 ? poll(&pfd, 1, static_cast<int>(left)) : 0;
            if (!n) {
                FCITX_WARN() << "Suzu worker request timed out, discarding late replies";
                if (recover()) return Status::Failed;
                break;
            }
            if (n < 0 && errno == EINTR) continue;
            if (n > 0 && (pfd.revents & POLLIN)) {
                const auto size = recv(fd_, &result, sizeof result, MSG_TRUNC | MSG_DONTWAIT);
                if (size < 0 && (errno == EINTR || errno == EAGAIN)) continue;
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
