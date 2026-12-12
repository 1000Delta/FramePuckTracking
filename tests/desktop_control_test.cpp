#include "app_replay.h"
#include <cassert>

int main() {
    app_replay::Host host;
    auto frame = ct::json::parse("{}");
    host.current = frame.get();
    ct::Application app(host, {}, true, [&] { return host.now; }, [&] { return host.now; });
    assert(app.desktop_command("recenter").find("inactive ") == 0);
    assert(app.desktop_command("acquire").find("inactive ") == 0);
    app.step(true, true, {});
    assert(app.desktop_command("recenter").find("ok 1 1 ") == 0);
    assert(app.desktop_command("acquire").find("ok 1 1 ") == 0);
    int recentered = 0, acquired = 0;
    for (size_t i = 0; i < ct::json::array_size(host.trace.get()); ++i) {
        const auto entry = ct::json::item(host.trace.get(), i);
        const auto kind = ct::json::string(ct::json::item(entry, 1));
        recentered += kind == "recenter";
        acquired += kind == "acquire";
    }
    assert(recentered == 1 && acquired == 1);
    assert(app.desktop_command("quit") == "unsupported");
    assert(app.desktop_command("disable").find("ok 0 ") == 0);
    app.step(true, true, {});
    assert(app.desktop_command("disable").find("ok 0 0 ") == 0);
    assert(app.desktop_command("enable").find("ok 1 0 ") == 0);
}
