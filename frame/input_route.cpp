#include "input_route.h"
#include "platform/linux/resource.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <fcntl.h>
#include <linux/uinput.h>

namespace ct::route {
namespace {
FileDescriptor pad;
double last_sample = 0;
struct Button { uint32_t bit; int code; };
constexpr Button buttons[] = {
    {1, BTN_A}, {2, BTN_B}, {4, BTN_X}, {8, BTN_Y}, {0x10, BTN_TRIGGER_HAPPY1},
    {0x20, BTN_THUMBR}, {0x40, BTN_SELECT}, {0x80, BTN_TRIGGER_HAPPY2}, {0x100, BTN_TRIGGER_HAPPY3},
    {0x200, BTN_TR}, {0x4000, BTN_START}, {0x8000, BTN_THUMBL}, {0x10000, BTN_MODE},
    {0x20000, BTN_TRIGGER_HAPPY4}, {0x40000, BTN_TRIGGER_HAPPY5}, {0x80000, BTN_TL},
    {0x400000, BTN_TRIGGER_HAPPY6}, {0x4000000, BTN_TRIGGER_HAPPY7},
};
struct Axis { int code, min, max; };
constexpr Axis axes[] = {{ABS_X,-32768,32767}, {ABS_Y,-32768,32767},
    {ABS_RX,-32768,32767}, {ABS_RY,-32768,32767}, {ABS_Z,0,255}, {ABS_RZ,0,255},
    {ABS_HAT0X,-1,1}, {ABS_HAT0Y,-1,1}};
bool prepare() {
    FileDescriptor fd(open("/dev/uinput", O_WRONLY | O_NONBLOCK | O_CLOEXEC));
    if (!fd || ioctl(fd.get(), UI_SET_EVBIT, EV_KEY) || ioctl(fd.get(), UI_SET_EVBIT, EV_ABS))
        return false;
    for (auto b : buttons)
        if (ioctl(fd.get(), UI_SET_KEYBIT, b.code)) return false;
    for (auto a : axes) {
        uinput_abs_setup setup{};
        setup.code = a.code;
        setup.absinfo.minimum = a.min;
        setup.absinfo.maximum = a.max;
        if (ioctl(fd.get(), UI_SET_ABSBIT, a.code) || ioctl(fd.get(), UI_ABS_SETUP, &setup)) return false;
    }
    uinput_setup config{};
    config.id = {BUS_VIRTUAL, 0, 0x1304, 1};
    snprintf(config.name, sizeof(config.name), "Frame Puck Gamepad");
    if (ioctl(fd.get(), UI_DEV_SETUP, &config) || ioctl(fd.get(), UI_DEV_CREATE)) return false;
    pad = std::move(fd);
    return true;
}
bool publish(const ControllerReport &r) {
    input_event events[sizeof(buttons)/sizeof(*buttons) + sizeof(axes)/sizeof(*axes) + 1]{};
    size_t n = 0;
    auto put = [&](int type, int code, int value) {
        auto &e = events[n++]; e.type = type; e.code = code; e.value = value;
    };
    for (auto b : buttons) put(EV_KEY, b.code, bool(r.buttons & b.bit));
    auto axis = [](double v) { return std::clamp(int(std::lround(v * 32768)), -32768, 32767); };
    put(EV_ABS, ABS_X, axis(r.left_stick[0])); put(EV_ABS, ABS_Y, axis(-r.left_stick[1]));
    put(EV_ABS, ABS_RX, axis(r.right_stick[0])); put(EV_ABS, ABS_RY, axis(-r.right_stick[1]));
    put(EV_ABS, ABS_Z, std::lround(r.triggers[0]*255)); put(EV_ABS, ABS_RZ, std::lround(r.triggers[1]*255));
    put(EV_ABS, ABS_HAT0X, int(bool(r.buttons & 0x800)) - int(bool(r.buttons & 0x1000)));
    put(EV_ABS, ABS_HAT0Y, int(bool(r.buttons & 0x400)) - int(bool(r.buttons & 0x2000)));
    put(EV_SYN, SYN_REPORT, 0);
    return write(pad.get(), events, n*sizeof(*events)) == ssize_t(n*sizeof(*events));
}
} // namespace
void request(bool to_frame) {
    if (to_frame) {
        if (state == Frame || state == NativeFrame || state == Preparing) return;
        state = Preparing;
    } else {
        pad.reset();
        state = Returning;
    }
}
void confirm(const std::string &reply) {
    if (reply == "route_active" && state == Preparing) {
        last_sample = monotonic_time();
        state = prepare() ? Frame : NoGamepad;
    } else if (reply == "route_native_active" && state == Preparing) {
        state = NativeFrame;
    } else if (reply == "route_error" || (reply == "route_restored" && state == Returning)) {
        pad.reset();
        state = reply == "route_error" ? Unavailable : PC;
    }
}
void tick(bool connected, const std::vector<ControllerInput> &reports) {
    if (state != Frame) return;
    double now = monotonic_time();
    if (!connected || reports.empty()) {
        if (last_sample && (!connected || now - last_sample >= .25)) {
            if (!publish(ControllerReport{})) request(false);
            last_sample = 0;
        }
        return;
    }
    for (auto &input : reports) {
        if (!publish(input.report)) { request(false); return; }
        last_sample = now;
    }
}
const char *name() {
    static constexpr const char *names[] = {"pc","preparing","frame","returning","unavailable","no_gamepad","native_frame"};
    return names[state.load()];
}
} // namespace ct::route
