#include "../client.h"

#include <cstdlib>
#include <iostream>
#include <thread>
#include <unistd.h>

using namespace suzu::fcitx5;
using namespace std::chrono_literals;

#define CHECK(expr) do { if (!(expr)) { std::cerr << "Failed at " << __LINE__ << ": " #expr "\n"; std::exit(1); } } while (0)

// Run the same executable as the worker so the test exercises the real
// private socket, child lifetime, event loop and request deadlines.
int worker() {
    Request request{};
    int clears = 0;
    while (receive(STDIN_FILENO, request)) {
        Response reply{};
        reply.status = Status::Ready;
        if (request.op == Op::Key) {
            if (request.value == 850) {
                CHECK(sendPacket(STDIN_FILENO, RefreshNotice{1}));
                CHECK(sendPacket(STDIN_FILENO, SwapReply{1, {}}));
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(request.value));
            if (request.value == 850) {
                CHECK(sendPacket(STDIN_FILENO, SwapReply{2, {}}));
                CHECK(sendPacket(STDIN_FILENO, RefreshNotice{2}));
            }
            std::strcpy(reply.commit, "test");
            reply.handled = 1;
        } else if (request.op == Op::Clear) {
            ++clears;
            std::this_thread::sleep_for(80ms);
        } else if (request.op != Op::Activate && request.op != Op::Previous) return 1;
        reply.caret = getpid();
        reply.previous = clears;
        if (!sendPacket(STDIN_FILENO, reply)) break;
        if (request.op == Op::Previous) return 42; // exit between requests
    }
    return 0;
}

void exercise(bool stuck) {
    fcitx::EventLoop loop;
    Response reply{};
    bool resumed = false;
    int exiting = 0;
    Client client(loop, "/proc/self/exe", [](int32_t) { CHECK(false); },
                  [](const SwapReply &) { CHECK(false); }, [&] {
        CHECK(exiting > 0);
        CHECK(client.call({Op::Activate}, reply) == Status::Ready);
        CHECK(reply.caret != exiting && !reply.previous);
        CHECK(client.call({Op::Key}, reply) == Status::Ready && reply.handled);
        resumed = true;
        loop.exit();
    });
    CHECK(client.call({Op::Activate}, reply) == Status::Ready);
    const int pid = reply.caret;
    CHECK(pid > 0 && !reply.previous);
    if (!stuck) {
        CHECK(client.call({Op::Key, 550}, reply) == Status::Ready);
        CHECK(reply.caret == pid && reply.handled && !std::strcmp(reply.commit, "test"));
    }
    CHECK(client.call({Op::Key, stuck ? 5000 : 850}, reply) == Status::Failed);
    CHECK(client.recovering());
    CHECK(!client.sendSwap({}) && !client.update({}));
    CHECK(client.call({Op::Activate}, reply) == Status::Failed);
    CHECK(client.call({Op::Key}, reply) == Status::Failed);
    auto timer = loop.addTimeEvent(CLOCK_MONOTONIC, 0, 1000,
        [&](fcitx::EventSourceTime *source, uint64_t) {
            if (client.recovering()) {
                source->setNextInterval(10000);
                source->setOneShot();
                return true;
            }
            // Respawning registers a new reader and needs a running loop.
            CHECK(client.call({Op::Activate}, reply) == Status::Ready);
            CHECK(!*reply.commit && !reply.handled);
            if (stuck) CHECK(reply.caret != pid && !reply.previous);
            else CHECK(reply.caret == pid && reply.previous == 1);
            CHECK(client.call({Op::Key}, reply) == Status::Ready && reply.handled);
            CHECK(client.call({Op::Previous}, reply) == Status::Ready);
            exiting = reply.caret;
            return true;
        });
    timer->setNextInterval(10000);
    timer->setOneShot();
    loop.exec();
    CHECK(resumed);
}

int main(int argc, char **argv) {
    if (argc == 2 && !std::strcmp(argv[1], "--refresh")) return worker();
    exercise(false);
    exercise(true);
    return 0;
}
