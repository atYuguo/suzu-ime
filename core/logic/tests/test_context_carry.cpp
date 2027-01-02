// 即使旧配置启用续接，也不保留或拼接另一输入框的上文。
#include "test_util.h"

#include "fakes.h"
#include "logic/rerank_filter.h"
#include "logic/rerank_processor.h"
#include "logic/utf8.h"

using namespace suzu::logic;

TCASE("context_carry_session") {
    auto d = t::fresh_dir("carry");
    t::FakeBackend ai;
    t::FakeHost host;
    host.ud = d.string();
    host.opts["ai_rerank"] = true;
    RerankProcessor::reset_globals();
    shared().pairs.reset_all();
    host.cfg.v["llm_rerank/context_carry"] = "1";
    SessionState st;
    RerankProcessor p(host, st, &ai);
    AppContext a(host, st, &ai);
    host.on_option = [&](const std::string & n) { p.on_option(n); a.on_option(n); };
    p.init();
    a.init();
    ai.host_ctx = "明天一起去看";
    host.ctext = "电影";
    a.on_commit();
    // 新的宿主上文替换旧快照。
    ai.host_ctx = "我";
    host.ctext = "觉得";
    a.on_commit();
    CHECK(!ai.prepared.empty() && ai.prepared.back() == "我觉得");
    ai.host_ctx = "我觉得";
    CHECK_EQ(session_context(host, st, &ai), std::string("我觉得"));
    CHECK_EQ(visible_context(host, st, &ai), std::string("我觉得"));
    // 另一个会话只能看到本输入框
    SessionState other;
    other.app_ctx = true;
    ai.host_ctx = "收到";
    CHECK_EQ(session_context(host, other, &ai), std::string("收到"));
    // 受限输入框：不用，也不记
    host.opts["ai_no_log"] = true;
    CHECK(session_context(host, st, &ai).empty());
    host.ctext = "密码";
    a.on_commit();
    host.opts["ai_no_log"] = false;
    CHECK_EQ(session_context(host, st, &ai), std::string("收到"));
    // 关掉 AI 就清掉
    host.set_option("ai_rerank", false);
    host.set_option("ai_rerank", true);
    CHECK_EQ(session_context(host, st, &ai), std::string("收到"));
}
