#include "controller/device.h"
#include <cassert>

struct Source : ct::HidTransport {
    std::vector<uint8_t> data;
    void send(const std::array<uint8_t,64>&) override {}
    std::array<uint8_t,64> feature() override { return {}; }
    std::optional<std::vector<uint8_t>> receive(double) override { return data; }
    double now() override { return 1; }
    void wait(double) override {}
    bool tracking_only() const noexcept override { return true; }
    void close() noexcept override {}
};

int main() {
    auto source = std::make_unique<Source>();
    auto &data = source->data;
    ct::ControllerDevice device(std::move(source));
    for (int id : {0x42, 0x45, 0x47}) {
        data.assign(46, 0);
        data[0] = id | 0x80;
        data[2] = 1;
        data[7] = data[11] = data[21] = data[32] = data[35] = 64;
        auto pc = device.read(0).value();
        auto &model = pc.model_controls.value();
        assert(model.buttons == 1 && model.triggers[0] > 0 && model.left_stick[0] == .5);
        assert(!pc.report.buttons && !pc.report.triggers[0] && !pc.report.left_stick[0]);
        assert(model.left_pad != pc.report.left_pad);
        assert(pc.report.sensor_tick && pc.report.sensor_tick == model.sensor_tick);
        assert(pc.report.acceleration == model.acceleration);
        data[0] = id;
        auto frame = device.read(0).value();
        assert(!frame.model_controls && frame.report.buttons == 1);
    }
}
