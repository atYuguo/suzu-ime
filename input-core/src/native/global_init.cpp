#include "native/global_init.h"

#include <filesystem>
#include <mutex>

#include "logic/recent_words.h"
#include "logic/rerank_filter.h"
#include "logic/rerank_processor.h"
#include "logic/runtime_overrides.h"
#include "native/ai_link.h"
#include "native/global_state.h"
#include "settings/models/model_manager.h"
#include "settings/pleroma.h"

namespace suzu::input::native {

bool can_prepare_raw_context() {
    std::unique_lock<std::recursive_mutex> lk(logic::shared().mu, std::try_to_lock);
    return lk.owns_lock() && !global_state().formula_ctx.active;
}

void native_global_init(const std::string & user_dir) {
    static std::once_flag once;
    std::call_once(once, [&] {
        std::lock_guard<std::recursive_mutex> lk(logic::shared().mu);
        if (!user_dir.empty()) ai_set_log_dir(user_dir);
        logic::RerankProcessor::reset_globals();
        logic::shared().filter_cache.reset();
        // 直接读取当前引擎的随包名录。旧版用户首次启动时，设置程序可能还没写过校验值。
        logic::set_model_checks(
            [](const logic::SessionHost & host, const logic::RuntimeOverrides::Snapshot & snapshot) {
                const auto sd = host.shared_dir();
                return !sd.empty() && pleroma::load_ready(host.user_dir(), snapshot.values,
                                                         (std::filesystem::u8path(sd) / "pleroma.json").u8string());
            },
            [](const logic::SessionHost & host, const std::string & key, const std::string & model, const std::string & vocab) {
                const auto sd = host.shared_dir();
                return !sd.empty() && models::managed_ready((std::filesystem::u8path(sd) / "models.json").u8string(),
                                                           key, model, vocab);
            });
    });
}


}  // namespace suzu::input::native
