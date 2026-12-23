#pragma once

#include <cstdint>
#include <cstring>
#include <functional>
#include <memory>
#include <string>

namespace suzu::fcitx5 {

// Allocate at most 2 MiB per active grammar and never grow with the text.
template<size_t slots = 32768>
class GrammarCache {
public:
    template<class Compute>
    double query(const std::string &context, const std::string &word, bool rear, Compute compute) {
        if (context.empty() || context.size() + word.size() > sizeof(Entry::bytes))
            return compute();
        if (!cache_) cache_ = std::make_unique<Entry[]>(slots);
        const std::hash<std::string> hash;
        auto &entry = cache_[(hash(context) * 31 + hash(word) + rear) % slots];
        // Hash collisions only evict entries. Require an exact match on all
        // arguments, including the word boundary and sentence-final penalty.
        if (entry.left == context.size() && entry.right == word.size() && entry.rear == rear &&
            !std::memcmp(entry.bytes, context.data(), context.size()) &&
            !std::memcmp(entry.bytes + context.size(), word.data(), word.size()))
            return entry.score;
        const double score = compute();
        entry.left = context.size();
        entry.right = word.size();
        entry.rear = rear;
        std::memcpy(entry.bytes, context.data(), context.size());
        std::memcpy(entry.bytes + context.size(), word.data(), word.size());
        entry.score = score;
        return score;
    }

private:
    struct Entry {
        double score;
        uint8_t left, right;
        bool rear;
        char bytes[53];
    };
    static_assert(sizeof(Entry) == 64);
    std::unique_ptr<Entry[]> cache_;
};

} // namespace suzu::fcitx5
