#pragma once

// QA5（docs/ai-wanxiang.md）只在本机生效。运行时重排和设置页共用同一组标量。
// 排序字段不编译到 Rime 方案，避免设置备份/同步把它们误作用户的普通偏好。
namespace suzu::logic::accuracy {

inline constexpr char kFile[] = "suzu_accuracy.yaml";
inline constexpr char kKey[] = "pleroma/accuracy_preset";
inline constexpr char kQA5[] = "qa5";

struct Field {
    const char * key;
    const char * value;
};
inline constexpr Field kFields[] = {
    {"llm_rerank/unified/top_gate", "0.3"},
    {"llm_rerank/unified/short_gate", "0.5"},
    {"llm_rerank/unified/alpha", "0.15"},
    {"llm_rerank/unified/stick", "0.1"},
    {"llm_rerank/unified/qa", "0"},
    {"llm_rerank/typo", "false"},
    {"llm_rerank/sentence_keep", "5"},
    {"llm_rerank/long_sentence_keep", "5"},
    {"llm_rerank/max_candidates", "10"},
    {"llm_rerank/stage2", "true"},
    {"llm_rerank/generate", "true"},
    {"llm_rerank/lattice_async", "true"},
};

}  // namespace suzu::logic::accuracy
