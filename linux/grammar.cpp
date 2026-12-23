// The private Rime engine can ask Octagram about the same adjacent words
// thousands of times while expanding the 16-sentence beam for successive keys.
#include "grammar_cache.h"
#include "native/rime_cxx.h"

#include <rime_api.h>
#include <rime/config.h>
#include <rime/registry.h>
#include <octagram.h>

namespace suzu::input::native {
namespace {

// One bounded cache per translator. It uses only Rime's word graph, has no
// connection to the host buffer, and dies with the Rime session. Rime calls
// its translators serially. Each instance has immutable scoring parameters.
class CachedGrammar final : public rime::Octagram {
public:
    CachedGrammar(rime::Config *config, rime::OctagramComponent *component)
        : Octagram(config, component) {
        std::string language;
        enabled_ = config && config->GetString("grammar/language", &language) && !language.empty();
    }

    double Query(const std::string &context, const std::string &word, bool rear) override {
        auto compute = [&] { return Octagram::Query(context, word, rear); };
        return enabled_ ? cache_.query(context, word, rear, compute) : compute();
    }

private:
    bool enabled_;
    fcitx5::GrammarCache<> cache_;
};

class CachedComponent final : public rime::OctagramComponent {
    rime::Octagram *Create(rime::Config *config) override {
        return new CachedGrammar(config, this);
    }
};
} // namespace

bool setup_private_grammar() {
    auto *api = rime_get_api();
    const char *version = api->get_version();
    if (!version || std::strcmp(version, "1.18.0") || !api->find_module("octagram") ||
        api->find_module("lua") || !rime::Grammar::Require("grammar")) return false;
    rime::Registry::instance().Register("grammar", new CachedComponent);
    return true;
}

} // namespace suzu::input::native
