#include "../host_context.h"

#include <cstdlib>
#include <iostream>

using namespace suzu::fcitx5;

#define CHECK(expr) do { if (!(expr)) { std::cerr << "Failed at " << __LINE__ << ": " #expr "\n"; return 1; } } while (0)

int main() {
    HostContext host;
    fcitx::SurroundingText s;
    s.setText("这段🍀文字", 3, 3);
    auto a = host.observe(s);
    CHECK(a && std::string(a->message.before) == "这段🍀" && !a->message.resetHistory && !a->moved);
    CHECK(!host.observe(s) && host.confirmed());
    auto b = host.commit("汉字");
    CHECK(b && std::string(b->message.before) == "这段🍀汉字" && !host.confirmed());
    CHECK(!host.observe(s)); // stale echo
    s.setText("这段🍀汉字文字", 5, 5);
    CHECK(!host.observe(s) && host.matches(s));
    s.setCursor(2, 2);
    auto c = host.observe(s);
    CHECK(c && c->moved && c->message.resetHistory && std::string(c->message.before) == "这段");
    CHECK(c->message.generation > b->message.generation);
    s.setCursor(3, 5);
    auto noSelection = host.observe(s);
    CHECK(noSelection && !*noSelection->message.before && noSelection->message.resetHistory);
    CHECK(!host.confirmed() && !host.commit("忽略"));
    s.setText("粘贴", 2, 2);
    auto paste = host.observe(s);
    CHECK(paste && std::string(paste->message.before) == "粘贴");
    auto edit = host.invalidate(false);
    CHECK(edit && !*edit->message.before && !edit->message.resetHistory && !host.confirmed());
    s.setText("粘", 1, 1);
    CHECK(host.observe(s) && host.matches(s));
    s.setText("撤销后", 3, 3);
    auto undo = host.observe(s);
    CHECK(undo && !undo->moved && undo->message.resetHistory);
    s.invalidate();
    auto invalid = host.observe(s);
    CHECK(invalid && !*invalid->message.before && !host.confirmed());
    CHECK(!HostSample::read(s));

    const std::string tail(159, 'a');
    s.setText("前🍀" + tail + "机密", 161, 161);
    auto sample = HostSample::read(s);
    CHECK(sample && sample->before == tail); // Do not split a surrogate pair.
    s.setText("🍀" + tail, 159, 159);
    CHECK(HostSample::read(s)->before == "🍀" + tail.substr(1));
    std::string longText;
    for (int i = 0; i < 200; ++i) longText += "长";
    s.setText(longText, 200, 200);
    auto clipped = host.observe(s);
    CHECK(clipped && std::string(clipped->message.before) == longText.substr(120));
    CHECK(host.invalidate(true) && !host.confirmed());
    s.setCursor(0, 0);
    auto afterSwap = host.observe(s);
    CHECK(afterSwap && !afterSwap->moved && !*afterSwap->message.before);
}
