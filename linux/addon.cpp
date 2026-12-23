#include "client.h"
#include "suzu_core.h"

#include <dlfcn.h>
#include <filesystem>
#include <fcitx-config/iniparser.h>
#include <fcitx-utils/event.h>
#include <fcitx/addonfactory.h>
#include <fcitx/addonmanager.h>
#include <fcitx/candidatelist.h>
#include <fcitx/inputcontext.h>
#include <fcitx/inputmethodengine.h>
#include <fcitx/inputpanel.h>
#include <fcitx/instance.h>

namespace {
using namespace fcitx;
using namespace suzu::fcitx5;

FCITX_CONFIGURATION_CLASS(SuzuConfig,
    Option<bool> ai{this, "LocalAI", "使用已安装的本地模型重排候选", false};
    Option<bool> simplified{this, "Simplified", "简体中文", true};
    Option<bool> horizontal{this, "Horizontal", "横排候选", true};
    Option<bool> comments{this, "Comments", "显示拼音注释", true};
    Option<bool> badge{this, "Badge", "显示本地 AI 状态", true};
    Option<bool> clientPreedit{this, "ClientPreedit", "在应用中显示输入码", true};
    Option<bool> emoji{this, "Emoji", "表情候选", true};
    Option<bool> asciiPunct{this, "AsciiPunct", "英文标点", false};
)

constexpr char configPath[] = "conf/suzu.conf";

std::string workerPath() {
    Dl_info info{};
    if (!dladdr(configPath, &info) || !info.dli_fname) return {};
    return (std::filesystem::path(info.dli_fname).parent_path() / "suzu/suzu-worker").string();
}

bool restricted(CapabilityFlags flags) {
    return flags.testAny(CapabilityFlag::PasswordOrSensitive) ||
           flags.test(CapabilityFlag::Disable) || flags.test(CapabilityFlag::Digit) ||
           flags.test(CapabilityFlag::Number) || flags.test(CapabilityFlag::Dialable);
}

// The core indexes UTF-16 units. Fcitx expects a byte position in UTF-8.
int byteCursor(const std::string &text, int units) {
    size_t i = 0;
    while (i < text.size() && units > 0) {
        auto c = static_cast<unsigned char>(text[i]);
        units -= c >= 0xf0 ? 2 : 1;
        if (units < 0) break;
        ++i;
        while (i < text.size() && (text[i] & 0xc0) == 0x80) ++i;
    }
    return static_cast<int>(i);
}

using Action = std::function<void(Request)>;

class Word final : public CandidateWord {
public:
    Word(const Candidate &c, bool comment, int index, Action action)
        : CandidateWord(Text(c.text)), index_(index), action_(std::move(action)) {
        if (comment && *c.comment) setComment(Text(c.comment));
    }
    void select(InputContext *) const override {
        auto action = action_; // updating the panel may free this word
        action({Op::Select, index_});
    }
private:
    int index_;
    Action action_;
};

class Page final : public CommonCandidateList {
public:
    Page(const Response &r, const SuzuConfig &config, Action action)
        : previous_(r.previous), next_(r.next), action_(std::move(action)) {
        setLayoutHint(*config.horizontal ? CandidateLayoutHint::Horizontal : CandidateLayoutHint::Vertical);
        setPageSize(r.count);
        std::vector<std::string> labels;
        for (int i = 0; i < r.count; ++i) {
            labels.push_back(std::string(r.candidates[i].label) + ". ");
            append<Word>(r.candidates[i], *config.comments, i, action_);
        }
        setLabels(labels);
        if (r.highlighted >= 0 && r.highlighted < r.count) setCursorIndex(r.highlighted);
    }
    bool hasPrev() const override { return previous_; }
    bool hasNext() const override { return next_; }
    bool usedNextBefore() const override { return previous_; }
    int totalPages() const override { return -1; }
    int currentPage() const override { return -1; }
    void prev() override { if (previous_) dispatch(Op::Previous); }
    void next() override { if (next_) dispatch(Op::Next); }
private:
    void dispatch(Op op) {
        auto action = action_;
        action({op});
    }
    bool previous_, next_;
    Action action_;
};

class Engine final : public InputMethodEngine {
public:
    explicit Engine(Instance &instance) : client_(workerPath()) {
        readAsIni(config_, configPath);
        deployTimer_ = instance.eventLoop().addTimeEvent(CLOCK_MONOTONIC, 0, 10000,
            [this](EventSourceTime *, uint64_t) {
                auto *ic = current_.get();
                if (ic && ic->hasFocus() && !restricted(ic->capabilityFlags())) ensure(ic);
                return true;
            });
        deployTimer_->setEnabled(false);
        monitor_ = instance.watchEvent(EventType::InputContextCapabilityAboutToChange,
            EventWatcherPhase::PreInputMethod, [this](Event &event) {
                auto &change = static_cast<CapabilityAboutToChangeEvent &>(event);
                if (restricted(change.newFlags())) forget(change.inputContext());
            });
    }

