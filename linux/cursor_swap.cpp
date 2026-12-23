#include "cursor_swap.h"

#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstring>
#include <fcitx-utils/utf8.h>
#include <fcitx/candidatelist.h>
#include <fcitx/inputpanel.h>
#include <string_view>

namespace suzu::fcitx5 {
using namespace fcitx;
using namespace std::chrono;

namespace {
constexpr auto debounce = 80ms;
constexpr auto lookupLimit = 900ms;
constexpr auto offerLimit = 10s;

bool han(uint32_t c) { return c >= 0x4e00 && c <= 0x9fff; }

// Fcitx may briefly display its input method name on focus in.
bool composing(const InputPanel &panel, const std::shared_ptr<CandidateList> &menu = {}) {
    return panel.candidateList() != menu || !panel.preedit().empty() || !panel.clientPreedit().empty();
}

// Unlike the preedit caret, both Fcitx surrounding text and cursor_swap
// count code points. Only copy the short window the core can use.
bool window(const InputContext &ic, SwapRequest &request, int before = swapBefore, int after = swapAfter) {
    if (!ic.hasFocus() || !ic.capabilityFlags().test(CapabilityFlag::SurroundingText)) return false;
    const auto &s = ic.surroundingText();
    if (!s.isValid() || s.cursor() != s.anchor()) return false;
    const auto &text = s.text();
    request.cursor = std::min<unsigned>(s.cursor(), before);
    auto start = text.begin(), end = start;
    size_t i = 0;
    while (i < size_t(s.cursor()) + after && end != text.end()) {
        uint32_t cp;
        end = utf8::getNextChar(end, text.end(), &cp);
        if (!cp || !utf8::isValidChar(cp)) return false;
        if (++i == s.cursor() - request.cursor) start = end;
    }
    if (i < s.cursor()) return false;
    if (static_cast<size_t>(end - start) >= sizeof request.text) return false;
    *std::copy(start, end, request.text) = 0;
    return true;
}

template<typename T>
bool number(std::string_view field, T &out) {
    const auto [end, ec] = std::from_chars(field.begin(), field.end(), out);
    return ec == std::errc{} && end == field.end();
}

class SwapWord final : public CandidateWord {
public:
    SwapWord(const std::string &word, int offset, int length, std::function<void(InputContext *)> pick)
        : CandidateWord(Text(word)), pick_(std::move(pick)) {
        // Describe the replacement span without exposing original text.
        if (offset < 0) setComment(Text("前" + std::to_string(-offset) +
                                       " 后" + std::to_string(length + offset)));
        else setComment(Text("后" + std::to_string(length)));
    }

