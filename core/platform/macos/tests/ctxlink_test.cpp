// 在同一翻译单元同步驱动一次采样和缓存读取，用合成 AX 控件验证是否请求了正文。
// 测试中所有跨进程查询和授权检查都由下方替身接管。
#include "../ctxlink_mac.cpp"
#include "logic/tests/test_util.h"

namespace {
CFTypeRef role, subrole, protection;
AXError metadata_status = kAXErrorSuccess, range_status = kAXErrorSuccess;
bool secure = false, switch_on_read = false, secure_after_selection = false;
pid_t focus = 100;
int range_reads = 0, unexpected_reads = 0;
}

Boolean IsSecureEventInputEnabled() { return secure; }
Boolean AXIsProcessTrustedWithOptions(CFDictionaryRef) { return true; }
AXError AXUIElementSetMessagingTimeout(AXUIElementRef, float) { return kAXErrorSuccess; }

AXError AXUIElementCopyAttributeValue(AXUIElementRef, CFStringRef key, CFTypeRef * out) {
    if (CFEqual(key, kAXFocusedUIElementAttribute)) {
        *out = AXUIElementCreateApplication(focus);
    } else if (CFEqual(key, kAXSelectedTextRangeAttribute)) {
        if (secure_after_selection) secure = true;
        CFRange selection{80, 0};
        *out = AXValueCreate(kAXValueTypeCFRange, &selection);
    } else {
        ++unexpected_reads;
        return kAXErrorAttributeUnsupported;
    }
    return kAXErrorSuccess;
}

AXError AXUIElementCopyMultipleAttributeValues(AXUIElementRef, CFArrayRef names, AXCopyMultipleAttributeOptions,
                                              CFArrayRef * out) {
    if (metadata_status != kAXErrorSuccess) return metadata_status;
    CHECK_EQ(CFArrayGetCount(names), 3);
    CHECK(CFEqual(CFArrayGetValueAtIndex(names, 0), kAXRoleAttribute));
    CHECK(CFEqual(CFArrayGetValueAtIndex(names, 1), kAXSubroleAttribute));
    CHECK(CFEqual(CFArrayGetValueAtIndex(names, 2), CFSTR("AXContainsProtectedContent")));
    const void * values[] = {role, subrole, protection};
    *out = CFArrayCreate(nullptr, values, 3, &kCFTypeArrayCallBacks);
    return kAXErrorSuccess;
}

AXError AXUIElementCopyParameterizedAttributeValue(AXUIElementRef, CFStringRef key, CFTypeRef request, CFTypeRef * out) {
    ++range_reads;
    CHECK(CFEqual(key, kAXStringForRangeParameterizedAttribute));
    CFRange range{};
    CHECK(AXValueGetValue(static_cast<AXValueRef>(request), kAXValueTypeCFRange, &range));
    CHECK(range.location == 20 && range.length == 60);
    if (range_status != kAXErrorSuccess) return range_status;
    *out = CFRetain(CFSTR("已有文档文字"));
    if (switch_on_read) ++focus;
    return kAXErrorSuccess;
}

TCASE("squirrel_context_privacy") {
    using namespace suzu::ctxlink;
    AXError missing = kAXErrorAttributeUnsupported, failure = kAXErrorCannotComplete;
    auto absent = AXValueCreate(kAXValueTypeAXError, &missing);
    auto failed = AXValueCreate(kAXValueTypeAXError, &failure);
    role = kAXTextAreaRole;
    subrole = protection = absent;
    snap = read_once();
    CHECK_EQ(snap.text, std::string("已有文档文字"));
    snap_at = now_ms();
    std::string text;
    const char * source = nullptr;
    CHECK(pick(text, source) && text == snap.text);
    ++focus;
    CHECK(!pick(text, source) && !snap.field);

    auto expect_no_read = [] {
        const int before = range_reads;
        CHECK(!read_once().field && range_reads == before);
    };
    secure = true;
    expect_no_read();
    secure = false;
    metadata_status = kAXErrorCannotComplete;
    expect_no_read();
    metadata_status = kAXErrorSuccess;
    subrole = failed;
    expect_no_read();
    subrole = kCFBooleanTrue;  // 属性类型错误
    expect_no_read();
    subrole = kCFNull;
    protection = kCFBooleanTrue;
    expect_no_read();
    protection = failed;
    expect_no_read();
    protection = kCFBooleanFalse;
    role = kAXTextFieldRole;
    expect_no_read();  // 单行框缺少子角色
    subrole = kAXSecureTextFieldSubrole;
    expect_no_read();
    subrole = kAXSearchFieldSubrole;
    CHECK(read_once().field);
    secure_after_selection = true;
    expect_no_read();
    secure_after_selection = secure = false;
    range_status = kAXErrorAttributeUnsupported;
    CHECK(!read_once().field);
    CHECK_EQ(unexpected_reads, 0);
    range_status = kAXErrorSuccess;
    switch_on_read = true;
    CHECK(!read_once().field);
    CFRelease(absent);
    CFRelease(failed);
}
