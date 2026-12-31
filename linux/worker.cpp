#include "protocol.h"
#include "cursor_swap_worker.h"
#include "logic/utf8.h"
#include "suzu_core.h"

#include <algorithm>
#include <cerrno>
#include <charconv>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <string_view>
#include <seccomp.h>
#include <sys/file.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>

namespace {
using namespace suzu::fcitx5;
namespace fs = std::filesystem;

bool isolate() {
    umask(0077);
    const rlimit limit{0, 0};
    if (setrlimit(RLIMIT_CORE, &limit) || prctl(PR_SET_DUMPABLE, 0) ||
        prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)) return false;

    // Install before Rime, the event thread and the inference pool start.
    // During input, stdin is the preconnected Unix socket. No discovery or sync endpoints.
    auto filter = seccomp_init(SCMP_ACT_ALLOW);
    if (!filter) return false;
    bool ok = true;
    for (int syscall : {SCMP_SYS(socket), SCMP_SYS(socketpair), SCMP_SYS(connect),
                        SCMP_SYS(bind), SCMP_SYS(listen), SCMP_SYS(accept), SCMP_SYS(accept4),
                        SCMP_SYS(io_uring_setup), SCMP_SYS(execve), SCMP_SYS(execveat)}) {
        if (seccomp_rule_add(filter, SCMP_ACT_ERRNO(EPERM), syscall, 0)) ok = false;
    }
    ok = ok && seccomp_load(filter) == 0;
    seccomp_release(filter);
    return ok;
}

fs::path privateDirectory(bool importing) {
    const char *base = std::getenv("XDG_DATA_HOME");
    fs::path root;
    if (base && *base == '/') root = base;
    else {
        const char *home = std::getenv("HOME");
        if (!home || *home != '/') return {};
        root = fs::path(home) / ".local/share";
    }
    const auto dir = root / "suzu-fcitx5";
    fs::create_directories(dir);
    // The worker and model importer use separate locks. Model publication is atomic.
    int fd = open(dir.c_str(), O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC | O_RDONLY);
    struct stat st{};
    if (fd < 0 || fstat(fd, &st) || st.st_uid != geteuid() || (st.st_mode & 0077)) return {};
    if (importing) {
        int lock = openat(fd, ".model.lock", O_NOFOLLOW | O_CREAT | O_CLOEXEC | O_RDWR, 0600);
        if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB)) return {};
        return dir;
    }
    if (flock(fd, LOCK_EX | LOCK_NB) || fchdir(fd)) return {};

    const auto resources = fs::read_symlink("/proc/self/exe").parent_path();
    // Let settings distinguish a first-ever deployment from an upgrade. Theme
    // installation and archive decoding never run inside the input worker.
    if (!fs::exists(dir / "installation.yaml") && !fs::exists(dir / "appearance.json")) {
        int marker = openat(fd, ".default-theme-pending", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (marker >= 0) close(marker);
    }
    // local1/2 shipped a user patch that forces Luna. Only retire the exact
    // stock patch. Never overwrite a user's edits or move their dictionaries.
    const auto legacy = dir / "default.custom.yaml";
    if (fs::is_regular_file(legacy) && !fs::is_symlink(legacy) &&
        fs::file_size(legacy) == fs::file_size(resources / legacy.filename())) {
        std::ifstream in(legacy), original(resources / legacy.filename());
        using It = std::istreambuf_iterator<char>;
        if (in && original && std::equal(It(in), It(), It(original), It()) &&
            !fs::exists(dir / "default.custom.yaml.local2")) {
            fs::rename(legacy, dir / "default.custom.yaml.local2");
            std::ofstream(dir / ".deploy");
        }
    }
    return dir;
}

template<size_t N>
bool put(char (&dest)[N], const char *src) {
    if (!src) return true;
    auto size = std::strlen(src);
    if (size >= N) return false;
    std::memcpy(dest, src, size + 1);
    return true;
}

bool fill(Response &r, const SuzuSnapshot &s) {
    if (s.candidate_count > std::size(r.candidates) ||
        !put(r.commit, s.commit_text) || !put(r.preedit, s.preedit)) return false;
    r.handled = s.handled;
    r.caret = s.preedit_caret;
    r.highlighted = s.highlighted;
    r.previous = s.page_no > 0;
    r.next = !s.is_last_page;
    r.count = s.candidate_count;
    r.ai = s.ai_state;
    for (int i = 0; i < r.count; ++i) {
        const auto &c = s.candidates[i];
        auto &out = r.candidates[i];
        if (!put(out.text, c.text) || !put(out.label, c.label)) return false;
        if (!put(out.comment, c.comment)) out.comment[0] = 0;
    }
    return true;
}