    const Configuration *getConfig() const override { return &config_; }
    void reloadConfig() override {
        forget(current_.get());
        readAsIni(config_, configPath);
    }
    void setConfig(const RawConfig &raw) override {
        forget(current_.get());
        config_.load(raw, true);
        safeSaveAsIni(config_, configPath);
    }

    void activate(const InputMethodEntry &, InputContextEvent &event) override {
        auto *ic = event.inputContext();
        if (restricted(ic->capabilityFlags())) forget(current_.get());
        else ensure(ic);
    }
    void reset(const InputMethodEntry &, InputContextEvent &event) override {
        forget(event.inputContext());
    }
    void keyEvent(const InputMethodEntry &, KeyEvent &event) override {
        auto *ic = event.inputContext();
        if (restricted(ic->capabilityFlags())) {
            forget(ic);
            return;
        }
        const auto key = event.rawKey();
        // Rime matches editor bindings against the exact modifier mask. NumLock,
        // layout state and Fcitx repeat flags must not turn BackSpace into a
        // shortcut. Keep the raw symbol and Shift for Rime's ASCII composer.
        const auto states = key.states() & KeyState::SimpleMask;
        auto mods = static_cast<int32_t>(states.toInteger());
        if (states.test(KeyState::Super)) mods |= 1 << 26;
        if (event.isRelease()) mods |= 1 << 30;
        const auto sym = key.sym() == FcitxKey_KP_Enter ? FcitxKey_Return : key.sym();
        if (ensure(ic) && perform(ic, {Op::Key, static_cast<int32_t>(sym), mods}))
            event.filterAndAccept();
    }

private:
    void show(InputContext *ic) {
        ic->updatePreedit();
        ic->updateUserInterface(UserInterfaceComponent::InputPanel);
    }

    void forget(InputContext *ic) {
        if (!ic || current_.get() != ic) return;
        deployTimer_->setEnabled(false);
        current_.unwatch();
        ++generation_;
        if (ready_) {
            Response ignored{};
            client_.call({Op::Clear}, ignored);
        }
        ready_ = false;
        ic->inputPanel().reset();
        show(ic);
    }

    bool ensure(InputContext *ic) {
        if (current_.get() == ic && ready_) return true;
        // Expired input contexts must also invalidate callbacks held by the UI.
        ++generation_;
        if (current_.get() != ic) forget(current_.get());
        current_ = ic->watch();
        Response r{};
        auto status = client_.call({Op::Activate, *config_.ai, *config_.simplified,
                                    *config_.emoji, *config_.asciiPunct}, r);
        ready_ = status == Status::Ready;
        if (status == Status::Deploying) {
            deployTimer_->setNextInterval(150000);
            deployTimer_->setOneShot();
        } else {
            deployTimer_->setEnabled(false);
        }
        ic->inputPanel().reset();
        if (!ready_) {
            ic->inputPanel().setAuxUp(Text(status == Status::Deploying ?
                "Suzu 正在部署词库，暂时直通按键" : "Suzu 服务不可用，暂时直通按键"));
        }
        show(ic);
        return ready_;
    }

    bool perform(InputContext *ic, Request request) {
        Response r{};
        if (client_.call(request, r) != Status::Ready) {
            ready_ = false;
            forget(ic);
            return false;
        }
        const auto version = ++generation_;
        if (*r.commit) ic->commitString(r.commit);
        if (version != generation_ || current_.get() != ic) return r.handled;
        auto &panel = ic->inputPanel();
        panel.reset();
        if (*r.preedit) {
            Text preedit(r.preedit, {TextFormatFlag::Underline, TextFormatFlag::DontCommit});
            preedit.setCursor(byteCursor(r.preedit, r.caret));
            if (*config_.clientPreedit && ic->capabilityFlags().test(CapabilityFlag::Preedit)) panel.setClientPreedit(preedit);
            else panel.setPreedit(preedit);
        }
        if (r.count && *config_.ai && *config_.badge) {
            if (r.ai == SUZU_AI_READY) panel.setAuxDown(Text("本地 AI"));
            else if (r.ai == SUZU_AI_LOADING) panel.setAuxDown(Text("本地模型加载中"));
            else panel.setAuxDown(Text("本地 AI 未就绪，使用拼音候选"));
        }
        if (r.count) {
            panel.setCandidateList(std::make_unique<Page>(r, config_, [this, version](Request q) {
                auto *focused = current_.get();
                if (version == generation_ && focused && focused->hasFocus() &&
                    !restricted(focused->capabilityFlags())) perform(focused, q);
            }));
        }
        show(ic);
        return r.handled;
    }

    SuzuConfig config_;
    Client client_;
    TrackableObjectReference<InputContext> current_;
    bool ready_ = false;
    uint64_t generation_ = 0;
    std::unique_ptr<EventSourceTime> deployTimer_;
    std::unique_ptr<HandlerTableEntry<EventHandler>> monitor_;
};

class Factory final : public AddonFactory {
public:
    AddonInstance *create(AddonManager *manager) override { return new Engine(*manager->instance()); }
};
} // namespace

FCITX_ADDON_FACTORY_V2_BACKWARDS(suzu, Factory)
