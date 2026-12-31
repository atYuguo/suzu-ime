#include "panel_client.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <fcitx-utils/log.h>
#include <fcntl.h>
#include <spawn.h>
#include <sstream>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

namespace suzu::fcitx5 {
using namespace fcitx;
using std::to_string;

PanelClient::PanelClient(EventLoop &loop, std::string path, Callback callback)
    : loop_(loop), path_(std::move(path)), callback_(std::move(callback)) {
    deadline_ = loop_.addTimeEvent(CLOCK_MONOTONIC, 0, 5000, [this](EventSourceTime *, uint64_t) {
        failed(ready_ ? "frame timeout" : "startup timeout");
        return true;
    });
    deadline_->setEnabled(false);
    retry_ = loop_.addTimeEvent(CLOCK_MONOTONIC, 0, 5000, [this](EventSourceTime *, uint64_t) {
        retry_->setEnabled(false);
        if (desired_) start();
        return true;
    });
    retry_->setEnabled(false);
}
PanelClient::~PanelClient() { disconnect(); }

void PanelClient::configure(bool enabled) {
    if (!enabled) {
        desired_ = 0;
        disconnect();
    }
    retry_->setEnabled(false);
    retryDelay_ = firstRetryUsec;
}

void PanelClient::start() {
    if (fd_ >= 0 || path_.empty() || path_[0] != '/' || retry_->isEnabled()) return;
    const char *address = std::getenv("DBUS_SESSION_BUS_ADDRESS");
    if (!address || !std::string_view(address).starts_with("unix:") || strchr(address, ';')) return;
    if (!launch(address)) failed("launch failed");
}

bool PanelClient::launch(const char *address) {
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair)) return false;
    posix_spawn_file_actions_t actions;
    bool ok = false;
    if (!posix_spawn_file_actions_init(&actions)) {
        std::string home = "HOME=", data = "XDG_DATA_HOME=", bus = "DBUS_SESSION_BUS_ADDRESS=";
        if (auto value = std::getenv("HOME")) home += value;
        if (auto value = std::getenv("XDG_DATA_HOME")) data += value;
        bus += address;
        char locale[] = "LANG=C.UTF-8";
        char *env[] = {home.data(), data.data(), bus.data(), locale, nullptr};
        char *argv[] = {path_.data(), nullptr};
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
    reader_ = loop_.addIOEvent(fd_, IOEventFlags{IOEventFlag::In, IOEventFlag::Hup, IOEventFlag::Err},
        [this](EventSourceIO *, int, IOEventFlags) { return readEvent(); });
    deadline_->setNextInterval(3000000);
    deadline_->setOneShot();
    return true;
}

void PanelClient::disconnect() {
    deadline_->setEnabled(false);
    if (fd_ < 0) return;
    reader_.reset();
    close(fd_);
    fd_ = -1;
    visible_ = 0;
    ready_ = waiting_ = false;
    if (waitpid(pid_, nullptr, WNOHANG) == 0) {
        kill(pid_, SIGKILL);
        while (waitpid(pid_, nullptr, 0) < 0 && errno == EINTR) {}
    }
    pid_ = -1;
}

void PanelClient::failed(const char *reason) {
    auto serial = visible_;
    if (ready_ || retryDelay_ == firstRetryUsec) {
        FCITX_INFO() << "Suzu panel unavailable: " << reason;
    }
    // Retry a lost connection promptly. A missing or incompatible desktop
    // must not start a new process on every key.
    if (!ready_ && !waiting_) retryDelay_ = std::max<uint64_t>(retryDelay_, 2000000);
    disconnect();
    retry_->setNextInterval(retryDelay_);
    retry_->setOneShot();
    retryDelay_ = std::min<uint64_t>(retryDelay_ * 2, 30000000);
    if (serial) callback_(serial, Fallback);
}

