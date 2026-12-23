#include "panel_client.h"

#include <cmath>
#include <cstring>
#include <fcntl.h>
#include <spawn.h>
#include <sstream>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

namespace suzu::fcitx5 {
using namespace fcitx;
using namespace std::chrono;
using std::to_string;

PanelClient::PanelClient(EventLoop &loop, std::string path, Callback callback)
    : loop_(loop), path_(std::move(path)), callback_(std::move(callback)) {
    deadline_ = loop_.addTimeEvent(CLOCK_MONOTONIC, 0, 5000, [this](EventSourceTime *, uint64_t) {
        failed();
        return true;
    });
    deadline_->setEnabled(false);
}
PanelClient::~PanelClient() { stop(); }

void PanelClient::configure(bool enabled) {
    if (!enabled) stop();
    retry_ = {};
}

void PanelClient::start() {
    if (fd_ >= 0 || path_.empty() || path_[0] != '/' || steady_clock::now() < retry_) return;
    retry_ = steady_clock::now() + 5s;
    const char *address = std::getenv("DBUS_SESSION_BUS_ADDRESS");
    if (!address || !std::string_view(address).starts_with("unix:") || strchr(address, ';')) return;
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair)) return;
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
        return;
    }
    fd_ = pair[0];
    reader_ = loop_.addIOEvent(fd_, IOEventFlags{IOEventFlag::In, IOEventFlag::Hup, IOEventFlag::Err},
        [this](EventSourceIO *, int, IOEventFlags) { return readEvent(); });
    deadline_->setNextInterval(3000000);
    deadline_->setOneShot();
}

void PanelClient::stop() {
    deadline_->setEnabled(false);
    if (fd_ < 0) return;
    reader_.reset();
    close(fd_);
    fd_ = -1;
    visible_ = 0;
    ready_ = false;
    if (waitpid(pid_, nullptr, WNOHANG) == 0) {
        kill(pid_, SIGKILL);
        while (waitpid(pid_, nullptr, 0) < 0 && errno == EINTR) {}
    }
    pid_ = -1;
}

void PanelClient::failed() {
    auto serial = visible_;
    // Do not keep starting Python on desktops without the extension. Changes
    // made via Settings explicitly clear this cooldown.
    auto backoff = ready_ ? 2s : 60s;
    stop();
    retry_ = steady_clock::now() + backoff;
    if (serial) callback_(serial, Fallback);
}

bool PanelClient::readEvent() {
    char bytes[80];
    auto size = recv(fd_, bytes, sizeof bytes, MSG_DONTWAIT | MSG_TRUNC);
    if (size < 0 && (errno == EAGAIN || errno == EINTR)) return true;
    if (size > 0 && size <= static_cast<ssize_t>(sizeof bytes)) {
        std::istringstream data(std::string(bytes, size));
        char kind;
        uint64_t serial;
        int action;
        if (!ready_ && data >> kind && kind == 'R') {
            ready_ = true;
            deadline_->setEnabled(false);
            return true;
        }
        if (ready_ && data >> kind >> serial) {
            if (serial != visible_ || !visible_) return true;
            if (kind == 'A') {
                deadline_->setEnabled(false);
                return true;
            }
            if (kind == 'C' && data >> action && action >= -2 && action < 16) {
                callback_(serial, action);
                return true;
            }
        }
    }
    failed();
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
    start();
    if (!ready_) return false;
    position_ = cursor(ic);
    if (position_.empty()) {
        hide();
        return false;
    }
    if (!sendMessage("S " + to_string(serial) + " " + position_ + " " + state)) {
        failed();
        return false;
    }
    visible_ = serial;
    // A stuck renderer must not keep extending the deadline as keys arrive.
    if (!deadline_->isEnabled()) {
        deadline_->setNextInterval(250000);
        deadline_->setOneShot();
    }
    return true;
}

void PanelClient::move(InputContext &ic) {
    if (!visible_) return;
    auto position = cursor(ic);
    if (position == position_) return;
    if (position.empty() || !sendMessage("M " + to_string(visible_) + " " + position)) failed();
    else position_ = std::move(position);
}

void PanelClient::hide() {
    if (!visible_) return;
    deadline_->setEnabled(false);
    visible_ = 0;
    if (!sendMessage("H")) failed();
}
} // namespace suzu::fcitx5
