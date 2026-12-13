// macOS 的光标上文旁路：经辅助功能接口（AXUIElement）读前台应用里焦点输入框光标前的文字。
// 需要用户在“系统设置 → 隐私与安全性 → 辅助功能”里给鼠须管授权；没授权时不读，Lua 回落到上屏历史。
//
// 做法（与 Windows 版同一思路，简化）：
//   1. 后台按范围取字；使用快照前在输入线程核对焦点与控件类型，AX 查询有短超时。
//   2. 上屏（kick）、编辑键（edit_reset）之后延迟约 50 ms 再读，等应用先处理完；edit_reset 先让旧快照作废。
//   3. 快照只在 1.5 秒内有效；pick 发现快照超过 0.2 秒就请后台线程补读，读到之前先用旧快照或回落历史。
//      停顿后的第一键因此没有上文，但一个字母的输入不触发模型（code_pattern 至少 2 个字母），
//      后续按键可以取到后台读取的上文。输入线程不请求正文。
//   4. 鼠须管开了 inline_preedit 时，打字中的拼音会显示在应用里，读到的文字末尾可能带着拼音：
//      去掉末尾连续的英文字母、撇号和空格（末尾真有英文单词时一并去掉，字符级模型本来也用不上英文）。
//   5. 安全输入、受保护控件和无法判定类型的控件不读。快照只保存在内存中。
#include "platform/ctxlink.h"

#include <ApplicationServices/ApplicationServices.h>
#include <Carbon/Carbon.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <thread>

