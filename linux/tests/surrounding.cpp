#include <fcitx-config/rawconfig.h>
#include <fcitx-utils/event.h>
#include <fcitx/addonmanager.h>
#include <fcitx/candidatelist.h>
#include <fcitx/inputcontext.h>
#include <fcitx/inputmethodengine.h>
#include <fcitx/inputmethodmanager.h>
#include <fcitx/inputpanel.h>
#include <fcitx/instance.h>

#include <chrono>
#include <cstdlib>
#include <iostream>
#include <thread>

using namespace fcitx;
using namespace std::chrono_literals;

#define CHECK(expr) do { if (!(expr)) { std::cerr << "Failed at " << __LINE__ << ": " #expr "\n"; return 1; } } while (0)

class Context final : public InputContext {
public:
    explicit Context(Instance &instance) : InputContext(instance.inputContextManager()) { created(); }
    ~Context() override { destroy(); }
    const char *frontend() const override { return "suzu-test"; }
    void commitStringImpl(const std::string &s) override { committed += s; }
    void forwardKeyImpl(const ForwardKeyEvent &) override {}
    void deleteSurroundingTextImpl(int offset, unsigned int count) override {
        if (offset != 0 || count != 1) std::abort();
        ++deletes;
        surroundingText().setText("", 0, 0);
        updateSurroundingText();
    }
    int deletes = 0;
    void updatePreeditImpl() override {}
    std::string committed;
};

int main(int argc, char **argv) {
    Instance instance(argc, argv);
    instance.addonManager().registerDefaultLoader(nullptr);
    instance.initialize();
    auto *entry = instance.inputMethodManager().entry("suzu");
    CHECK(entry && entry->addon() == "suzu");
    auto *engine = dynamic_cast<InputMethodEngine *>(instance.addonManager().addon("suzu", true));
    CHECK(engine && engine->getConfig());
    Context ic(instance);
    ic.focusIn();
    const CapabilityFlags caps{CapabilityFlag::SurroundingText, CapabilityFlag::Preedit};
    ic.setCapabilityFlags(caps);
    InputContextEvent activation(&ic, EventType::InputContextInputMethodActivated);
    auto configure = [&](bool read, bool swap) {
        RawConfig settings;
        settings["LocalAI"] = "True";
        settings["CustomPanel"] = "False";
        settings["ReadContext"] = read ? "True" : "False";
        settings["CursorSwap"] = swap ? "True" : "False";
        engine->setConfig(settings);
        engine->activate(*entry, activation);
    };
    auto key = [&](int sym, KeyStates states = KeyStates(), bool release = false) {
        KeyEvent event(&ic, Key(static_cast<KeySym>(sym), states), release);
        engine->keyEvent(*entry, event);
        return event.accepted();
    };
    auto shortcut = [&] { return key(FcitxKey_period, KeyState::Ctrl_Alt); };
    auto report = [&](const std::string &text, unsigned cursor) {
        ic.surroundingText().setText(text, cursor, cursor);
        ic.updateSurroundingText();
    };
    auto &panel = ic.inputPanel();
    configure(false, true); // The second permission cannot override the first.
    auto end = std::chrono::steady_clock::now() + 90s;
    while (!key('n')) {
        CHECK(std::chrono::steady_clock::now() < end);
        std::this_thread::sleep_for(50ms);
    }
    while (panel.auxDown().toString() != "本地 AI") {
        CHECK(std::chrono::steady_clock::now() < end);
        std::this_thread::sleep_for(30ms);
        key('n', KeyStates(), true);
    }
    CHECK(key(FcitxKey_Escape));
    report("你", 0);
    CHECK(!shortcut());
    configure(true, false);
    report("你", 0);
    CHECK(!shortcut());
    configure(true, true);
    CHECK(!shortcut()); // A stale buffer from before consent must not be read.
    ic.setCapabilityFlags(caps | CapabilityFlag::Terminal);
    report("你", 0);
    CHECK(!shortcut());
    ic.setCapabilityFlags(caps);
    engine->activate(*entry, activation);
    CHECK(!shortcut());
    report("你", 0);
    CHECK(key('n'));
    report("n你", 1); // The application's buffer includes the marked preedit.
    CHECK(key(FcitxKey_Escape));
    CHECK(!shortcut());
    report("你", 0);
    CHECK(shortcut());
    CHECK(key(FcitxKey_Escape)); // Cancel a lookup in flight.
    CHECK(ic.deletes == 0 && ic.committed.empty());
    CHECK(shortcut());

    auto &loop = instance.eventLoop();
    end = std::chrono::steady_clock::now() + 8s;
    int phase = 0;
    auto advance = [&]() -> int {
        CHECK(std::chrono::steady_clock::now() < end);
        auto list = panel.candidateList();
        if (!list) {
            // The lexicon loads asynchronously after the model.
            if (phase == 0) CHECK(shortcut());
            return 0;
        }
        CHECK(list->size() && panel.auxUp().toString() == "光标换词");
        if (phase == 0) {
            report("泥", 0); // Same number of bytes, same cursor, different suffix.
            list->candidate(0).select(&ic);
            CHECK(!panel.candidateList() && !ic.deletes && ic.committed.empty());
            report("你", 1);
            report("你", 0); // Automatic offer after a caret move.
        } else if (phase == 1) {
            ic.setCapabilityFlags(caps | CapabilityFlag::Sensitive);
            list->candidate(0).select(&ic);
            CHECK(!panel.candidateList() && !ic.deletes && ic.committed.empty());
            ic.setCapabilityFlags(caps);
            engine->activate(*entry, activation);
            CHECK(!shortcut());
            report("你", 0);
            CHECK(shortcut());
        } else {
            const auto chosen = list->candidate(0).text().toString();
            CHECK(!chosen.empty() && chosen != "你" && key('1'));
            CHECK(ic.deletes == 1 && ic.committed == chosen && !panel.candidateList());
            list->candidate(0).select(&ic);
            CHECK(ic.deletes == 1 && ic.committed == chosen);
            report(chosen, 1);
            ic.focusOut();
            ic.focusIn();
            engine->activate(*entry, activation);
            CHECK(!shortcut());
        }
        ++phase;
        return 0;
    };
    auto timer = loop.addTimeEvent(CLOCK_MONOTONIC, 0, 1000, [&](EventSourceTime *source, uint64_t) {
        if (advance() || phase == 3) loop.exit();
        else {
            source->setNextInterval(200000);
            source->setOneShot();
        }
        return true;
    });
    timer->setNextInterval(500000);
    timer->setOneShot();
    loop.exec();
    CHECK(phase == 3);
    engine->deactivate(*entry, activation);
    ic.focusOut();
    return 0;
}
