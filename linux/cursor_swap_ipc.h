#pragma once

#include <cstdint>

namespace suzu::fcitx5 {

// Separate SOCK_SEQPACKET records. The token identifies a single offer, never
// a session or application. Positions in both directions count Unicode scalars.
inline constexpr int swapBefore = 40;
inline constexpr int swapAfter = 24;

struct SwapRequest {
    uint64_t token;
    int32_t cursor; // -1 cancels a pending lookup
    char text[(swapBefore + swapAfter) * 4 + 4];
};

struct SwapReply {
    uint64_t token;
    char lines[1024]; // Core format: start, end, score or "-", replacement.
};

} // namespace suzu::fcitx5
