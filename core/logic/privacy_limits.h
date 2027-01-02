#pragma once
#include <chrono>
#include <cstdint>

namespace suzu::privacy {

// 输入框上下文只用于当前编辑。最近用词是另一个可关闭的本地学习功能。
inline constexpr auto kContextIdle = std::chrono::seconds(30);
inline constexpr int64_t kRecentSeconds = 72 * 3600;
inline bool recent(int64_t stamp, int64_t now) {
    return stamp > 0 && stamp >= now - kRecentSeconds && stamp <= now + 300;
}

}  // namespace suzu::privacy
