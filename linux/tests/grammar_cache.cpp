#include "../grammar_cache.h"
#include <cstdlib>
#include <iostream>

#define CHECK(expr) do { if (!(expr)) { std::cerr << "Failed at " << __LINE__ << ": " #expr "\n"; return 1; } } while (0)

int main() {
    // One slot forces every key to collide. Different word boundaries and
    // sentence endings must still use their own scores.
    suzu::fcitx5::GrammarCache<1> cache;
    int calls = 0;
    auto compute = [&] { return -(++calls) * 0.5; };
    CHECK(cache.query("中国", "人", false, compute) == -0.5);
    CHECK(cache.query("中国", "人", false, compute) == -0.5);
    CHECK(cache.query("中", "国人", false, compute) == -1);
    CHECK(cache.query("中", "国人", true, compute) == -1.5);
    CHECK(cache.query("美", "国人", true, compute) == -2);
    CHECK(cache.query("美", "术馆", true, compute) == -2.5);
    CHECK(cache.query("", "中国", false, compute) == -3);
    CHECK(cache.query(std::string(53, 'a'), "b", false, compute) == -3.5);
    CHECK(cache.query("美", "术馆", true, compute) == -2.5);
    CHECK(cache.query("中国", "人", false, compute) == -4);
    suzu::fcitx5::GrammarCache<1> other;
    CHECK(other.query("中国", "人", false, compute) == -4.5);
}
