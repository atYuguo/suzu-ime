#pragma once

#include "cursor_swap_ipc.h"
#include <cstdint>
#include <cstring>
#include <sys/socket.h>

namespace suzu::fcitx5 {

// One private SOCK_SEQPACKET pair per worker. Both ends ship in the same package.
// No path, listening socket, process-wide environment values or app identifiers.
enum class Op : int32_t { Activate, Clear, Key, Select, Previous, Next, Refresh };
// Separate SOCK_SEQPACKET record, never a key response. Only the core's opaque
// token crosses the socket until Fcitx asks for the updated page.
struct RefreshNotice { int32_t token; };
// Activate.value is a bit mask. Existing 0/1 clients only enable local AI.
inline constexpr int32_t localAI = 1, readContext = 2, cursorSwap = 4;
// One-shot Activate hint for the first key after an unexpected worker exit.
inline constexpr int32_t waitForStartup = 8;
struct Request {
    Op op;
    int32_t value = 0;
    int32_t modifiers = 0;
    int32_t emoji = 1;
    int32_t asciiPunct = 0;
};

// One-way, ordered on the same socket as edits. No selection or suffix.
// Match the desktop limit in UTF-16 units, including surrogate pairs.
inline constexpr int contextLimit = 160;
struct ContextUpdate {
    uint64_t generation;
    uint32_t resetHistory;
    char before[contextLimit * 3 + 4];
};

enum class Status : int32_t { Failed, Deploying, Ready };
struct Candidate {
    char label[32];
    char text[1024];
    char comment[256];
};
struct Response {
    Status status;
    int32_t handled, caret, highlighted, previous, next, count, ai;
    char commit[8192], preedit[4096];
    Candidate candidates[16];

    bool valid() const {
        if (count < 0 || count > 16 || commit[sizeof commit - 1] || preedit[sizeof preedit - 1])
            return false;
        for (int i = 0; i < count; ++i) {
            const auto &c = candidates[i];
            if (c.label[sizeof c.label - 1] || c.text[sizeof c.text - 1] ||
                c.comment[sizeof c.comment - 1]) return false;
        }
        return true;
    }
};

static_assert(sizeof(RefreshNotice) < sizeof(SwapReply) && sizeof(SwapReply) < sizeof(Response));
static_assert(sizeof(Request) < sizeof(SwapRequest) && sizeof(SwapRequest) < sizeof(ContextUpdate));

template<class T>
bool receive(int fd, T &message) {
    return recv(fd, &message, sizeof message, MSG_TRUNC) == sizeof message;
}
template<class T>
bool sendPacket(int fd, const T &message) {
    return send(fd, &message, sizeof message, MSG_NOSIGNAL) == sizeof message;
}
} // namespace suzu::fcitx5
