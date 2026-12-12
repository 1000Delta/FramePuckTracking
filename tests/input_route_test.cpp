#include "app/input_route.h"
#include <cassert>
#include <filesystem>
#include <fstream>
#include <linux/input.h>
#include <fcntl.h>
#include <thread>
#include <unistd.h>

int main() {
    namespace fs = std::filesystem;
    using namespace ct;
    route::request(true);
    assert(route::state == route::Preparing);
    route::confirm("route_native_active");
    assert(route::state == route::NativeFrame);
    route::tick(false, {});
    route::request(false);
    route::confirm("route_restored");
    route::request(true);
    route::confirm("route_active");
    int fd = -1;
    for (int attempt = 0; attempt < 20 && fd < 0; ++attempt) {
        for (auto &entry : fs::directory_iterator("/sys/class/input")) {
            auto node = entry.path().filename().string();
            if (node.rfind("event", 0) != 0) continue;
            std::ifstream name(entry.path() / "device/name");
            std::string text;
            std::getline(name, text);
            if (text == "Frame Puck Gamepad")
                fd = open(("/dev/input/" + node).c_str(), O_RDONLY | O_NONBLOCK);
            if (fd >= 0) break;
        }
        if (fd < 0) std::this_thread::sleep_for(std::chrono::milliseconds(50));
    }
    assert(fd >= 0 && ioctl(fd, EVIOCGRAB, 1) == 0);
    ControllerInput sample{};
    sample.report.buttons = 1;
    sample.report.left_stick[0] = .5;
    route::tick(true, {sample});
    input_event events[64];
    const auto count = read(fd, events, sizeof(events));
    bool button = false, axis = false;
    for (ssize_t i = 0; i < count / ssize_t(sizeof(input_event)); ++i) {
        button |= events[i].type == EV_KEY && events[i].code == BTN_SOUTH && events[i].value == 1;
        axis |= events[i].type == EV_ABS && events[i].code == ABS_X && events[i].value == 16384;
    }
    assert(button && axis);
    route::tick(false, {});
    assert(route::state == route::Frame);
    const auto released = read(fd, events, sizeof(events));
    bool neutral = false;
    for (ssize_t i = 0; i < released / ssize_t(sizeof(input_event)); ++i)
        neutral |= events[i].type == EV_KEY && events[i].code == BTN_SOUTH && events[i].value == 0;
    assert(neutral);
    route::tick(true, {sample});
    assert(read(fd, events, sizeof(events)) > 0);
    route::request(false);
    assert(route::state == route::Returning);
    route::confirm("route_restored");
    assert(route::state == route::PC);
    close(fd);
}