int importModel(const char *id, const char *weights, const char *vocab) {
    const auto data = privateDirectory(true);
    if (data.empty() || !fs::is_regular_file(weights) || !fs::is_regular_file(vocab)) {
        std::cerr << "请检查模型、词表和用户目录的路径与权限。\n";
        return 1;
    }
    if (suzu_pleroma_accuracy_active(data.c_str())) {
        std::cerr << "请先在 Suzu 设置的「模型」页关闭中文优先，再切换模型。\n";
        return 1;
    }
    const auto models = data / "models";
    fs::create_directories(models);
    const auto catalog = fs::read_symlink("/proc/self/exe").parent_path() / "models.json";
    char *error = nullptr;
    auto result = suzu_models_install_staged(catalog.c_str(), id, weights, vocab,
                                             models.c_str(), nullptr, &error);
    if (result == SUZU_OK)
        result = suzu_models_activate(catalog.c_str(), id, models.c_str(), data.c_str(), &error);
    if (error) std::cerr << error << '\n';
    suzu_string_free(error);
    if (result != SUZU_OK) return 1;
    std::cout << "模型与词表已校验并导入。在 Fcitx 5 的 Suzu 设置中开启本地模型，重新切换输入法后生效。\n";
    return 0;
}

struct Worker {
    SuzuCore *core = nullptr;
    SuzuSession *session = nullptr;
    int permissions = 0;
    uint64_t lastContext = 0;
    bool composing = false;

    ~Worker() {
        suzu_session_destroy(session);
        suzu_core_destroy(core);
    }

    bool start(const fs::path &data, bool refresh = false) {
        if (data.empty() || suzu_core_handshake(SUZU_CORE_ABI_VERSION, nullptr) != SUZU_OK)
            return false;
        SuzuCoreConfig config;
        SUZU_STRUCT_INIT(SuzuCoreConfig, config);
        const auto shared = fs::read_symlink("/proc/self/exe").parent_path() / "rime";
        config.shared_data_dir = shared.c_str();
        config.user_data_dir = data.c_str();
        config.app_name = "rime.suzu.fcitx5";
        if (refresh) {
            config.event_callback = [](void *, SuzuEventType type, SuzuSession *, const char *detail) {
                if (type != SUZU_EVENT_CANDIDATES_STALE || !detail) return;
                RefreshNotice notice{};
                const char *end = detail + std::strlen(detail);
                auto result = std::from_chars(detail, end, notice.token);
                if (result.ec == std::errc{} && result.ptr == end && notice.token > 0)
                    send(STDIN_FILENO, &notice, sizeof notice, MSG_DONTWAIT | MSG_NOSIGNAL);
            };
        }
        if (!fs::exists(shared / "rime_ice.schema.yaml")) return false;
        return suzu_core_create(&config, &core) == SUZU_OK;
    }

    bool activate(const Request &q) {
        // QA5 temporarily enables ranking only. Keep the original permission
        // mask for reading surrounding text and replacing words.
        const bool ai = (q.value & localAI) || suzu_pleroma_accuracy_active(".");
        if (suzu_core_reload_settings(core) != SUZU_OK ||
            suzu_core_ai_set_enabled(core, ai) != SUZU_OK ||
            suzu_session_create(core, &session) != SUZU_OK) return false;
        SuzuHostInfo info;
        SUZU_STRUCT_INIT(SuzuHostInfo, info);
        const SuzuSnapshot *s = nullptr;
        auto status = suzu_session_activate(session, &info, &s);
        suzu_snapshot_release(s);
        if (status != SUZU_OK) return false;
        // The shared core remembers ASCII mode across sessions. Fcitx already
        // tracks the selected input method, so each Suzu session starts in Chinese.
        for (auto [name, enabled] : {std::pair{"ascii_mode", false}, {"ai_rerank", ai},
                                     {"traditionalization", !q.modifiers},
                                     {"emoji", !!q.emoji}, {"ascii_punct", !!q.asciiPunct}}) {
            s = nullptr;
            status = suzu_session_set_option(session, name, enabled, &s);
            suzu_snapshot_release(s);
            if (status != SUZU_OK) return false;
        }
        permissions = q.value & (localAI | readContext | cursorSwap);
        return true;
    }

    bool reading() const {
        bool on = false;
        return session && (permissions & localAI) && (permissions & readContext) &&
            suzu_session_get_option(session, "ai_rerank", &on) == SUZU_OK && on;
    }

    bool context(const ContextUpdate &msg) {
        if (!session || msg.generation <= lastContext) return true;
        if (!(permissions & readContext) || msg.before[sizeof msg.before - 1] || msg.resetHistory > 1) return false;
        const int length = suzu::logic::utf8_len(msg.before);
        const std::string_view before(msg.before);
        if (length < 0 || length + std::count_if(before.begin(), before.end(),
                [](unsigned char c) { return c >= 0xf0; }) > contextLimit) return false;
        if (msg.resetHistory) {
            // The core must also discard its fallback history on external edits.
            const SuzuSnapshot *s = nullptr;
            auto status = suzu_session_command(session, SUZU_CMD_HOST_EDIT, SUZU_HOST_EDIT_OTHER, &s);
            suzu_snapshot_release(s);
            if (status != SUZU_OK) return false;
        }
        SuzuHostContext host;
        SUZU_STRUCT_INIT(SuzuHostContext, host);
        if (length && reading() && !composing) {
            host.source = SUZU_CONTEXT_FCITX;
            host.text_before_cursor = msg.before;
        }
        lastContext = host.generation = msg.generation;
        return suzu_session_set_host_context(session, &host) == SUZU_OK;
    }

