#pragma once

#include "device.h"
#include <deque>

namespace ct {
class RemoteHidTransport final : public HidTransport {
    struct Message {
        uint8_t kind;
        std::vector<uint8_t> payload;
    };

    FileDescriptor socket_;
    std::vector<uint8_t> buffer_;
    std::deque<std::vector<uint8_t>> reports_;

    void send_message(uint8_t kind, const uint8_t *data, size_t size);
    std::optional<Message> read_message(double deadline);
    std::vector<uint8_t> await_reply(uint8_t expected);

  public:
    RemoteHidTransport();
    void send(const std::array<uint8_t, 64> &report) override;
    std::array<uint8_t, 64> feature() override;
    std::optional<std::vector<uint8_t>> receive(double timeout) override;
    double now() override;
    void wait(double seconds) override;
    bool tracking_only() const noexcept override { return true; }
    void close() noexcept override;
};
} // namespace ct
