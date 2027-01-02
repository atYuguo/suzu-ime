// 输入事件流（移植自原 Lua 测试 input_log_test，含 tools/input_log.py 的重放检查）与正反问句（ab_question_test.lua）
#include "test_util.h"

#include <cstdlib>

#include "fakes.h"
#include "logic/ab_question.h"
#include "logic/clock.h"
#include "logic/files.h"
#include "logic/rerank_processor.h"

using namespace suzu::logic;

TCASE("input_log") {
    auto d = t::fresh_dir("inputlog");
    t::FakeBackend ai;
    t::FakeHost host;
    host.ud = d.string();
    host.history = {{"旧", "phrase"}};
    host.opts["ai_rerank"] = false;
    RerankProcessor::reset_globals();
    shared().pairs.reset_all();
    {
        SessionState st;
        RerankProcessor p(host, st, &ai);
        p.init();
        p.process_key({"BackSpace", false, false, false, 0xff08});
        CHECK(!file_exists((d / "input_log.jsonl").string()));
    }
    t::spit(d / "input_log.enabled", "");
    SessionState st;
    RerankProcessor p(host, st, &ai);
    p.init();
    auto key = [&](const std::string & repr, const std::string & input = "") {
        host.in = input;
        p.process_key({repr, false, false, false, repr.size() == 1 ? repr[0] : 0xff00});
    };
    auto select = [&](const std::string & input, const std::string & text, int idx = 1) {
        host.in = input;
        SelectQuery q;
        Cand c;
        c.text = text;
        c.type = "phrase";
        c.end = input.size();
        q.cand = c;
        q.input = input;
        q.selected_index = idx - 1;
        p.on_select(q);
    };
    auto commit = [&](const std::string & text, const std::string & ty = "phrase") {
        host.history.push_back({text, ty});
        if (host.history.size() > 20) host.history.erase(host.history.begin());
        host.in = "";
        p.on_commit();
    };
    auto whole = [&](const std::string & input, const std::string & text,
                     std::vector<std::pair<std::string, int>> f) {
        auto info = std::make_shared<SelectInfo>();
        info->input = input;
        for (auto & [k, v] : f) { info->f[k] = v; info->o[k] = v; info->f_order.push_back(k); }
        info->ft = info->of = f[0].first;
        info->t = now_sec();
        st.select_info = info;
        commit(text);
        SelectQuery q;
        q.input = "";
        q.last_commit = host.history.back();
        p.on_select(q);
    };
    select("jingli", "经理", 1); commit("经理");
    key("BackSpace"); key("BackSpace");
    select("jingli", "精力", 2); commit("精力");
    select("hen", "很"); commit("很");
    select("hao", "好"); commit("好");
    commit("。", "punct");
    select("jintian", "今天"); commit("今天");
    key("BackSpace"); key("BackSpace");
    select("mingtian", "明天"); commit("明天");
    key("Left");
    key("BackSpace"); key("BackSpace"); key("BackSpace");
    select("ni", "你"); commit("你"); commit("。", "punct");
    host.opts["ascii_mode"] = true; key("a"); key("b"); host.opts["ascii_mode"] = false;
    key("Control+v");
    whole("jingli", "经理", {{"经理", 1}, {"精力", 2}});
    key("BackSpace"); key("BackSpace");
    whole("jingli", "精力", {{"经理", 1}, {"精力", 2}});
    whole("hao", "好", {{"好", 1}});
    commit("。", "punct");
    select("mingtianqu", "明天"); whole("mingtianqu", "明天去", {{"去", 1}});
    commit("。", "punct");
    key("BackSpace", "jin");
    select("jingli", "精力"); select("guolai", "过来"); commit("精力过来"); commit("。", "punct");
    select("iphone", "iPhone"); commit("iPhone"); commit("12345", "raw");

    // 升级遗留的标志文件也不能让模拟按键、选词、退格、上下文写入磁盘。
    p.fini();
    CHECK(!file_exists((d / "input_log.jsonl").string()));
    CHECK(!file_exists((d / "input_log.parts").string()));
}

TCASE("ab_question") {
    t::FakeHost host;
    auto word = [](const char * text, const char * type, double q = 0) {
        Cand c;
        c.text = text;
        c.type = type;
        c.quality = q;
        return c;
    };
    auto set = [&](const std::string & input, std::vector<Cand> l) {
        for (auto & c : l) c.end = input.size();
        host.tails[input] = l;
    };
    set("jiemeijiejue", {word("姐妹解决", "sentence", 0)});
    set("jiejue", {word("孑孓", "phrase"), word("戒绝", "phrase"), word("解决", "phrase"), word("借据", "phrase")});
    set("jiej", {word("解决", "phrase")});
    set("youmeiyouhua", {word("有没有花", "sentence", 0)});
    set("youhua", {word("油画", "phrase"), word("优化", "phrase")});
    set("bugoutong", {word("不苟同", "phrase", 1)});
    set("goutong", {word("沟通", "phrase"), word("苟同", "phrase")});
    host.reverse = {{"解", "jie xie"}, {"决", "jue"}, {"借", "jie"}, {"据", "ju"}, {"孑", "jie"}, {"孓", "jue"},
                    {"戒", "jie"}, {"绝", "jue"}, {"油", "you"}, {"画", "hua"}, {"优", "you"}, {"化", "hua"},
                    {"沟", "gou"}, {"苟", "gou"}, {"通", "tong"}, {"同", "tong"}};
    host.cfg.v["translator/dictionary"] = "rime_ice";
    auto run = [&](const std::string & input, std::map<std::string, std::string> opts, const std::string & id = "rime_ice") {
        host.sid = id;
        host.cfg.v.erase("ab_question/enabled");
        host.cfg.v.erase("ab_question/negated_word");
        for (auto & [k, v] : opts) host.cfg.v[k] = v;
        host.queries = 0;
        AbQuestion q(host);
        q.init();
        return q.translate(input, 2, 2 + input.size());
    };
    auto out = run("jiemeijiejue", {});
    CHECK(out.size() == 1 && out[0].text == "解没解决");
    CHECK(out.size() == 1 && out[0].quality < 0 && out[0].start == 2 && out[0].end == 14 && host.queries == 2);
    CHECK(run("jiemeijiej", {}).empty());
    CHECK(run("jiemeijiejue", {{"ab_question/enabled", "false"}}).empty());
    CHECK(run("jiemeijiejue", {}, "double_pinyin_flypy").empty());
    // 设置页切到双拼后，rime_ice 方案编译进 suzu_shuangpin/compiled 标记：同样不做
    host.cfg.lists["suzu_shuangpin/compiled"] = {"flypy"};
    CHECK(run("jiemeijiejue", {}).empty());
    host.cfg.lists.erase("suzu_shuangpin/compiled");
    out = run("youmeiyouhua", {});
    CHECK(out.size() == 1 && out[0].text == "优没优化");
    out = run("bugoutong", {});
    CHECK(out.empty() && host.queries == 0);
    out = run("bugoutong", {{"ab_question/negated_word", "true"}});
    CHECK(out.size() == 1 && out[0].text == "不沟通" && out[0].quality < 1);
}
