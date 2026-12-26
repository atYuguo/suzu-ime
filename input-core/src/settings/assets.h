// 模型资产定位：同一个文件（按 SHA-256 认定）在本机只存一份，各推理模式引用它的路径，不复制、不建链接。
//
// 用法：先看资产在自己目录里的位置（own_dir/name），大小不符（或要求校验时校验值不符）的不算；没有时，在其他目录里找大小相同且 SHA-256 一致的文件，
// 找到就直接引用那个路径。同一进程可复用文件标识、大小、修改和变更时间均未变的校验结果。
#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace suzu::input::assets {

struct Want {
    std::string name;     // 在自己目录里的文件名
    std::string sha256;   // 小写十六进制；为空时只认自己目录里的文件
    uint64_t size = 0;    // 0 表示未知；未知时不在其他目录里找。已知时自己目录里的文件大小也要一致
};

// 两份随包名录使用同样的文件名、长度和权重/词表摘要约束。
bool plain_name(const std::string & name);
uint64_t byte_count(double size);
bool complete(uint64_t size, const std::string & sha256, uint64_t vocab_size, const std::string & vocab_sha256);

// 按名录同时核对长度与 SHA-256，缺少其中任一项均拒绝。
bool verified(const std::string & path, uint64_t size, const std::string & sha256);

// 找到资产的本地路径（UTF-8，正斜杠）；找不到返回空串。
// own_dir：资产自己的目录（例如 <用户目录>/pleroma）；other_dirs：可以复用的目录（例如单模型的下载目录），不递归。
std::string locate(const Want & want, const std::string & own_dir, const std::vector<std::string> & other_dirs);

// path 是否在 dir 里（按规范化后的路径比较；两者都要存在）。
bool inside(const std::string & path, const std::string & dir);

}  // namespace suzu::input::assets
