// 模糊音判定、重排和跨页显示上限。
#include "test_util.h"

#include "fakes.h"
#include "logic/rerank_filter.h"

using namespace suzu::logic;

namespace {

Cand word(const char * text, const char * reading, const char * type = "phrase", size_t end = 8) {
    Cand c;
    c.text = text;
    c.type = type;
    c.comment = reading;
    c.end = end;
    return c;
}

std::vector<std::string> menu(RerankFilter & filter, const std::vector<Cand> & words) {
    size_t i = 0;
    auto head = filter.begin([&]() -> std::optional<Cand> {
        if (i == words.size()) return std::nullopt;
        Cand c = words[i];
        c.src = static_cast<int>(i++);
        return c;
    });
    std::vector<std::string> out;
    for (const auto & c : head) {
        CHECK(c.src >= 0 && words.at(c.src).text == c.text);
        out.push_back(c.text);
    }
    for (; i < words.size(); ++i) if (filter.keep_tail(words[i])) out.push_back(words[i].text);
    return out;
}

std::vector<Cand> ranked(bool lattice, int limit, bool native, const std::string & input) {
    t::FakeHost host;
    host.ud = "/nonexistent/suzu-fuzzy-rerank";
    host.sid = "fuzzy_" + std::to_string(limit);
    host.cfg.v["translator/dictionary"] = "suzu";
    host.cfg.v["llm_rerank/max_candidates"] = std::to_string(limit);
    host.cfg.v["llm_rerank/lattice_min_chars"] = "2";
    host.in = input;
    host.opts["ai_rerank"] = true;
    host.reverse = {{"黄", "huang"}, {"色", "se"}};
    t::FakeBackend ai;
    ai.score_of = [](const std::string &) -> std::optional<double> { return -3.0; };
    // 过滤层直接注入补入结果，不要求真实生成器支持全拼。
    if (lattice) ai.lat = std::vector<PathScore>{{"黄色", -3.0}};
    else ai.gen = std::vector<GenWord>{{"黄色", -3.0, 1}};

    shared().filter_cache.reset();
    shared().cand_cap.reset();
    SessionState st;
    st.history = {"昨天就让他们把"};
    st.rank_hints.valid = true;
    st.rank_hints.input = input;
    st.rank_hints.rec["黄色"] = 1;
    RerankFilter filter(host, st, &ai);
    const char * words[] = {"簧舌", "荒蛇", "黄色"};
    int i = 0;
    return filter.begin([&]() -> std::optional<Cand> {
        if (i >= (native ? 3 : 2)) return std::nullopt;
        Cand c;
        c.src = i;
        c.type = "phrase";
        c.end = input.size();
        c.text = words[i++];
        c.comment = c.text == "黄色" ? "huang se" : "huang she";
        return c;
    });
}

}  // namespace

TCASE("jiangzhi 的准确词进入打分窗口，模糊词组与整句跨页合计只留两条") {
    t::FakeHost host;
    host.sid = "fuzzy_jiangzhi";
    host.in = "jiangzhi";
    host.cfg.v["llm_rerank/max_candidates"] = "5";
    host.cfg.v["llm_rerank/scan_limit"] = "7";
    host.reverse = {{"降", "xiang jiang"}, {"至", "zhi"}, {"纸", "zhi"}, {"剪", "jian"}};
    SessionState st;
    RerankFilter filter(host, st, nullptr);
    const std::vector<Cand> words = {
        word("简直", "［jiǎn zhí］"), word("兼职", "jian zhi", "user_phrase"), word("酱紫", "jiang zi"),
        word("减脂", "jian zhi"), word("酱汁", "jiàng zhī"), word("降至", ""), word("将至", "jiang zhi"),
        word("剪纸", ""), word("尖子", "jian zi", "sentence"), word("僵直", "jiang zhi", "sentence"),
        word("将", "jiang", "phrase", 5), word("见", "jian", "phrase", 5), word("生词", "")};
    const std::vector<std::string> expected = {"酱汁", "降至", "将至", "简直", "兼职", "僵直", "将", "见", "生词"};
    CHECK(menu(filter, words) == expected);
    CHECK(st.select_info && st.select_info->ft == "酱汁" && st.select_info->of == "简直");
    CHECK(st.select_info && !st.select_info->f.count("酱紫"));
    // 同一个过滤器下一轮重新计数，前段未用完的名额可留到翻页。
    auto again = menu(filter, {word("酱汁", "jiang zhi"), word("简直", "jian zhi", "sentence")});
    CHECK(again.size() == 2);
    CHECK(filter.keep_tail(word("兼职", "jian zhi", "user_phrase")));
    CHECK(!filter.keep_tail(word("剪纸", "", "sentence")));
    CHECK(!filter.keep_tail(word("簡直", "jian zhi", "simplified")));
    CHECK(filter.keep_tail(word("醬汁", "jiang zhi", "simplified")));
    CHECK(filter.keep_tail(word("姜汁", "jiang zhi", "sentence")));
}

