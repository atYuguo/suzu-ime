// 处理器：选词统计、训练语料、纠错记忆、清上文、整段上屏补全（逐条移植自原 Lua 测试 select_stats_test）
#include "test_util.h"

#include "fakes.h"
#include "logic/clock.h"
#include "logic/files.h"
#include "logic/rerank_processor.h"

using namespace suzu::logic;

namespace {
std::vector<std::string> lines_of(const t::fs::path & p) {
    std::vector<std::string> l;
    read_lines(p.string(), l);
    return l;
}
SelectQuery pick(const std::string & text, int idx, const std::string & input) {
    SelectQuery q;
    Cand c;
    c.text = text;
    c.type = "phrase";
    c.end = input.size();
    q.cand = c;
    q.input = input;
    q.selected_index = idx;
    return q;
}
std::shared_ptr<SelectInfo> info_of(const std::string & input, std::vector<std::pair<std::string, int>> o,
                                    std::vector<std::pair<std::string, int>> f, int n, const std::string & s1) {
    auto i = std::make_shared<SelectInfo>();
    i->input = input;
    for (auto & [k, v] : o) i->o[k] = v;
    for (auto & [k, v] : f) { i->f[k] = v; i->f_order.push_back(k); }
    i->n = n;
    i->s1 = s1;
    i->t = now_sec();
    return i;
}
}  // namespace

TCASE("legacy_diagnostics_disabled") {
    auto d = t::fresh_dir("stats");
    t::FakeBackend ai;
    t::FakeHost host;
    host.ud = d.string();
    host.in = "jingli";
    host.opts["ai_rerank"] = true;
    RerankProcessor::reset_globals();
    shared().pairs.reset_all();
    for (const auto * file : {"select_stats.enabled", "select_corpus.enabled", "input_log.enabled"})
        t::spit(d / file, "");
    SessionState st;
    RerankProcessor p(host, st, &ai);
    p.init();
    CHECK(!shared().select_stats_on);
    st.select_info = info_of("jingli", {{"经理", 1}}, {{"经理", 1}, {"精力", 2}}, 2, "miss");
    p.on_select(pick("精力", 1, "jingli"));
    p.on_commit();
    p.fini();
    for (const auto * file : {"select_stats.tsv", "select_corpus.tsv", "select_replay.jsonl", "input_log.jsonl"})
        CHECK(!file_exists((d / file).string()));
}

TCASE("ctx_reset_and_history") {
    auto d = t::fresh_dir("ctxreset");
    t::FakeBackend ai;
    t::FakeHost host;
    host.ud = d.string();
    host.opts["ai_rerank"] = true;
    RerankProcessor::reset_globals();
    shared().pairs.reset_all();
    SessionState st;
    RerankProcessor p(host, st, &ai);
    host.on_option = [&](const std::string & n) { p.on_option(n); };
    p.init();
    shared().pairs.record("明天", now_sec());
    CHECK(shared().pairs.prev().value_or("") == "明天");
    host.opts["ai_ctx_reset"] = true;
    p.on_option("ai_ctx_reset");
    CHECK(!shared().pairs.prev());
    CHECK(!host.opts["ai_ctx_reset"]);

    // 上屏历史 → 上文；编辑键清空并拒绝按键
    host.history = {{"今天", "phrase"}, {"天气", "phrase"}};
    host.in = "h";
    p.process_key({"h", false, false, false, 'h'});
    CHECK_EQ(st.history.size(), 2u);
    CHECK(!ai.prepared.empty() && ai.prepared.back() == "今天天气");
    host.in = "";
    CHECK(p.process_key({"BackSpace", false, false, false, 0xff08}) == KeyResult::Rejected);
    CHECK(st.history.empty());
    CHECK(ai.prepared.back().empty());
    // 编辑后的旧记录永久忽略，只认之后新增的上屏
    host.history.push_back({"很好", "phrase"});
    host.in = "w";
    p.process_key({"w", false, false, false, 'w'});
    CHECK(st.history.size() == 1 && st.history[0] == "很好");
    CHECK(shared().freq.eff("很好") > 0.9);
}