namespace suzu::ctxlink {
namespace {

constexpr long kMaxChars = 60;          // 读光标前多少个 UTF-16 单元
constexpr long long kValidMs = 1500;    // 快照有效期
constexpr long long kRefreshMs = 200;   // 快照超过这个年龄，pick 就请后台线程补读
constexpr long long kSettleMs = 50;     // kick 与 edit_reset 之后等应用处理完再读
constexpr float kFocusTimeout = 0.01f;  // 输入线程核对焦点和类型
constexpr float kReadTimeout = 0.05f;   // 后台按范围读取文档
constexpr long long kTrustRecheckMs = 30000;

long long now_ms() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

using Element = std::shared_ptr<std::remove_pointer_t<AXUIElementRef>>;
struct Snapshot {
    Element field;
    std::string text;
};

std::mutex mu;
std::condition_variable cv;
Snapshot snap;
long long snap_at = 0;
bool want_read = false;        // 有读取请求
long long read_not_before = 0; // 请求的最早执行时间（kick、edit_reset 要等应用处理完）
unsigned epoch = 0;            // 作废计数：edit_reset、invalidate 各加 1，读的期间变了就丢弃这次结果
std::once_flag started;

bool trusted() {
    static std::atomic<long long> checked_at{-kTrustRecheckMs};
    static std::atomic<bool> ok{false};
    static std::atomic<bool> prompted{false};
    long long t = now_ms();
    if (ok.load()) return true;
    if (t - checked_at.load() < kTrustRecheckMs) return false;
    checked_at.store(t);
    bool prompt = !prompted.exchange(true);   // 只在第一次弹系统的授权提示
    const void * keys[] = {kAXTrustedCheckOptionPrompt};
    const void * vals[] = {prompt ? kCFBooleanTrue : kCFBooleanFalse};
    CFDictionaryRef opts = CFDictionaryCreate(nullptr, keys, vals, 1, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    bool r = AXIsProcessTrustedWithOptions(opts);
    CFRelease(opts);
    ok.store(r);
    return r;
}

std::string to_utf8(CFStringRef s) {
    if (!s) return {};
    CFIndex n = CFStringGetLength(s);
    CFIndex cap = CFStringGetMaximumSizeForEncoding(n, kCFStringEncodingUTF8) + 1;
    std::string out((size_t)cap, '\0');
    if (!CFStringGetCString(s, &out[0], cap, kCFStringEncodingUTF8)) return {};
    out.resize(strlen(out.c_str()));
    return out;
}

// 去掉末尾连续的英文字母、撇号与空白（inline_preedit 显示在应用里的拼音）
std::string strip_preedit(std::string t) {
    size_t n = t.size();
    while (n > 0) {
        unsigned char c = (unsigned char)t[n - 1];
        if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '\'' || c == ' ' || c == '\t') n--;
        else break;
    }
    t.resize(n);
    return t;
}

Element focused_element(float field_timeout) {
    AXUIElementRef system = AXUIElementCreateSystemWide();
    if (!system) return {};
    AXUIElementSetMessagingTimeout(system, kFocusTimeout);
    CFTypeRef value = nullptr;
    const AXError status = AXUIElementCopyAttributeValue(system, kAXFocusedUIElementAttribute, &value);
    CFRelease(system);
    if (status != kAXErrorSuccess || !value || CFGetTypeID(value) != AXUIElementGetTypeID()) {
        if (value) CFRelease(value);
        return {};
    }
    auto element = static_cast<AXUIElementRef>(value);
    AXUIElementSetMessagingTimeout(element, field_timeout);
    return Element(element, CFRelease);
}

// CopyMultipleAttributeValues 用 AXError 类型的 AXValue 表示某个属性不可用。
// 可选属性确实没有值与查询超时是两种情况；超时、错误类型和未知子角色一律跳过。
bool absent_attribute(CFTypeRef value) {
    if (value == kCFNull) return true;
    AXError error;
    return CFGetTypeID(value) == AXValueGetTypeID() &&
           AXValueGetValue(static_cast<AXValueRef>(value), kAXValueTypeAXError, &error) &&
           (error == kAXErrorAttributeUnsupported || error == kAXErrorNoValue);
}

bool readable_field(AXUIElementRef field) {
    const void * keys[] = {kAXRoleAttribute, kAXSubroleAttribute, CFSTR("AXContainsProtectedContent")};
    CFArrayRef names = CFArrayCreate(nullptr, keys, 3, &kCFTypeArrayCallBacks);
    CFArrayRef values = nullptr;
    const AXError status = AXUIElementCopyMultipleAttributeValues(field, names, 0, &values);
    CFRelease(names);
    bool allowed = false;
    if (status == kAXErrorSuccess && values && CFArrayGetCount(values) == 3) {
        const auto role = CFArrayGetValueAtIndex(values, 0);
        const auto subrole = CFArrayGetValueAtIndex(values, 1);
        const auto protected_content = CFArrayGetValueAtIndex(values, 2);
        // 标准文档编辑区 AXTextArea 本身已表明角色，通常没有子角色。
        // 单行 AXTextField 也用于密码，必须有明确的普通子角色。
        const bool clear = CFEqual(protected_content, kCFBooleanFalse);
        if (clear || absent_attribute(protected_content)) {
            const bool area = CFEqual(role, kAXTextAreaRole) && absent_attribute(subrole);
            const bool field_ok = CFEqual(role, kAXTextFieldRole) &&
                CFEqual(subrole, kAXSearchFieldSubrole);
            allowed = area || field_ok;
        }
    }
    if (values) CFRelease(values);
    return allowed;
}

bool same_readable_focus(const Element & field) {
    if (IsSecureEventInputEnabled()) return false;
    const auto current = focused_element(kFocusTimeout);
    return current && CFEqual(current.get(), field.get()) && readable_field(current.get()) &&
           !IsSecureEventInputEnabled();
}

Snapshot read_once() {
    if (IsSecureEventInputEnabled() || !trusted()) return {};
    auto field = focused_element(kReadTimeout);
    if (!field || !readable_field(field.get())) return {};

    CFTypeRef selection = nullptr;
    CFRange sel{};
    const AXError status = AXUIElementCopyAttributeValue(field.get(), kAXSelectedTextRangeAttribute, &selection);
    const bool has_caret = status == kAXErrorSuccess && selection && CFGetTypeID(selection) == AXValueGetTypeID() &&
        AXValueGetValue(static_cast<AXValueRef>(selection), kAXValueTypeCFRange, &sel) && sel.location > 0 && sel.length == 0;
    if (selection) CFRelease(selection);
    if (!has_caret || !same_readable_focus(field)) return {};

    const CFIndex length = std::min<CFIndex>(sel.location, kMaxChars);
    CFRange range{sel.location - length, length};
    AXValueRef request = AXValueCreate(kAXValueTypeCFRange, &range);
    if (!request) return {};
    CFTypeRef value = nullptr;
    const AXError result = AXUIElementCopyParameterizedAttributeValue(field.get(), kAXStringForRangeParameterizedAttribute,
                                                                       request, &value);
    CFRelease(request);
    Snapshot sample;
    if (result == kAXErrorSuccess && value && CFGetTypeID(value) == CFStringGetTypeID() &&
        CFStringGetLength(static_cast<CFStringRef>(value)) <= length && same_readable_focus(field)) {
        sample = {field, strip_preedit(to_utf8(static_cast<CFStringRef>(value)))};
    }
    if (value) CFRelease(value);
    return sample;
}

void worker() {
    std::unique_lock<std::mutex> lk(mu);
    for (;;) {
        cv.wait(lk, [] { return want_read; });
        long long wait = read_not_before - now_ms();
        if (wait > 0) {
            lk.unlock();
            std::this_thread::sleep_for(std::chrono::milliseconds(wait));
            lk.lock();
            if (read_not_before > now_ms()) continue;   // 等待期间又来了新的延迟请求
        }
        want_read = false;
        unsigned ep = epoch;
        lk.unlock();
        Snapshot sample = read_once();
        long long at = now_ms();
        lk.lock();
        if (want_read && read_not_before > at) continue;   // 读的期间有新的 kick 或 edit_reset，这次结果作废
        if (epoch != ep) continue;                          // 读的期间快照被作废（如英文模式直接打字），不发布旧文字
        snap = std::move(sample);
        snap_at = at;
    }
}

void request(long long delay_ms) {
    std::call_once(started, [] { std::thread(worker).detach(); });
    std::lock_guard<std::mutex> lk(mu);
    long long t = now_ms() + delay_ms;
    if (!want_read || t > read_not_before) read_not_before = t;
    want_read = true;
    cv.notify_one();
}

}  // namespace

bool pick(std::string & text, const char *& source) {
    if (IsSecureEventInputEnabled()) {
        invalidate();
        return false;
    }
    Snapshot candidate;
    bool refresh;
    unsigned generation;
    {
        std::lock_guard<std::mutex> lk(mu);
        const long long age = now_ms() - snap_at;
        refresh = !want_read && (!snap.field || age > kRefreshMs);
        if (age <= kValidMs) candidate = snap;
        generation = epoch;
    }
    if (refresh) request(0);
    if (!candidate.field || candidate.text.empty()) return false;
    const bool usable = same_readable_focus(candidate.field);
    std::lock_guard<std::mutex> lk(mu);
    if (generation != epoch || candidate.field != snap.field || now_ms() - snap_at > kValidMs) return false;
    if (!usable) {
        snap = {};
        ++epoch;
        return false;
    }
    text = candidate.text;
    source = "ax";
    return true;
}

void kick() { request(kSettleMs); }

void invalidate() {
    std::lock_guard<std::mutex> lk(mu);
    snap = {};
    epoch++;
}

void edit_reset() {
    invalidate();
    request(kSettleMs);
}

bool fg_changed() { return false; }
bool click_happened() { return false; }

}  // namespace suzu::ctxlink
