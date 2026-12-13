#pragma once

#include "model/scorer.h"
#include "verified_asset.h"

namespace suzu {
namespace {
LocalFile verified_model(const ModelOptions &opt, Vocab &vocab) {
    struct Pin { const char *size, *hash, *vsize, *vhash; };
    constexpr Pin pins[] = {
        {PIN_0_size, PIN_0_sha256, PIN_0_vocab_size, PIN_0_vocab_sha256},
        {PIN_1_size, PIN_1_sha256, PIN_1_vocab_size, PIN_1_vocab_sha256}
    };
    for (auto pin : pins) {
        auto model = open_asset(opt.model_path, pin.size, pin.hash, nullptr);
        if (!model) continue;
        std::string bytes;
        if (!open_asset(opt.vocab_path, pin.vsize, pin.vhash, &bytes)) break;
        std::istringstream in(bytes);
        if (!vocab.load(in, nullptr)) break;
        return model;
    }
    return LocalFile(nullptr, &std::fclose);
}
}  // namespace
}  // namespace suzu