TCASE("restricted_editor_learning") {
    auto d = t::fresh_dir("restricted_editor");
    t::spit(d / "select_corpus.enabled", "");
    t::FakeBackend ai;
    t::FakeHost host;
    host.ud = d.string();
    host.opts["ai_rerank"] = true;
    RerankProcessor::reset_globals();
    shared().pairs.reset_all();
    shared().freq.clear();
    SessionState st;
    RerankProcessor p(host, st, &ai);
    host.on_option = [&](const std::string & n) { p.on_option(n); };
    p.init();
    RecentWords rw;
    rw.init((d / "recent_words.tsv").string(), {}, &shared().pairs);
    auto commit = [&](const std::string & text) {
        host.history.push_back({text, "phrase"});
        p.on_commit();
        rw.on_commit(host.history.back(), host.get_option("suzu_pairs_off"), host.get_option("suzu_recent_off"),
                     host.get_option("ai_no_log"));
    };
    auto backspace = [&] {
        p.process_key({"BackSpace", false, false, false, 0xff08});
    };
    const auto snapshot = [&] {
        return std::vector<std::string>{t::slurp(d / "recent_words.tsv"), t::slurp(d / "recent_pairs.tsv"),
                                        t::slurp(d / "recent_choices.tsv")};
    };
    commit("昨天");
    p.on_select(pick("校医", 1, "xiaoyi"));
    commit("校医");
    const auto before = snapshot();
    for (const auto & file : before) CHECK(!file.empty());

    // Android startInput 先设置 ai_no_log，再通知清上文。受限框里即使同词退格也不能改写先前的记录。
    host.set_option("ai_no_log", true);
    CHECK(!shared().pairs.prev());
    host.set_option("ai_ctx_reset", true);
    backspace();
    commit("口令");
    CHECK(!shared().pairs.prev());
    p.process_key({"x", false, false, false, 'x'});
    CHECK_EQ(shared().freq.eff("口令"), 0.0);
    p.on_select(pick("校医", 1, "xiaoyi"));
    commit("校医");
    backspace();
    CHECK(snapshot() == before);

    commit("隐私");
    CHECK(!shared().pairs.prev());
    host.set_option("ai_no_log", false);
    host.set_option("ai_ctx_reset", true);
    backspace();
    CHECK(snapshot() == before);
    commit("明天");
    CHECK_EQ(lines_of(d / "recent_pairs.tsv").size(), 1u);
    p.on_select(pick("天气", 1, "tianqi"));
    commit("天气");
    CHECK_EQ(lines_of(d / "recent_words.tsv").size(), 4u);
    CHECK(shared().pairs.eff("明天", "天气") > 0.9);
    CHECK(shared().pairs.choice_eff("明天", "tianqi", "天气") > 1.9);

    // 独立开关与临时禁学互不覆盖。切回后首词没有前词，同词退格不能撤销上个输入框的选择。
    host.set_option("suzu_pairs_off", true);
    host.set_option("suzu_recent_off", true);
    host.set_option("ai_no_log", true);
    host.set_option("ai_no_log", false);
    commit("天气");
    p.process_key({"BackSpace", false, false, false, 0xff08});
    CHECK(shared().pairs.choice_eff("明天", "tianqi", "天气") > 1.9);
    commit("明天");
    commit("晴天");
    CHECK_EQ(lines_of(d / "recent_words.tsv").size(), 4u);
    CHECK_EQ(shared().pairs.eff("明天", "晴天"), 0.0);
}

TCASE("revise_selection") {
    // 选词时记下的选择与训练语料交给会话，撤回时退回选择，语料标上“被修改”
    auto d = t::fresh_dir("bsundo");
    t::spit(d / "select_corpus.enabled", "");
    t::FakeBackend ai;
    t::FakeHost host;
    host.ud = d.string();
    host.opts["ai_rerank"] = true;
    RerankProcessor::reset_globals();
    shared().pairs.reset_all();
    SessionState st;
    RerankProcessor p(host, st, &ai);
    p.init();
    CHECK_EQ(p.undo_seconds(), 10);
    shared().pairs.record("昨天");
    host.history.push_back({"昨天", "phrase"});
    host.in = "xiaoyi";
    auto i = info_of("xiaoyi", {}, {{"校医", 2}}, 3, "hit");
    i->ft = i->of = "小姨";
    st.select_info = i;
    p.on_select(pick("校医", 1, "xiaoyi"));
    host.in = "";
    const auto l = p.take_learned();
    CHECK(l.selection.choice && !p.take_learned().selection.choice);
    CHECK(shared().pairs.choice_eff("昨天", "xiaoyi", "校医") > 1.9);
    p.process_key({"BackSpace", false, false, false, 0xff08});   // 处理器自己不判断撤回
    CHECK(shared().pairs.choice_eff("昨天", "xiaoyi", "校医") > 1.9);
    p.revise(l);
    CHECK_EQ(shared().pairs.choice_eff("昨天", "xiaoyi", "校医"), 0.0);
    CHECK(!file_exists((d / "select_corpus.tsv").string()));
    host.cfg.v["recent_boost_filter/undo_seconds"] = "0";
    CHECK_EQ(p.undo_seconds(), 0);
    shared().pairs.reset_all();
}
