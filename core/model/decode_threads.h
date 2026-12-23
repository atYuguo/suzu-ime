#pragma once

#include <chrono>

namespace suzu {

// Called only by the owner of a model context. Wall time alone cannot
// distinguish a compute-heavy batch from a thread that lost its CPU.
class DecodeThreads {
public:
    using Clock = std::chrono::steady_clock;
    int select(int requested, Clock::time_point now) const {
        return now < retry_ ? 1 : requested;
    }
    void observe(Clock::time_point end, Clock::duration elapsed, Clock::duration cpu) {
        using namespace std::chrono;
        if (cpu >= Clock::duration::zero() && elapsed >= milliseconds(40) &&
            elapsed - cpu >= milliseconds(20) && cpu < elapsed * 3 / 4)
            retry_ = end + seconds(2);
    }

private:
    Clock::time_point retry_{};
};

} // namespace suzu
