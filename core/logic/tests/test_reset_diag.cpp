// 过期上下文及派生缓存必须被丢弃，不能通过重置诊断留下副本。
#include "test_util.h"

#include <sstream>
#include <vector>

#include "fakes.h"
#include "logic/files.h"
#include "logic/rerank_processor.h"

using namespace suzu::logic;

TCASE("reset_diag") {
    auto d = t::fresh_dir("resetdiag");
    t::FakeBackend ai;
    t::FakeHost host;
    host.ud = d.string();
    host.opts["ai_rerank"] = true;
    RerankProcessor::reset_globals();
    shared().pairs.reset_all();
    t::spit(d / "input_log.enabled", "");
    SessionState st;
    RerankProcessor p(host, st, &ai);
    host.on_option = [&](const std::string & n) { p.on_option(n); };
    p.init();
    st.history = {"今天", "天气"};
    st.hist_trust = CtxTrust::Valid;
    st.typo_key = st.last_prep_ctx = "测试";
    st.app_last_prep = "上文";
    shared().filter_cache.emplace();
    shared().filter_cache->key = "上文";
    st.select_info = std::make_shared<SelectInfo>();
    host.set_option("ai_ctx_reset", true);
    host.set_option("ai_ctx_reset", true);   // 紧接着再清一次：已经空了
    CHECK(st.history.empty() && st.prev_hist.empty() && st.last_prep_ctx.empty());
    CHECK(st.typo_key.empty() && !st.app_last_prep && !shared().filter_cache && !st.select_info);
    CHECK(!file_exists((d / "input_log.jsonl").string()));
}
