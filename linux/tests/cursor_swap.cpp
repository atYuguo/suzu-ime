#include "../cursor_swap.h"
#include <fcitx/addonmanager.h>
#include <fcitx/inputpanel.h>
#include <fcitx/instance.h>
#include <cstdlib>
#include <cstring>
#include <iostream>

using namespace fcitx;
using namespace suzu::fcitx5;

#define CHECK(expr) do { if (!(expr)) { std::cerr << "Failed at " << __LINE__ << ": " #expr "\n"; std::exit(1); } } while (0)

class Context final : public InputContext {
public:
    explicit Context(Instance &instance) : InputContext(instance.inputContextManager()) { created(); }
    ~Context() override { destroy(); }
    const char *frontend() const override { return "suzu-test"; }
    void commitStringImpl(const std::string &s) override { committed += s; }
    void forwardKeyImpl(const ForwardKeyEvent &) override { std::abort(); }
    void deleteSurroundingTextImpl(int offset, unsigned int count) override {
        ++deletes;
        lastOffset = offset;
        lastCount = count;
        if (deleting) deleting();
    }
    void updatePreeditImpl() override {}
    int deletes = 0, lastOffset = 0;
    unsigned int lastCount = 0;
    std::string committed;
    std::function<void()> deleting;
};

int main(int argc, char **argv) {
    Instance instance(argc, argv);
    instance.addonManager().registerDefaultLoader(nullptr);
    instance.initialize();
    Context ic(instance), other(instance);
    ic.focusIn();
    ic.setCapabilityFlags(CapabilityFlag::SurroundingText);
    auto &text = ic.surroundingText();
    auto &panel = ic.inputPanel();
    auto &loop = instance.eventLoop();
    int sent = 0, cancelled = 0, changed = 0;
    uint64_t version = 1;
    bool allowed = true, replacing = false;
    SwapRequest last{};
    CursorSwap swap(loop, [&](const SwapRequest &request) {
        if (request.cursor < 0) {
            CHECK(!*request.text && request.token == last.token);
            ++cancelled;
        } else {
            last = request;
            ++sent;
        }
        return true;
    }, [&]() -> std::optional<SwapContext> {
        if (!allowed) return {};
        return SwapContext{&ic, version, false};
    }, [&](bool active) {
        CHECK(active != replacing);
        replacing = active;
        if (!active) ++changed;
    });

    auto key = [&](KeySym sym, KeyStates states = KeyStates{}, bool release = false) {
        KeyEvent event(&ic, Key(sym, states), release);
        const bool handled = swap.key(event);
        CHECK(!event.accepted() || handled);
        return event.accepted();
    };
    auto trigger = [&] { return key(FcitxKey_period, KeyState::Ctrl_Alt); };
    auto reply = [&](const char *lines = "2\t3\t-\t泥\n1\t3\t-0.5\t好尼\n") {
        SwapReply packet{last.token, {}};
        std::strcpy(packet.lines, lines);
        swap.receive(packet);
    };
    auto prepare = [&] { text.setText("🍀好你", 2, 2); };
    prepare();
    allowed = false;
    CHECK(!trigger());
    allowed = true;
    panel.setPreedit(Text("ni"));
    CHECK(!trigger());
    panel.reset();
    panel.setClientPreedit(Text("ni"));
    CHECK(!trigger());
    panel.reset();
    ic.setCapabilityFlags(CapabilityFlag::NoFlag);
    CHECK(!trigger());
    ic.setCapabilityFlags(CapabilityFlag::SurroundingText);
    prepare();
    text.setCursor(1, 2);
    CHECK(!trigger());
    text.setCursor(3, 3);
    CHECK(!trigger());
    text.setText("你，", 1, 1);
    CHECK(!trigger());
    text.invalidate();
    CHECK(!trigger() && !sent);
    prepare();
    CHECK(!key(FcitxKey_Control_L) && !key(FcitxKey_Alt_L, KeyState::Ctrl));
    CHECK(trigger() && last.cursor == 2 && std::string(last.text) == "🍀好你");
    const auto stale = last.token;
    CHECK(!key(FcitxKey_Left) && cancelled == 1);
    CHECK(trigger() && last.token != stale);
    swap.receive({stale, "2\t3\t-\t尼\n"});
    CHECK(!panel.candidateList());
    CHECK(!key(FcitxKey_period, KeyState::Ctrl_Alt, true));
    CHECK(!key(FcitxKey_Alt_L, KeyState::Ctrl_Alt, true) && !key(FcitxKey_Control_L, KeyState::Ctrl, true));
    reply();
    auto old = panel.candidateList();
    CHECK(old && old->size() == 2 && old->layoutHint() == CandidateLayoutHint::Vertical);
    CHECK(old->candidate(1).text().toString() == "好尼" && old->candidate(1).comment().toString() == "前1 后1");
    old->candidate(0).select(&other);
    CHECK(!ic.deletes && key(FcitxKey_2));
    CHECK(ic.deletes == 1 && ic.lastOffset == -1 && ic.lastCount == 2);
    CHECK(ic.committed == "好尼" && changed == 1 && panel.empty());

    prepare();
    CHECK(trigger());
    reply();
    swap.revalidate();
    old->candidate(0).select(&ic);
    CHECK(panel.candidateList() && ic.deletes == 1);
    ic.deleting = [&] {
        CHECK(replacing);
        text.setText("🍀好", 2, 2);
        swap.revalidate();
    };
    panel.candidateList()->candidate(0).select(&ic);
    ic.deleting = {};
    CHECK(ic.deletes == 2 && ic.lastOffset == 0 && ic.lastCount == 1);
    CHECK(ic.committed == "好尼泥" && changed == 2 && panel.empty());

    // Never expose or choose a late offer after a document change, a new
    // focus epoch with identical content, or a change to the selection.
    prepare();
    CHECK(trigger());
    text.setText("🍀好泥", 2, 2);
    reply();
    CHECK(panel.empty());
    prepare();
    CHECK(trigger());
    reply();
    text.setText("🍀好泥", 2, 2);
    swap.revalidate();
    CHECK(panel.empty());
    for (int i = 0; i < 6; ++i) {
        prepare();
        CHECK(trigger());
        reply();
        auto shown = panel.candidateList();
        CHECK(shown);
        if (i == 0) text.setText("🍀好泥", 2, 2);
        if (i == 1) ++version;
        if (i == 2) text.setCursor(1, 1);
        if (i == 3) text.setCursor(2, 1);
        if (i == 4) allowed = false;
        if (i == 5) ic.focusOut();
        shown->candidate(0).select(&ic);
        CHECK(ic.deletes == 2 && changed == 2 && panel.empty());
        allowed = true;
        if (!ic.hasFocus()) ic.focusIn();
    }
    prepare();
    for (const auto *bad : {"", "2\t4\t-\t错误\n", "1\t2\t-\t号\n", "2\t3\t-\t泥泥\n",
                            "2\t3\t-\tA\n", "2\t3\t-\t你\n", "2\t3\t-\t\xff\n",
                            "0\t3\t-\t好好好\n", "2\t3\tnan\t泥\n", "2\t3\t-\t泥\nbroken"}) {
        CHECK(trigger());
        reply(bad);
        CHECK(panel.empty());
    }
    CHECK(trigger());
    reply();
    CHECK(key(FcitxKey_Escape) && panel.empty() && ic.deletes == 2);
    CHECK(trigger());
    reply();
    CHECK(!key(FcitxKey_1, KeyState::Ctrl) && panel.empty() && ic.deletes == 2);

    // Do not commit into a different editor or text after re-entrant deletion.
    CHECK(trigger());
    reply();
    ic.deleting = [&] { text.setText("🍀呢", 2, 2); };
    CHECK(key(FcitxKey_1));
    CHECK(ic.deletes == 3 && changed == 3 && !replacing && ic.committed == "好尼泥");

    text.setText("你", 0, 0);
    CHECK(trigger());
    reply("0\t1\t-\t泥\n0\t1\t-\t尼\n0\t1\t-\t拟\n0\t1\t-\t妮\n"
          "0\t1\t-\t倪\n0\t1\t-\t腻\n0\t1\t-\t匿\n0\t1\t-\t逆\n");
    ic.deleting = [&] { text.setText("", 0, 0); };
    CHECK(key(FcitxKey_8));
    CHECK(ic.deletes == 4 && changed == 4 && ic.committed == "好尼泥逆");

    // No debounce backlog. The only packet contains a bounded scalar window.
    const int before = sent;
    text.setText(std::string(70, 'x') + "🍀你" + std::string(70, 'y'), 71, 71);
    swap.onMove();
    swap.onMove();
    CHECK(sent == before);
    auto timer = loop.addTimeEvent(CLOCK_MONOTONIC, 0, 1000, [&](EventSourceTime *, uint64_t) {
        CHECK(sent == before + 1 && last.cursor == swapBefore);
        CHECK(std::string(last.text) == std::string(39, 'x') + "🍀你" + std::string(23, 'y'));
        reply("40\t41\t0\t泥\n");
        CHECK(panel.candidateList());
        ic.deleting = [&] { ic.focusOut(); };
        CHECK(key(FcitxKey_KP_1, KeyState::NumLock));
        CHECK(ic.deletes == 5 && changed == 5 && !replacing && ic.committed == "好尼泥逆");
        loop.exit();
        return true;
    });
    timer->setNextInterval(160000);
    timer->setOneShot();
    loop.exec();
    CHECK(ic.deletes == 5);
}
