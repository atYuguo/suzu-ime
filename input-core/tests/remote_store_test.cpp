// 远端存储接口的通用测试（ime-303）。正式的 WebDAV 适配器要全部通过，再逐个放进毛病，核对测试抓得到。
// 新写的适配器在 main 里照“WebDAV”那几行接上。
#include <cstdio>
#include <string>

#include "remote/buggy_dav.h"
#include "remote/store_checks.h"
#include "sync/remote/probe.h"
#include "sync/remote/webdav.h"

using namespace suzu::input::sync::remote;
using namespace suzu::input::sync::remote::testing;

namespace {

// 仅检查列目录能力，不能发送写入或删除请求。
int check_probe() {
    int failed = 0;
    const auto want = [&](bool ok, const char * what) {
        if (!ok) std::fprintf(stderr, "FAIL [保存前检查] %s\n", what), failed++;
    };
    for (auto fault : {Fault::WrongPassword, Fault::NotDav}) {
        FakeDav dav;
        dav.exists = true;
        dav.fault = fault;
        const Probe p = probe(*open_webdav(dav.http()), "unused");
        want(!p.ok() && p.failure.error == (fault == Fault::WrongPassword ? Error::Auth : Error::BadAddress), "列目录失败时给出错误");
    }
    FakeDav dav;
    int calls = 0;
    const Http real = dav.http();
    auto store = open_webdav([&](const HttpRequest & r) {
        ++calls;
        want(r.method == "PROPFIND" && r.body.find("unused") == std::string::npos, "连接检查必须只读");
        return real(r);
    });
    want(probe(*store, "unused").ok() && !dav.exists && calls == 1, "空目录不创建测试文件");
    dav.exists = true;
    dav.files["0123456789abcdef-0000000000000001.szsync"] = {"x", 1};
    dav.files["fedcba9876543210.moved"] = {"x", 1};
    const Probe found = probe(*store, "unused");
    want(found.ok() && found.spaces == std::vector<std::string>{"0123456789abcdef"}, "认出已有的同步");
    want(probe(*store, "unused", [] { return true; }).failure.error == Error::Cancelled && calls == 2, "取消后不再请求");
    return failed;
}

}  // namespace

int main() {
    int failed = check_probe();
    const auto report = [&](const char * who, const std::vector<std::string> & problems) {
        for (const auto & p : problems) std::fprintf(stderr, "FAIL [%s] %s\n", who, p.c_str());
        failed += static_cast<int>(problems.size());
    };
    report("WebDAV", check_store([](Http h) { return open_webdav(std::move(h)); }));
    report("WebDAV", check_dav_listings([](Http h) { return open_webdav(std::move(h)); }));

    // 嵌套再深也只是报错
    std::string deep;
    for (int i = 0; i < 200000; i++) deep += "<a>";
    std::vector<Entry> list;
    if (open_webdav([&](const HttpRequest &) { return HttpResponse{207, Error::None, {}, deep}; })->list(&list).error != Error::BadAddress) {
        std::fprintf(stderr, "FAIL 嵌套过深没有拒绝\n");
        failed++;
    }

    // 每种毛病都要被与它对应的那一项抓到，而不是碰巧别处失败
    struct Case { Bug bug; const char * caught_by; };
    for (const Case & c : {Case{Bug::IgnoresPartial, "207 有一项失败"}, {Bug::FixedPrefix, "按命名空间解析"}, {Bug::NoDirectoryFlag, "directory 标记"},
                           {Bug::LeaksBody, "detail 里没有"}, {Bug::TrustsHref, "越界的 href"}, {Bug::NoMkcol, "目录不存在时先建好再写"},
                           {Bug::RemoveMissing, "再删一次也成功"}, {Bug::ConstantVersion, "版本标识要么变化"}, {Bug::MissingIsEmpty, "读不存在的文件"},
                           {Bug::HidesPutError, "写入后返回 500：照实"}, {Bug::Retries, "不重试"}, {Bug::ListsSelf, "不含目录自身"},
                           {Bug::TextBody, "任意字节"}, {Bug::NeedsLoginHeader, "不说登录方式"}, {Bug::OnlyConflict, "PUT 返回 404"},
                           {Bug::ExactPrefix, "没有末尾的斜杠"}}) {
        bool caught = false;
        for (const auto & p : check_store([&](Http h) { return open_buggy(std::move(h), c.bug); })) caught = caught || p.find(c.caught_by) != std::string::npos;
        if (!caught) {
            std::fprintf(stderr, "FAIL 通用测试没有抓到：%s\n", c.caught_by);
            failed++;
        }
    }
    std::printf("remote_store_test: %d failed\n", failed);
    return failed ? 1 : 0;
}
