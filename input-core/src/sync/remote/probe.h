// 保存前只列目录。写权限留给首次真实的加密同步检查。
#pragma once

#include <functional>
#include <string>
#include <vector>

#include "sync/remote/store.h"

namespace suzu::input::sync::remote {

struct Probe {
    enum class Step { List, Write, Read } step = Step::List;   // 没有通过时停在哪一步
    Result failure;
    bool left_over = false;                  // 保留旧结构。只读检查不会留下探测文件。
    std::vector<std::string> spaces;         // 目录里已有的同步，见 transfer.h 的 spaces_in
    bool ok() const { return failure.error == Error::None; }
};

// 文件名仅为兼容原有调用保留，不会发送。
Probe probe(Store & store, const std::string & name, const std::function<bool()> & cancelled = {});

}  // namespace suzu::input::sync::remote