    void select(InputContext *ic) const override {
        auto pick = pick_; // selection can free this candidate
        pick(ic);
    }

private:
    std::function<void(InputContext *)> pick_;
};
} // namespace

CursorSwap::CursorSwap(EventLoop &loop, std::function<bool(const SwapRequest &)> send,
                       std::function<std::optional<SwapContext>()> read, std::function<void(bool)> replacing)
    : send_(std::move(send)), read_(std::move(read)), replacing_(std::move(replacing)) {
    timer_ = loop.addTimeEvent(CLOCK_MONOTONIC, 0, 1000, [this](EventSourceTime *, uint64_t) {
        if (current_ && !querying_ && options_.empty()) query();
        else cancel();
        return true;
    });
    timer_->setEnabled(false);
}

void CursorSwap::cancel() {
    if (!current_) return;
    timer_->setEnabled(false);
    auto *ic = current_->ic.get();
    const auto menu = menu_.lock();
    if (querying_) send_({current_->request.token, -1, {}});
    querying_ = false;
    current_->request = {};
    current_.reset();
    options_.clear();
    menu_.reset();
    if (ic && menu && ic->inputPanel().candidateList() == menu) {
        ic->inputPanel().setCandidateList(nullptr);
        ic->inputPanel().setAuxUp({});
        ic->updateUserInterface(UserInterfaceComponent::InputPanel);
    }
}

void CursorSwap::onMove() { begin(nullptr); }

void CursorSwap::revalidate() {
    if (current_ && ((!options_.empty() && menu_.expired()) || !match(*current_))) cancel();
}

bool CursorSwap::begin(InputContext *manual) {
    cancel();
    auto ctx = read_();
    if (!ctx || !ctx->ic || (manual && ctx->ic != manual) || composing(ctx->ic->inputPanel()))
        return false;
    SwapRequest request{++token_, 0, {}};
    if (!window(*ctx->ic, request)) return false;
    const auto *caret = utf8::nextNChar(request.text, request.cursor);
    if (!*caret || !han(utf8::getChar(std::string_view(caret)))) return false;
    const auto &s = ctx->ic->surroundingText();
    current_ = Snapshot{ctx->ic->watch(), ctx->version, s.cursor(), s.text().size(), request};
    deadline_ = steady_clock::now() + lookupLimit;
    if (manual) return query();
    timer_->setNextInterval(duration_cast<microseconds>(debounce).count());
    timer_->setOneShot();
    return true;
}

std::optional<SwapContext> CursorSwap::match(const Snapshot &snapshot) const {
    auto ctx = read_();
    const auto &request = snapshot.request;
    const int after = int(utf8::length(std::string_view(request.text))) - request.cursor;
    SwapRequest now{};
    if (!ctx || !ctx->ic || ctx->ic != snapshot.ic.get() || ctx->version != snapshot.version ||
        composing(ctx->ic->inputPanel(), menu_.lock()) ||
        !window(*ctx->ic, now, request.cursor, after) || ctx->ic->surroundingText().cursor() != snapshot.caret ||
        ctx->ic->surroundingText().text().size() != snapshot.bytes ||
        now.cursor != request.cursor || std::strcmp(now.text, request.text))
        return std::nullopt;
    return ctx;
}

bool CursorSwap::query() {
    const auto remaining = duration_cast<microseconds>(deadline_ - steady_clock::now());
    if (remaining <= 0us || !match(*current_) || !send_(current_->request)) {
        cancel();
        return false;
    }
    querying_ = true;
    timer_->setNextInterval(remaining.count());
    timer_->setOneShot();
    return true;
}

bool CursorSwap::parse(const SwapReply &reply) {
    if (reply.lines[sizeof reply.lines - 1]) return false;
    const auto &request = current_->request;
    const std::string_view text(request.text);
    const int n = static_cast<int>(utf8::length(text));
    std::string_view lines(reply.lines);
    while (!lines.empty()) {
        std::string_view fields[4];
        for (int i = 0; i < 4; ++i) {
            const auto end = lines.find(i == 3 ? '\n' : '\t');
            if (end == lines.npos || !end) return false;
            fields[i] = lines.substr(0, end);
            lines.remove_prefix(end + 1);
        }
        int start, end;
        double score;
        if (options_.size() >= 8 || !number(fields[0], start) || !number(fields[1], end) ||
            (fields[2] != "-" && (!number(fields[2], score) || !std::isfinite(score))) ||
            start < 0 || start > request.cursor || end <= request.cursor || end > n ||
            end - start > (start == request.cursor ? 4 : 3) ||
            utf8::lengthValidated(fields[3]) != size_t(end - start)) return false;
        const auto begin = utf8::nextNChar(text.begin(), start);
        const std::string_view original(begin, utf8::nextNChar(begin, end - start));
        if (original == fields[3]) return false;
        for (auto word : {original, fields[3]})
            for (auto c : utf8::MakeUTF8CharRange(word)) if (!han(c)) return false;
        options_.push_back({start - request.cursor, end - start, std::string(fields[3])});
    }
    return !options_.empty();
}

void CursorSwap::receive(const SwapReply &reply) {
    if (!querying_ || reply.token != current_->request.token) return;
    querying_ = false;
    const auto ctx = match(*current_);
    if (!ctx || steady_clock::now() >= deadline_ || !parse(reply)) {
        cancel();
        return;
    }
    auto list = std::make_unique<CommonCandidateList>();
    list->setLayoutHint(ctx->horizontal ? CandidateLayoutHint::Horizontal : CandidateLayoutHint::Vertical);
    list->setPageSize(options_.size());
    std::vector<std::string> labels;
    for (size_t i = 0; i < options_.size(); ++i) {
        const auto &o = options_[i];
        labels.push_back(std::to_string(i + 1) + ". ");
        list->append<SwapWord>(o.word, o.offset, o.length, [self = watch(), token = reply.token, i](InputContext *ic) {
            if (auto *swap = self.get()) swap->choose(ic, token, i);
        });
    }
    list->setLabels(labels);
    list->setCursorIndex(0);
    auto &panel = ctx->ic->inputPanel();
    panel.reset();
    panel.setAuxUp(Text("光标换词"));
    panel.setCandidateList(std::move(list));
    menu_ = panel.candidateList();
    deadline_ = steady_clock::now() + offerLimit;
    timer_->setNextInterval(duration_cast<microseconds>(offerLimit).count());
    timer_->setOneShot();
    ctx->ic->updateUserInterface(UserInterfaceComponent::InputPanel);
}

void CursorSwap::choose(InputContext *ic, uint64_t token, size_t index) {
    if (!current_ || current_->request.token != token || index >= options_.size() ||
        !ic || current_->ic.get() != ic) return;
    auto snapshot = *current_;
    const auto option = options_[index];
    const bool visible = !menu_.expired() && ic->inputPanel().candidateList() == menu_.lock();
    cancel();
    if (!visible || token != token_ || steady_clock::now() >= deadline_ || !match(snapshot)) return;

    // Fcitx exposes delete + commit as two operations. Re-entrant frontends
    // can invalidate the focus or revoke permission while dispatching either.
    replacing_(true);
    if (match(snapshot)) {
        ic->deleteSurroundingText(option.offset, option.length);
        // Asynchronous hosts still expose the original buffer. A synchronous
        // host must expose exactly the requested deletion at its new caret.
        bool valid = match(snapshot).has_value();
        if (!valid) {
            auto &request = snapshot.request;
            request.cursor += option.offset;
            snapshot.caret += option.offset;
            auto *start = utf8::nextNChar(request.text, request.cursor);
            const auto *end = utf8::nextNChar(start, option.length);
            snapshot.bytes -= end - start;
            std::memmove(start, end, std::strlen(end) + 1);
            valid = match(snapshot).has_value();
        }
        if (valid && token == token_) ic->commitString(option.word);
    }
    replacing_(false);
}

bool CursorSwap::key(KeyEvent &event) {
    auto *ic = event.inputContext();
    const auto key = event.rawKey();
    if (event.isRelease() || key.isModifier()) return current_ && current_->ic.get() == ic;
    const auto states = key.states() & KeyStates{KeyState::SimpleMask, KeyState::Mod5};
    const auto sym = key.sym();
    if (states == KeyState::Ctrl_Alt && sym == FcitxKey_period) {
        if (!begin(ic)) return false;
    } else if (current_ && current_->ic.get() == ic && !states && sym == FcitxKey_Escape) {
        cancel();
    } else {
        const int index = Key(sym, states).digitSelection();
        if (!current_ || current_->ic.get() != ic || index < 0 ||
            static_cast<size_t>(index) >= options_.size()) {
            cancel();
            return false;
        }
        choose(ic, current_->request.token, index);
    }
    event.filterAndAccept();
    return true;
}

} // namespace suzu::fcitx5
