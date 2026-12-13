// Lua 5.4 ABI supplied by librime-lua. Only fixed, adjacent model assets are accepted.
#include <algorithm>
#include <chrono>
#include <cmath>
#include <atomic>
#include <dlfcn.h>
#include <lua.hpp>

#include "logic/rank_unified.h"
#include "logic/utf8.h"
#include "runtime/engine.h"

namespace {
// The worker must finish before Lua closes its shared libraries on redeploy.
// Keep one module per Lua state even when several Rime sessions use it.
std::atomic<unsigned> states{0};
int close_state(lua_State *) {
    if (--states == 0) suzu::shared_engine().shutdown();
    return 0;
}

constexpr int kLimit = 12;
constexpr int kContext = 24;
using namespace suzu::logic;

bool han(lua_State *L, int index, int limit, std::string &out) {
    if (lua_type(L, index) != LUA_TSTRING || lua_rawlen(L, index) > 3 * limit) return false;
    out.assign(lua_tostring(L, index), lua_rawlen(L, index));
    const int n = utf8_len(out);
    return n >= 0 && n <= limit && han_count(out) == n;
}

// Accept exact full pinyin only. Keep explicit syllable boundaries for the lattice.
// Return a 1-based permutation, optionally followed by one additional candidate.
int rank_candidates(lua_State *L) try {
    if (!lua_istable(L, 2) || lua_type(L, 3) != LUA_TSTRING) return 0;
    const auto n = lua_rawlen(L, 2);
    const auto len = lua_rawlen(L, 3);
    if (n < 1 || n > kLimit || len < 2 || len > 96) return 0;
    std::string input(lua_tostring(L, 3), len), ctx;
    if (input.find_first_not_of("abcdefghijklmnopqrstuvwxyz'") != std::string::npos ||
        input.front() == '\'' || input.back() == '\'' || input.find("''") != std::string::npos ||
        !han(L, 1, kContext, ctx)) return 0;
    std::vector<std::string> words(n);
    for (size_t i = 0; i < n; ++i) {
        lua_rawgeti(L, 2, i + 1);
        if (!han(L, -1, 12, words[i]) || words[i].empty() || words[i].size() != words[0].size()) return 0;
        lua_pop(L, 1);
    }
    UnifiedParams p;
    const double alpha = lua_tonumber(L, 4), gate = lua_tonumber(L, 5);
    if (!(alpha >= 0 && alpha <= 5 && gate >= 0 && gate <= 10)) return 0;
    p.alpha = alpha;
    p.nc_min_chars = 4;
    const int chars = utf8_len(words[0]);
    const auto letters = len - std::count(input.begin(), input.end(), '\'');
    const double lam = unified_lam(p, utf8_len(ctx), letters, true, chars);
    if (lam <= 0) return 0;

    auto &engine = suzu::shared_engine();
    using Clock = std::chrono::steady_clock;
    constexpr double budget = 22.0;
    const auto start = Clock::now();
    auto remaining = [&] {
        return budget - std::chrono::duration<double, std::milli>(Clock::now() - start).count();
    };

    if (chars >= 4) {
        auto r = engine.lattice_decode(ctx, input, 1, 7, budget);
        if (remaining() <= 0 || r.status == suzu::ScoreStatus::Timeout) return 0;
        if (r.status == suzu::ScoreStatus::Ok && !r.texts.empty() && !r.scores.empty() &&
            std::isfinite(r.scores.front()) && r.scores.front() > -1e9 &&
            utf8_len(r.texts.front()) == chars && han_count(r.texts.front()) == chars) {
            const auto &text = r.texts.front();
            if (std::find(words.begin(), words.end(), text) == words.end()) {
                words.push_back(text);
            } else if (n == 1) {
                // The only dictionary candidate was also the model's best path.
                lua_createtable(L, 1, 0);
                lua_pushinteger(L, 1);
                lua_rawseti(L, -2, 1);
                return 1;
            }
        }
    }
    // Never give the second call a fresh budget (or zero, which means unlimited).
    const double left = remaining();
    if (words.size() < 2 || left <= 0) return 0;
    auto result = engine.score(ctx, words, left);
    if (remaining() <= 0 || result.status != suzu::ScoreStatus::Ok ||
        result.scores.size() != words.size()) return 0;
    std::vector<Feat> features(words.size());
    for (size_t i = 0; i < words.size(); ++i) {
        const auto s = result.scores[i];
        if (!std::isfinite(s) || s < -1e9) return 0;
        features[i].r = i + 1;
        features[i].s = s;
    }
    // A weaker generated sentence shouldn't push ordinary completions off the page.
    if (words.size() > n && result.scores.back() < result.scores.front()) {
        words.pop_back();
        features.pop_back();
    }
    auto order = unified_order(features, p, lam).idx;
    unified_gate_top(order, 0, features, p, lam, gate);
    lua_createtable(L, order.size(), 0);
    for (size_t i = 0; i < order.size(); ++i) {
        lua_pushinteger(L, order[i] + 1);
        lua_rawseti(L, -2, i + 1);
    }
    if (words.size() == n) return 1;
    lua_pushlstring(L, words.back().data(), words.back().size());
    return 2;
} catch (...) { return 0; }

int prepare(lua_State *L) try {
    std::string ctx;
    if (!han(L, 1, kContext, ctx)) return 0;
    auto &engine = suzu::shared_engine();
    engine.prepare(ctx);
    lua_pushboolean(L, engine.is_ready());
    return 1;
} catch (...) { return 0; }
}  // namespace

extern "C" __attribute__((visibility("default"))) int luaopen_suzu_full(lua_State *L) try {
    static char key;
    if (lua_rawgetp(L, LUA_REGISTRYINDEX, &key) == LUA_TTABLE) return 1;
    lua_pop(L, 1);
    Dl_info info{};
    if (!dladdr(reinterpret_cast<void *>(&luaopen_suzu_full), &info) ||
        !info.dli_fname || info.dli_fname[0] != '/') return 0;
    std::string dir(info.dli_fname);
    dir.resize(dir.rfind('/') + 1);
    suzu::EngineConfig cfg;
    cfg.model_path = dir + "suzu.gguf";
    cfg.vocab_path = dir + "suzu.vocab.txt";
    cfg.lexicon_dir = dir.substr(0, dir.size() - 1);
    cfg.max_candidates = kLimit + 1;
    cfg.context_chars = kContext;
    cfg.idle_unload_sec = 60;
    cfg.n_threads = cfg.small_batch_threads = 4;
    suzu::shared_engine().set_config(cfg);
    static const luaL_Reg api[] = {{"rank", rank_candidates}, {"prepare", prepare}, {nullptr, nullptr}};
    luaL_newlib(L, api);
    lua_createtable(L, 0, 1);
    lua_pushcfunction(L, close_state);
    lua_setfield(L, -2, "__gc");
    lua_setmetatable(L, -2);
    ++states;
    lua_pushvalue(L, -1);
    lua_rawsetp(L, LUA_REGISTRYINDEX, &key);
    return 1;
} catch (...) { return 0; }