    Status handle(const Request &q, Response &r) {
        if (q.op == Op::Clear || q.op == Op::Activate) {
            // Destroy instead of deactivating: the latter commits pending text.
            suzu_session_destroy(session);
            session = nullptr;
            lastContext = permissions = 0;
            composing = false;
            if (q.op == Op::Clear) return Status::Ready;
        }
        auto deploying = [this] {
            return suzu_core_is_maintaining(core) || suzu_core_deploy_state(core) == SUZU_DEPLOY_RUNNING;
        };
        // A replacement worker checks the existing dictionaries in the
        // background. Give that check a short grace period only if a key
        // arrives during restart, within the client's activation deadline.
        if (q.op == Op::Activate && (q.value & waitForStartup)) {
            for (int i = 0; i < 70 && deploying(); ++i) usleep(5000);
        }
        if (deploying()) return Status::Deploying;
        if (q.op == Op::Activate && fs::remove(".deploy")) {
            if (suzu_core_deploy(core, true) != SUZU_OK) return Status::Failed;
            return Status::Deploying;
        }
        if (suzu_core_deploy_state(core) == SUZU_DEPLOY_FAILED) return Status::Failed;
        if (q.op == Op::Activate && fs::remove(".sync-local")) {
            if (suzu_core_sync_user_data(core) != SUZU_OK) return Status::Failed;
            return Status::Deploying;
        }
        if (q.op == Op::Activate)
            return activate(q) ? Status::Ready : Status::Failed;
        if (!session) return Status::Failed;

        const SuzuSnapshot *s = nullptr;
        SuzuStatus status;
        if (q.op == Op::Key) {
            status = suzu_session_process_key(session, q.value, q.modifiers, &s);
        } else {
            int cmd;
            switch (q.op) {
            case Op::Select: cmd = SUZU_CMD_SELECT; break;
            case Op::Previous: cmd = SUZU_CMD_PAGE_UP; break;
            case Op::Next: cmd = SUZU_CMD_PAGE_DOWN; break;
            case Op::Refresh: cmd = SUZU_CMD_REFRESH; break;
            default: return Status::Failed;
            }
            status = suzu_session_command(session, cmd, q.value, &s);
        }
        const bool ok = status == SUZU_OK && s && fill(r, *s);
        if (ok) {
            composing = s->composing;
            if ((permissions & readContext) && !reading()) r.ai = SUZU_AI_DISABLED;
        }
        suzu_snapshot_release(s);
        return ok ? Status::Ready : Status::Failed;
    }
};
} // namespace

int main(int argc, char **argv) try {
    if (!isolate()) return 1;
    if (argc == 5 && std::string_view(argv[1]) == "--import-model")
        return importModel(argv[2], argv[3], argv[4]);
    int type = 0;
    socklen_t length = sizeof(type);
    const bool refresh = argc == 2 && std::string_view(argv[1]) == "--refresh";
    if ((!refresh && argc != 1) || getsockopt(STDIN_FILENO, SOL_SOCKET, SO_TYPE, &type, &length) ||
        type != SOCK_SEQPACKET) {
        std::cerr << "用法：suzu-worker --import-model PG200|PG100 模型.gguf 词表.txt\n";
        return 2;
    }
    Worker worker;
    if (!worker.start(privateDirectory(false), refresh)) return 1;
    SwapWorker swaps(worker.core, STDIN_FILENO);
    while (true) {
        unsigned char packet[sizeof(ContextUpdate)]{};
        const auto size = recv(STDIN_FILENO, packet, sizeof packet, MSG_TRUNC);
        if (size < 0 && errno == EINTR) continue;
        if (size == sizeof(ContextUpdate)) {
            ContextUpdate update{};
            std::memcpy(&update, packet, sizeof update);
            swaps.cancel();
            if (!worker.context(update)) break;
            continue;
        }
        if (size == sizeof(SwapRequest)) {
            SwapRequest swap{};
            std::memcpy(&swap, packet, sizeof swap);
            if ((worker.permissions & cursorSwap) && worker.reading() && !worker.composing)
                swaps.submit(swap);
            else swaps.cancel();
            continue;
        }
        if (size != sizeof(Request)) break;
        Request request{};
        std::memcpy(&request, packet, sizeof request);
        if (request.op != Op::Refresh && (request.op != Op::Key || !(request.modifiers & (1 << 30))))
            swaps.cancel();
        Response response{};
        response.status = worker.handle(request, response);
        if (!sendPacket(STDIN_FILENO, response)) break;
    }
    return 0;
} catch (...) {
    return 1;
}
