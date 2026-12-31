#include "client.h"
#include "cursor_swap.h"
#include "host_context.h"
#include "panel_client.h"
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
#include <utility>

namespace {
using namespace fcitx;
using namespace suzu::fcitx5;

FCITX_CONFIGURATION_CLASS(SuzuConfig,
    Option<bool> ai{this, "LocalAI", "使用已安装的本地模型重排候选", false};
    Option<bool> context{this, "ReadContext", "允许本地 AI 读取光标前文（限当前输入框）", false};
    Option<bool> swap{this, "CursorSwap", "允许光标换词读取光标附近文字并替换选定词（需开启回读）", false};
    Option<bool> simplified{this, "Simplified", "简体中文", true};
    Option<bool> customPanel{this, "CustomPanel", "Suzu 自绘候选窗", true};
    Option<bool> horizontal{this, "Horizontal", "横排候选", true};
    Option<bool> comments{this, "Comments", "显示拼音注释", true};
    Option<bool> badge{this, "Badge", "显示本地 AI 状态", true};
    Option<bool> clientPreedit{this, "ClientPreedit", "在应用中显示输入码", true};
    Option<bool> emoji{this, "Emoji", "表情候选", true};
    Option<bool> asciiPunct{this, "AsciiPunct", "英文标点", false};
)

constexpr char configPath[] = "conf/suzu.conf";

std::string helperPath(const char *name) {
    Dl_info info{};
    if (!dladdr(configPath, &info) || !info.dli_fname) return {};
    return (std::filesystem::path(info.dli_fname).parent_path() / "suzu" / name).string();
}

bool restricted(CapabilityFlags flags) {
    return flags.testAny(CapabilityFlag::PasswordOrSensitive) ||
           flags.test(CapabilityFlag::Disable) || flags.test(CapabilityFlag::Digit) ||
           flags.test(CapabilityFlag::Number) || flags.test(CapabilityFlag::Dialable);
}

bool supportsReading(CapabilityFlags flags) {
    return !restricted(flags) && flags.test(CapabilityFlag::SurroundingText) &&
           !flags.test(CapabilityFlag::Terminal);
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
    explicit Engine(Instance &instance) : client_(instance.eventLoop(), helperPath("suzu-worker"), [this](int32_t token) {
            auto *ic = current_.get();
            if (ready_ && composing_ && ic && ic->hasFocus() && !restricted(ic->capabilityFlags()) && sessionAI_)
                perform(ic, {Op::Refresh, token});
        }, [this](const SwapReply &reply) { swap_.receive(reply); }, [this] {
            auto *ic = current_.get();
            if (!ic) return;
            // Start loading before the next key. A child that fails again
            // before processing any keys must not cause a respawn loop.
            const bool restart = ready_ && canRestart_ && ic->hasFocus() && !restricted(ic->capabilityFlags());
            fresh_.unwatch();
            ready_ = false;
            forget(ic, !restart);
            if (restart) {
                canRestart_ = false;
                firstKeyAfterExit_ = true;
                ensure(ic);
            }
        }),
        swap_(instance.eventLoop(), [this](const SwapRequest &request) { return client_.sendSwap(request); },
            [this]() -> std::optional<SwapContext> {
                auto *ic = current_.get();
                if (!canRead(ic) || !*config_.swap || composing_ || !host_.confirmed()) return {};
                return SwapContext{ic, generation_, *config_.horizontal};
            }, [this](bool active) {
                // A client may echo the deletion and the insertion separately
                // or leave the Fcitx cache untouched until a later update.
                if (active) {
                    replacing_ = true;
                    replacementEcho_ = false;
                    return;
                }
                if (!replacing_) return;
                replacing_ = false;
                auto *ic = current_.get();
                if (!canRead(ic)) return;
                publish(host_.invalidate(true));
                if (canRead(ic) && replacementEcho_) observe(ic, false);
            }),
        custom_(instance.eventLoop(), helperPath("suzu-panel"), [this](uint64_t serial, int action) {
            auto *ic = current_.get();
            if (!pending_ || generation_ != serial || !ic || !ic->hasFocus() ||
                restricted(ic->capabilityFlags())) return;
            if (action == PanelClient::Fallback || action == PanelClient::Resume) {
                // Repaint only this focus's latest page. A new frame must also
                // invalidate clicks queued against the previous presentation.
                ic->inputPanel().reset();
                if (action == PanelClient::Resume) {
                    ++generation_;
                    display(ic, *pending_);
                } else native(ic, *pending_);
                show(ic);
            } else if (action == -1 && pending_->previous) perform(ic, {Op::Previous});
            else if (action == -2 && pending_->next) perform(ic, {Op::Next});
            else if (action >= 0 && action < pending_->count) perform(ic, {Op::Select, action});
        }) {
        readAsIni(config_, configPath);
        applyConfig();
        activationTimer_ = instance.eventLoop().addTimeEvent(CLOCK_MONOTONIC, 0, 10000,
            [this](EventSourceTime *, uint64_t) {
                auto *ic = current_.get();
                if (ic && ic->hasFocus() && !restricted(ic->capabilityFlags())) ensure(ic);
                return true;
            });
        activationTimer_->setEnabled(false);
        cursor_ = instance.watchEvent(EventType::InputContextCursorRectChanged,
            EventWatcherPhase::PostInputMethod, [this](Event &event) {
                auto *ic = static_cast<InputContextEvent &>(event).inputContext();
                if (ic == current_.get() && pending_) custom_.move(*ic);
            });
        for (auto type : {EventType::InputContextFocusOut, EventType::InputContextDestroyed}) {
            focus_.push_back(instance.watchEvent(type, EventWatcherPhase::PreInputMethod,
                [this](Event &event) {
                    auto *ic = static_cast<InputContextEvent &>(event).inputContext();
                    if (fresh_.get() == ic) fresh_.unwatch();
                    forget(ic, event.type() != EventType::InputContextDestroyed);
                }));
        }
        monitor_ = instance.watchEvent(EventType::InputContextCapabilityAboutToChange,
            EventWatcherPhase::PreInputMethod, [this](Event &event) {
                auto &change = static_cast<CapabilityAboutToChangeEvent &>(event);
                auto *ic = change.inputContext();
                if (!supportsReading(change.newFlags()) && fresh_.get() == ic) fresh_.unwatch();
                if (restricted(change.newFlags()) || (*config_.context && supportsReading(change.oldFlags()) &&
                                                       !supportsReading(change.newFlags()))) forget(ic);
            });
        surrounding_ = instance.watchEvent(EventType::InputContextSurroundingTextUpdated,
            EventWatcherPhase::PostInputMethod, [this](Event &event) {
                auto *ic = static_cast<InputContextEvent &>(event).inputContext();
                if (!*config_.context || !*config_.ai || !ic->hasFocus() || !supportsReading(ic->capabilityFlags())) return;
                fresh_ = ic->watch();
                // Some applications include the marked preedit in the buffer.
                // Freeze the prefix until the composition has ended.
                if (canRead(ic)) {
                    if (composing_) reportedPreedit_ = true;
                    else if (replacing_) replacementEcho_ = true;
                    else observe(ic);
                }
            });
    }

    const Configuration *getConfig() const override { return &config_; }
    void reloadConfig() override {
        forget(current_.get());
        fresh_.unwatch();
        readAsIni(config_, configPath);
        applyConfig();
    }
    void setConfig(const RawConfig &raw) override {
        forget(current_.get());
        fresh_.unwatch();
        config_.load(raw, true);
        applyConfig();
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
        // Fcitx owns Shift taps and the keyboard owns Caps Lock. Rime can
        // receive just part of a switch and latch ascii_mode on release.
        // Leave both edges unhandled, keeping Shift on the actual chord.
        if (key.sym() == FcitxKey_Shift_L || key.sym() == FcitxKey_Shift_R ||
            key.sym() == FcitxKey_Caps_Lock) return;
        // Rime matches editor bindings against the exact modifier mask. NumLock,
        // layout state and Fcitx repeat flags must not turn BackSpace into a
        // shortcut. Keep the raw symbol and Shift for shortcuts and mixed input.
        const auto states = key.states() & KeyState::SimpleMask;
        auto mods = static_cast<int32_t>(states.toInteger());
        if (states.test(KeyState::Super)) mods |= 1 << 26;
        if (event.isRelease()) mods |= 1 << 30;
        const auto sym = key.sym() == FcitxKey_KP_Enter ? FcitxKey_Return : key.sym();
        if (!ensure(ic, std::exchange(firstKeyAfterExit_, false)) || swap_.key(event)) return;
        if (perform(ic, {Op::Key, static_cast<int32_t>(sym), mods}))
            event.filterAndAccept();
    }

private:
    void applyConfig() {
        // Also enforce this dependency for direct Fcitx configuration changes.
        if (!*config_.context) config_.swap.setValue(false);
        custom_.configure(*config_.customPanel);
    }

    bool canRead(InputContext *ic) const {
        return *config_.context && *config_.ai && sessionAI_ && ready_ && ic && ic == current_.get() &&
               fresh_.get() == ic && ic->hasFocus() && supportsReading(ic->capabilityFlags());
    }

    void publish(const std::optional<HostContext::Change> &change) {
        if (!change) return;
        swap_.cancel();
        if (!client_.update(change->message)) {
            ready_ = false;
            forget(current_.get());
        } else if (change->moved && *config_.swap) {
            swap_.onMove();
        }
    }

    void observe(InputContext *ic, bool allowSwap = true) {
        auto change = host_.observe(ic->surroundingText());
        if (!change) swap_.revalidate();
        else {
            if (!allowSwap) change->moved = false;
            publish(change);
        }
    }

    void show(InputContext *ic) {
        ic->updatePreedit();
        ic->updateUserInterface(UserInterfaceComponent::InputPanel);
    }

    void hideCustom() {
        pending_.reset();
        custom_.hide();
    }

    void forget(InputContext *ic, bool repaint = true) {
        if (!ic || current_.get() != ic) return;
        activationTimer_->setEnabled(false);
        swap_.cancel();
        firstKeyAfterExit_ = false;
        host_ = {};
        sessionAI_ = composing_ = reportedPreedit_ = replacing_ = false;
        hideCustom();
        current_.unwatch();
        ++generation_;
        if (ready_) {
            Response ignored{};
            client_.call({Op::Clear}, ignored);
        }
        ready_ = false;
        if (repaint) {
            ic->inputPanel().reset();
            show(ic);
        }
    }

    bool ensure(InputContext *ic, bool waitForRestart = false) {
        if (current_.get() == ic && ready_) return true;
        // Expired input contexts must also invalidate callbacks held by the UI.
        ++generation_;
        if (current_.get() != ic) forget(current_.get());
        hideCustom();
        if (*config_.customPanel) custom_.start();
        current_ = ic->watch();
        Response r{};
        int permissions = *config_.ai ? localAI : 0;
        if (waitForRestart) permissions |= waitForStartup;
        if (*config_.ai && *config_.context) {
            permissions |= readContext;
            if (*config_.swap) permissions |= cursorSwap;
        }
        auto status = client_.call({Op::Activate, permissions, *config_.simplified,
                                    *config_.emoji, *config_.asciiPunct}, r);
        ready_ = status == Status::Ready;
        sessionAI_ = *config_.ai;
        if (canRead(ic)) observe(ic);
        if (status == Status::Deploying || client_.recovering()) {
            activationTimer_->setNextInterval(150000);
            activationTimer_->setOneShot();
        } else {
            activationTimer_->setEnabled(false);
        }
        ic->inputPanel().reset();
        if (!ready_) {
            const char *message = "Suzu 服务不可用，暂时直通按键";
            if (status == Status::Deploying) message = "Suzu 正在部署词库，暂时直通按键";
            if (client_.recovering()) message = "Suzu 正在恢复，暂时直通按键";
            ic->inputPanel().setAuxUp(Text(message));
        }
        show(ic);
        return ready_;
    }

    bool perform(InputContext *ic, Request request) {
        Response r{};
        if (client_.call(request, r) != Status::Ready) {
            ready_ = false;
            fresh_.unwatch();
            const bool retry = client_.recovering() && ic->hasFocus() && !restricted(ic->capabilityFlags());
            forget(ic, !retry);
            if (retry) ensure(ic);
            return false;
        }
        if (request.op == Op::Key) canRestart_ = true;
        // The core vetoes late updates after edits, paging or a new session.
        // A refresh is only allowed to replace an untouched candidate page.
        if (request.op == Op::Refresh && (!r.handled || *r.commit || !*r.preedit)) return false;
        const auto version = ++generation_;
        const bool wasAI = sessionAI_;
        sessionAI_ = r.ai != SUZU_AI_DISABLED;
        composing_ = *r.preedit != 0;
        const bool checkBuffer = !composing_ && std::exchange(reportedPreedit_, false);
        if (*config_.context && *config_.ai && wasAI && !sessionAI_) {
            publish(host_.invalidate(true));
            fresh_.unwatch();
        } else if (canRead(ic) && !composing_) {
            // If the last report still contains marked text or the application
            // moved the caret during composition, wait for an unmarked report.
            if (checkBuffer && !host_.matches(ic->surroundingText())) {
                publish(host_.invalidate(false));
                fresh_.unwatch();
            } else if (*r.commit) publish(host_.commit(r.commit));
            else if (!r.handled && request.op == Op::Key && !(request.modifiers & (1 << 30)) &&
                     !(request.value >= FcitxKey_Shift_L && request.value <= FcitxKey_Hyper_R))
                publish(host_.invalidate(false));
        }
        if (*r.commit) ic->commitString(r.commit);
        if (version != generation_ || current_.get() != ic) return r.handled;
        ic->inputPanel().reset();
        pending_.reset();
        if ((r.count || (*r.preedit && !inlinePreedit(ic))) && *config_.customPanel && ic->hasFocus() &&
            !restricted(ic->capabilityFlags())) {
            // Keep display data during native fallback, never a pending commit.
            std::memset(r.commit, 0, sizeof r.commit);
            pending_ = std::make_unique<Response>(r);
            display(ic, r);
        } else {
            custom_.hide();
            native(ic, r);
        }
        show(ic);
        return r.handled;
    }

    bool inlinePreedit(InputContext *ic) const {
        return *config_.clientPreedit && ic->capabilityFlags().test(CapabilityFlag::Preedit);
    }

    void display(InputContext *ic, const Response &r) {
        if (custom_.present(*ic, generation_, serialize(r, inlinePreedit(ic)))) preedit(ic, r, true);
        else native(ic, r);
    }

    const char *badge(const Response &r) const {
        if (!r.count || !*config_.badge || (!*config_.ai && r.ai == SUZU_AI_DISABLED)) return "";
        if (r.ai == SUZU_AI_READY) return "本地 AI";
        if (r.ai == SUZU_AI_LOADING) return "本地模型加载中";
        return "本地 AI 未就绪，使用拼音候选";
    }

    // NUL-separated UTF-8 fields. Never include commits, raw keys, application
    // identity, surrounding text, or annotations hidden in the settings.
    std::string serialize(const Response &r, bool inlineCode) const {
        using std::to_string;
        std::string state = to_string(*config_.horizontal) + " " + to_string(byteCursor(r.preedit, r.caret))
            + " " + to_string(r.highlighted) + " " + to_string(r.previous) + " " + to_string(r.next)
            + " " + to_string(r.count);
        auto field = [&state](const char *s) { state += '\0'; state += s; };
        field(inlineCode ? "" : r.preedit);
        field(badge(r));
        for (int i = 0; i < r.count; i++) {
            field(r.candidates[i].label);
            field(r.candidates[i].text);
            field(*config_.comments ? r.candidates[i].comment : "");
        }
        return state;
    }

    void preedit(InputContext *ic, const Response &r, bool custom) {
        if (!*r.preedit) return;
        Text text(r.preedit, {TextFormatFlag::Underline, TextFormatFlag::DontCommit});
        text.setCursor(byteCursor(r.preedit, r.caret));
        if (inlinePreedit(ic))
            ic->inputPanel().setClientPreedit(text);
        else if (!custom) ic->inputPanel().setPreedit(text);
    }

    void native(InputContext *ic, const Response &r) {
        preedit(ic, r, false);
        if (r.count) {
            if (*badge(r)) ic->inputPanel().setAuxDown(Text(badge(r)));
            ic->inputPanel().setCandidateList(std::make_unique<Page>(r, config_, [this, version = generation_](Request q) {
                auto *focused = current_.get();
                if (version == generation_ && focused && focused->hasFocus() &&
                    !restricted(focused->capabilityFlags())) perform(focused, q);
            }));
        }
    }

    SuzuConfig config_;
    Client client_;
    CursorSwap swap_;
    HostContext host_;
    PanelClient custom_;
    std::unique_ptr<Response> pending_;
    std::unique_ptr<HandlerTableEntry<EventHandler>> cursor_;
    std::vector<std::unique_ptr<HandlerTableEntry<EventHandler>>> focus_;
    TrackableObjectReference<InputContext> current_, fresh_;
    bool ready_ = false, canRestart_ = true, firstKeyAfterExit_ = false;
    bool composing_ = false, reportedPreedit_ = false, sessionAI_ = false;
    bool replacing_ = false, replacementEcho_ = false;
    uint64_t generation_ = 0;
    std::unique_ptr<EventSourceTime> activationTimer_;
    std::unique_ptr<HandlerTableEntry<EventHandler>> monitor_, surrounding_;
};

class Factory final : public AddonFactory {
public:
    AddonInstance *create(AddonManager *manager) override { return new Engine(*manager->instance()); }
};
} // namespace

FCITX_ADDON_FACTORY_V2_BACKWARDS(suzu, Factory)