TCASE("模糊音限量与扣分独立，保留置顶、映射与分段输入") {
    t::FakeHost host;
    host.in = "wojiangzhi";
    host.cfg.v["llm_rerank/unified/fp"] = "0";
    host.cfg.v["llm_rerank/sentence_keep"] = "1";
    Cand pin = word("减脂", "jian zhi");
    pin.pinned = true;
    std::vector<Cand> words = {pin, word("兼职", "jian zhi", "user_phrase"), word("简直", "jian zhi", "sentence"),
                               word("酱汁", "jiang zhi", "sentence"), word("剑指", "jian zhi", "emoji_custom_head"),
                               word("姜汁", "jiang zhi")};
    for (auto & c : words) { c.start = 2; c.end = host.in.size(); }
    for (int keep : {1, 0}) {
        host.sid = "fuzzy_keep_" + std::to_string(keep);
        host.cfg.v["llm_rerank/fuzzy_keep"] = std::to_string(keep);
        SessionState st;
        RerankFilter filter(host, st, nullptr);
        // 被丢弃的模糊句不占整句名额。设为 0 时只应用原有的整句上限。
        const std::vector<std::string> expected = {"减脂", "剑指", "兼职", keep ? "酱汁" : "简直", "姜汁"};
        CHECK(menu(filter, words) == expected);
    }
}

TCASE("前后鼻音双向区分，简拼、未完成音节与多音字仍能匹配") {
    t::FakeHost host;
    host.sid = "fuzzy_reading";
    host.reverse = {{"行", "xing hang"}, {"长", "chang zhang"}};
    SessionState st;
    RerankFilter filter(host, st, nullptr);
    CHECK(filter.is_fuzzy(word("酱汁", "jiang zhi", "phrase", 7), "jianzhi"));
    CHECK(filter.is_fuzzy(word("敬请", "jing qing", "phrase", 7), "jinqing"));
    CHECK(filter.is_fuzzy(word("成真", "cheng zhen", "phrase", 8), "chenzhen"));
    CHECK(!filter.is_fuzzy(word("酱汁", "jiang zhi", "phrase", 9), "jiang'zhi"));
    CHECK(!filter.is_fuzzy(word("酱汁", "jiang zhi", "phrase", 3), "jzh"));
    CHECK(!filter.is_fuzzy(word("使用", "shi yong", "phrase", 6), "shiyon"));
    CHECK(filter.is_fuzzy(word("虐待", "nüè dài", "phrase", 6), "luedai"));
    Cand bank = word("行长", "", "phrase", 9);
    CHECK(!filter.is_fuzzy(bank, "hangzhang"));
    bank.spelling = "hang zhang";
    CHECK(filter.is_fuzzy(bank, "xingchang"));
}

TCASE("按重排后的名次保留模糊词，首选加上模型标记后仍计入上限") {
    t::FakeHost host;
    host.sid = "fuzzy_scored";
    host.in = "jiangzhi";
    host.opts["ai_rerank"] = true;
    host.cfg.v["llm_rerank/fuzzy_keep"] = "1";
    t::FakeBackend ai;
    ai.score_of = [](const std::string & s) { return s == "兼职" ? -1.0 : -12.0; };
    SessionState st;
    st.history = {"想找一份"};
    RerankFilter filter(host, st, &ai);
    auto result = menu(filter, {word("酱汁", "jiang zhi"), word("简直", "jian zhi"), word("兼职", "jian zhi")});
    CHECK(result == std::vector<std::string>({"兼职", "酱汁"}));
}

TCASE("双拼和九键按实际按键判断，保留所有匹配的读音") {
    for (bool t9 : {false, true}) {
        t::FakeHost host;
        host.sid = t9 ? "fuzzy_t9" : "fuzzy_sp";
        host.in = t9 ? "64426" : "nihc";
        if (t9) host.cfg.lists["suzu_t9/compiled"] = {"t9"};
        else host.cfg.lists["suzu_shuangpin/compiled"] = {"flypy"};
        host.cfg.v["llm_rerank/fuzzy_keep"] = "1";
        SessionState st;
        RerankFilter filter(host, st, nullptr);
        const auto end = host.in.size();
        auto result = menu(filter, {word("李好", "li hao", "phrase", end), word("利好", "li hao", "phrase", end),
                                    word("你好", "ni hao", "phrase", end), word("拟好", "ni hao", "phrase", end)});
        CHECK(result == std::vector<std::string>({"你好", "拟好", "李好"}));
    }
}

TCASE("fuzzy_recalled_native") {
    for (bool lattice : {false, true}) {
        // 原生第 3 位在上限内和靠补入时都应扣分，保留来源且不重复。
        for (int limit : {10, 2}) {
            auto fuzzy = ranked(lattice, limit, true, "huangshe");
            CHECK(fuzzy.size() == 3 && fuzzy.front().text == "簧舌" && fuzzy.back().text == "黄色" &&
                  fuzzy.back().src == 2);
        }
        auto exact = ranked(lattice, 2, true, "huangse");
        CHECK(exact.size() == 3 && exact.front().text == "黄色" && exact.front().src == 2);
        // 纯生成词仍按原规则处理，即使反查字典能给出不同读音。
        auto generated = ranked(lattice, 2, false, "huangshe");
        CHECK(generated.size() == 3 && generated.front().text == "黄色" && generated.front().src < 0);
    }
}
