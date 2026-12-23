#include "suzu_core.h"
#include "model/decode_threads.h"
#include "runtime/engine.h"

#include <atomic>
#include <chrono>
#include <cstdlib>
#include <iostream>
#include <string>
#include <thread>

using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;

#define CHECK(expr) do { if (!(expr)) { std::cerr << "Failed at " << __LINE__ << ": " #expr "\n"; std::exit(1); } } while (0)

int main(int argc, char **argv) {
    CHECK(argc == 3);
    // CPU-bound work keeps its thread budget. Preemption temporarily
    // reduces it, for this model only, then the original cap is restored.
    suzu::DecodeThreads threads, other;
    const auto now = Clock::now();
    threads.observe(now, 100ms, 90ms);
    threads.observe(now, 30ms, 2ms);
    CHECK(threads.select(3, now) == 3);
    threads.observe(now, 80ms, 25ms);
    CHECK(threads.select(3, now + 1s) == 1 && other.select(3, now) == 3);
    threads.observe(now + 1s, 50ms, 10ms);
    CHECK(threads.select(3, now + 2s) == 1 && threads.select(3, now + 3s) == 3);
    CHECK(threads.select(1, now + 3s) == 1);
    std::atomic<int> notice{0};
    SuzuCoreConfig config;
    SUZU_STRUCT_INIT(SuzuCoreConfig, config);
    config.shared_data_dir = argv[1];
    config.user_data_dir = argv[2];
    config.event_user_data = &notice;
    config.event_callback = [](void *p, SuzuEventType type, SuzuSession *, const char *detail) {
        if (type == SUZU_EVENT_CANDIDATES_STALE) *static_cast<std::atomic<int> *>(p) = std::atoi(detail);
    };
    SuzuCore *core = nullptr;
    CHECK(suzu_core_create(&config, &core) == SUZU_OK);
    while (suzu_core_is_maintaining(core) || suzu_core_deploy_state(core) == SUZU_DEPLOY_RUNNING)
        std::this_thread::sleep_for(20ms);
    CHECK(suzu_core_deploy_state(core) == SUZU_DEPLOY_IDLE);
    CHECK(suzu_core_reload_settings(core) == SUZU_OK);
    CHECK(suzu_core_ai_set_enabled(core, true) == SUZU_OK);

    SuzuSession *s = nullptr;
    CHECK(suzu_session_create(core, &s) == SUZU_OK);
    SuzuHostInfo host;
    SUZU_STRUCT_INIT(SuzuHostInfo, host);
    const SuzuSnapshot *snap = nullptr;
    CHECK(suzu_session_activate(s, &host, &snap) == SUZU_OK);
    suzu_snapshot_release(snap);
    CHECK(suzu_session_set_option(s, "ai_rerank", true, &snap) == SUZU_OK);
    auto &engine = suzu::shared_engine();
    auto cfg = engine.config();
    cfg.n_threads = 2; // One thread per synthetic model.
    engine.set_config(cfg);
    auto refreshed = [&] {
        bool b = false;
        CHECK(suzu_session_get_option(s, "_suzu_refresh", &b) == SUZU_OK);
        return b;
    };
    auto key = [&](int sym, int mods = 0) {
        suzu_snapshot_release(snap);
        auto t0 = Clock::now();
        CHECK(suzu_session_process_key(s, sym, mods, &snap) == SUZU_OK);
        return Clock::now() - t0;
    };
    key('n');
    CHECK(engine.config().refresh_fused());
    auto ready_by = Clock::now() + 5s;
    while (!engine.is_ready() && Clock::now() < ready_by) std::this_thread::sleep_for(10ms);
    CHECK(engine.is_ready());
    key(0xff1b);
    for (char c : std::string("nihao ")) key(c);
    CHECK(snap->commit_text && std::string(snap->commit_text) == "你好");

    auto command = [&](int cmd, int arg) {
        suzu_snapshot_release(snap);
        CHECK(suzu_session_command(s, cmd, arg, &snap) == SUZU_OK);
    };
    auto idle = [&] {
        engine.set_fault_injection({});
        while (engine.job_running() || engine.queue_length()) std::this_thread::sleep_for(2ms);
    };
    auto defer = [&](char prefix, char last, int delay) {
        key(prefix);
        idle();
        notice = 0;
        auto count = engine.stats().deferred;
        engine.set_fault_injection({double(delay), true, true});
        key(last);
        CHECK(engine.stats().deferred > count && snap->handled && snap->candidate_count >= 2);
        key(last, 1 << 30);
    };
    auto wait_notice = [&] {
        auto deadline = Clock::now() + 1s;
        while (!notice && Clock::now() < deadline) std::this_thread::sleep_for(1ms);
        CHECK(notice > 0);
        engine.set_fault_injection({});
        return notice.load();
    };
    // A result may already be ready while the frontend is still handling the key.
    // Space consumes that cache entry before selecting. Its release and a delayed
    // refresh command must not commit a second time.
    defer('n', 'i', 60);
    auto token = wait_notice();
    auto hits = engine.stats().cache_hits;
    key(' ');
    CHECK(snap->handled && snap->commit_text && !snap->composing);
    CHECK(refreshed() && engine.stats().cache_hits > hits);
    key(' ', 1 << 30);
    CHECK(!snap->commit_text);
    command(SUZU_CMD_REFRESH, token);
    CHECK(!snap->handled && !snap->commit_text);

    // No result in time. The 12 ms window must not become a full inference wait.
    defer('h', 'e', 200);
    std::string first = snap->candidates[0].text;
    auto elapsed = key(' ');
    CHECK(elapsed >= 9ms && elapsed < 150ms);
    CHECK(snap->handled && snap->commit_text && first == snap->commit_text && refreshed());
    idle();
    CHECK(!notice);

    // User navigation always wins, including when the notification was sent first.
    defer('n', 'i', 60);
    token = wait_notice();
    command(SUZU_CMD_HIGHLIGHT, 1);
    CHECK(snap->handled && snap->highlighted == 1);
    std::string selected = snap->candidates[1].text;
    key(' ');
    CHECK(snap->handled && snap->commit_text && snap->commit_text == selected && refreshed());
    command(SUZU_CMD_REFRESH, token);
    CHECK(!snap->handled && !snap->commit_text);

    // An older job finishing after BackSpace must not be retagged with the
    // remaining prefix, even when it is the only job on the worker.
    defer('h', 'e', 100);
    key(0xff08);
    CHECK(snap->raw_input && std::string(snap->raw_input) == "h");
    idle();
    key(' ');
    CHECK(!notice && refreshed() && snap->handled && snap->commit_text);

    // Cache misses while selecting must not start another decode. A fault
    // observer can query the worker just as the breaker does during recovery.
    idle();
    {
        suzu::RefreshScope cached(token, true);
        CHECK(engine.score("中国你好", {"拟", "你"}, 50).status == suzu::ScoreStatus::Busy);
        CHECK(engine.typo_decode("", "nihso", 2, 1, 7, 50, {}).status == suzu::ScoreStatus::Busy);
        CHECK(!cached.deferred());
    }
    bool checked = false;
    engine.set_wait_observer([&](suzu::WaitOutcome) {
        (void)engine.job_running();
        checked = true;
    });
    engine.set_fault(true);
    CHECK(engine.typo_decode("", "nihso", 2, 1, 7, 50, {}).status == suzu::ScoreStatus::Fault);
    CHECK(checked);
    engine.set_fault(false);
    engine.set_wait_observer(nullptr);
    suzu_snapshot_release(snap);
    suzu_session_destroy(s);
    suzu_core_destroy(core);
}
