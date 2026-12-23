#pragma once

#include "cursor_swap_ipc.h"
#include <condition_variable>
#include <mutex>
#include <thread>

struct SuzuCore;

namespace suzu::fcitx5 {

// Must be destroyed before the core. Only the request loop calls submit/cancel.
class SwapWorker {
public:
    SwapWorker(SuzuCore *core, int fd);
    ~SwapWorker();
    void submit(const SwapRequest &request);
    void cancel();

private:
    void run();

    SuzuCore *core_;
    int fd_;
    std::mutex mutex_;
    std::condition_variable wake_;
    SwapRequest next_{};
    uint64_t active_ = 0;
    bool stopping_ = false;
    std::thread thread_;
};

} // namespace suzu::fcitx5