bool PanelClient::readEvent() {
    char bytes[80];
    auto size = recv(fd_, bytes, sizeof bytes, MSG_DONTWAIT | MSG_TRUNC);
    if (size < 0 && (errno == EAGAIN || errno == EINTR)) return true;
    if (size > 0 && size <= static_cast<ssize_t>(sizeof bytes)) {
        if (!ready_ && size == 1 && bytes[0] == 'W') {
            // The helper is waiting for the extension on D-Bus. Keep using
            // Fcitx until it closes the bus and enters its sandbox ('R').
            if (!waiting_) FCITX_INFO() << "Suzu panel waiting for GNOME extension";
            waiting_ = true;
            deadline_->setNextInterval(30000000);
            deadline_->setOneShot();
            return true;
        }
        if (!ready_ && size == 1 && bytes[0] == 'R') {
            ready_ = true;
            waiting_ = false;
            deadline_->setEnabled(false);
            if (desired_) callback_(desired_, Resume);
            return true;
        }
        std::istringstream data(std::string(bytes, size));
        char kind;
        uint64_t serial;
        int action;
        if (ready_ && data >> kind >> serial) {
            if (serial != visible_ || !visible_) return true;
            if (kind == 'A') {
                retryDelay_ = firstRetryUsec;
                deadline_->setEnabled(false);
                return true;
            }
            if (kind == 'C' && data >> action && action >= -2 && action < 16) {
                callback_(serial, action);
                return true;
            }
        }
    }
    failed(ready_ ? "connection closed" : "could not attach");
    return true;
}

bool PanelClient::sendMessage(const std::string &data) {
    return send(fd_, data.data(), data.size(), MSG_NOSIGNAL | MSG_DONTWAIT) ==
           static_cast<ssize_t>(data.size());
}

std::string PanelClient::cursor(InputContext &ic) {
    const auto &rect = ic.cursorRect();
    const auto scale = ic.scaleFactor();
    if ((!rect.left() && !rect.top() && !rect.height() && !rect.width()) ||
        rect.height() < 0 || rect.width() < 0 || !std::isfinite(scale)) return {};
    return to_string(rect.left()) + " " + to_string(rect.top()) + " " + to_string(rect.width()) +
           " " + to_string(rect.height()) + " " +
           to_string(ic.capabilityFlags().test(CapabilityFlag::RelativeRect)) + " " +
           to_string(std::lround((scale > 0 && scale <= 8 ? scale : 1) * 1000));
}

bool PanelClient::present(InputContext &ic, uint64_t serial, const std::string &state) {
    desired_ = serial;
    start();
    if (!ready_) return false;
    position_ = cursor(ic);
    if (position_.empty()) {
        conceal();
        return false;
    }
    if (!sendMessage("S " + to_string(serial) + " " + position_ + " " + state)) {
        failed("frame send failed");
        return false;
    }
    visible_ = serial;
    // A stuck renderer must not keep extending the deadline as keys arrive.
    if (!deadline_->isEnabled()) {
        deadline_->setNextInterval(800000);
        deadline_->setOneShot();
    }
    return true;
}

void PanelClient::move(InputContext &ic) {
    if (!desired_ || !ready_) return;
    auto position = cursor(ic);
    if (!visible_) {
        if (!position.empty()) callback_(desired_, Resume);
        return;
    }
    if (position == position_) return;
    if (position.empty()) {
        FCITX_DEBUG() << "Suzu panel hidden: cursor unavailable";
        conceal();
        callback_(desired_, Fallback);
    } else if (!sendMessage("M " + to_string(visible_) + " " + position)) failed("move failed");
    else position_ = std::move(position);
}

void PanelClient::hide() {
    desired_ = 0;
    conceal();
}

void PanelClient::conceal() {
    if (!visible_) return;
    deadline_->setEnabled(false);
    visible_ = 0;
    if (!sendMessage("H")) failed("hide failed");
}
} // namespace suzu::fcitx5
