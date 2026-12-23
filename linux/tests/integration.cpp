#include <fcitx-config/rawconfig.h>
#include <fcitx/addonmanager.h>
#include <fcitx/candidatelist.h>
#include <fcitx/inputcontext.h>
#include <fcitx/inputmethodengine.h>
#include <fcitx/inputmethodmanager.h>
#include <fcitx/inputpanel.h>
#include <fcitx/instance.h>

#include <chrono>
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
    void deleteSurroundingTextImpl(int, unsigned int) override { std::abort(); }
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
    ic.setCapabilityFlags(CapabilityFlag::Preedit);
    InputContextEvent activation(&ic, EventType::InputContextInputMethodActivated);
    engine->activate(*entry, activation);
    auto key = [&](int sym, bool release = false, KeyStates states = KeyStates()) {
        KeyEvent event(&ic, Key(static_cast<KeySym>(sym), states), release);
        engine->keyEvent(*entry, event);
        return event.accepted();
    };
    auto &panel = ic.inputPanel();
    auto end = std::chrono::steady_clock::now() + 90s;
    while (!key('n')) {
        CHECK(std::chrono::steady_clock::now() < end);
        std::this_thread::sleep_for(50ms);
    }
    CHECK(panel.clientPreedit().toString() == "n" && panel.auxDown().empty());
    key('n', true);
    for (char c : std::string("ihao")) CHECK(key(c));
    auto first = panel.candidateList();
    CHECK(first && first->size() && first->candidate(0).text().toString() == "你好");
    CHECK(first->toPageable() && first->toPageable()->hasNext());
    first->toPageable()->next();
    auto second = panel.candidateList();
    CHECK(second && second->toPageable()->hasPrev());
    first->candidate(0).select(&ic); // stale callback
    CHECK(ic.committed.empty());
    second->toPageable()->prev();
    panel.candidateList()->candidate(0).select(&ic);
    CHECK(ic.committed == "你好" && panel.clientPreedit().empty() && !panel.candidateList());

    for (auto flag : {CapabilityFlag::Password, CapabilityFlag::Sensitive, CapabilityFlag::Disable,
                      CapabilityFlag::Number, CapabilityFlag::Digit, CapabilityFlag::Dialable}) {
        CHECK(key('n'));
        auto old = panel.candidateList();
        CHECK(old);
        ic.setCapabilityFlags({CapabilityFlag::Preedit, flag});
        CHECK(!panel.candidateList() && panel.clientPreedit().empty());
        CHECK(!key('x') && !key('x', true));
        old->candidate(0).select(&ic);
        CHECK(ic.committed == "你好");
        ic.setCapabilityFlags(CapabilityFlag::Preedit);
    }

    // Test physical press/release pairs, including the state bits a desktop
    // sends while Num Lock is on. A leaked BackSpace would delete host text.
    for (KeyStates states : {KeyStates{}, KeyStates{KeyState::NumLock},
                             KeyStates{KeyState::NumLock, KeyState::Mod5}}) {
        auto tap = [&](int sym) {
            const bool handled = key(sym, false, states);
            key(sym, true, states);
            return handled;
        };
        CHECK(!tap(FcitxKey_BackSpace) && !tap(FcitxKey_Escape) && !tap(FcitxKey_Return));
        CHECK(tap('n') && tap('i') && tap('n'));
        CHECK(tap(FcitxKey_BackSpace) && panel.clientPreedit().toString() == "ni");
        CHECK(key(FcitxKey_BackSpace, false, states | KeyState::Repeat));
        key(FcitxKey_BackSpace, true, states);
        CHECK(panel.clientPreedit().toString() == "n");
        CHECK(tap('i') && panel.clientPreedit().toString() == "ni");
        auto cancelled = panel.candidateList();
        CHECK(cancelled && tap(FcitxKey_Escape));
        CHECK(!panel.candidateList() && panel.clientPreedit().empty());
        cancelled->candidate(0).select(&ic);
        CHECK(ic.committed == "你好");
        CHECK(tap('h') && panel.clientPreedit().toString() == "h");
        CHECK(tap(FcitxKey_BackSpace) && panel.clientPreedit().empty());
        CHECK(!tap(FcitxKey_BackSpace));
        for (int enter : {FcitxKey_Return, FcitxKey_KP_Enter}) {
            for (char c : std::string("hello")) CHECK(tap(c));
            CHECK(tap(enter));
            CHECK(ic.committed == "你好hello");
            CHECK(panel.clientPreedit().empty() && !panel.candidateList());
            CHECK(!tap(enter));
            ic.committed = "你好";
        }
    }
    ic.setCapabilityFlags(CapabilityFlag::NoFlag);
    CHECK(key('a') && panel.preedit().toString() == "a");
    engine->reset(*entry, activation);
    CHECK(panel.preedit().empty() && !panel.candidateList());
    for (char c : std::string("zhongguo ")) CHECK(key(c));
    CHECK(ic.committed == "你好中国");
    CHECK(key('n'));
    engine->deactivate(*entry, activation);
    CHECK(panel.preedit().empty() && ic.committed == "你好中国");
    RawConfig settings;
    settings["LocalAI"] = "True";
    settings["Horizontal"] = "False";
    engine->setConfig(settings);
    CHECK(key('n'));
    end = std::chrono::steady_clock::now() + 5s;
    while (panel.auxDown().toString() != "本地 AI") {
        CHECK(std::chrono::steady_clock::now() < end);
        std::this_thread::sleep_for(30ms);
        key('n', true);
    }
    CHECK(panel.candidateList()->layoutHint() == CandidateLayoutHint::Vertical);
    for (char c : std::string("ihao1")) CHECK(key(c));
    CHECK(ic.committed == "你好中国你好");
    CHECK(key('n') && key(FcitxKey_Escape));
    CHECK(!panel.candidateList() && panel.preedit().empty());
    engine->deactivate(*entry, activation);
    ic.focusOut();
    return 0;
}
