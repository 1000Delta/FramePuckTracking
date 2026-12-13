#include "remote_hid.h"
#include <algorithm>
#include <cerrno>
#include <cmath>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <string>
#include <sys/socket.h>
#include <system_error>

namespace ct {
namespace {
constexpr uint16_t Port = 28164;
constexpr std::array<uint8_t, 4> Magic{'S', 'C', 'P', '1'};
constexpr double IoTimeout = 1.;

[[noreturn]] void connection_error(int error, const char *message) {
    throw std::system_error(error, std::generic_category(), message);
}

bool ready(int fd, short flag, double deadline) {
    pollfd descriptor{fd, flag, 0};
    int result;
    do {
        const auto remaining = std::max(0., deadline - monotonic_time());
        result = poll(&descriptor, 1, int(std::ceil(1000 * remaining)));
    } while (result < 0 && errno == EINTR);
    if (result < 0)
        connection_error(errno, "poll PC Puck bridge");
    return result != 0;
}
} // namespace

RemoteHidTransport::RemoteHidTransport() {
    socket_.reset(::socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0));
    if (!socket_)
        connection_error(errno, "create PC Puck bridge socket");
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    address.sin_port = htons(Port);
    if (::connect(socket_.get(), reinterpret_cast<sockaddr *>(&address), sizeof(address)) < 0) {
        if (errno != EINPROGRESS)
            connection_error(errno, "connect to PC Puck SSH forward");
        if (!ready(socket_.get(), POLLOUT, now() + IoTimeout))
            connection_error(ETIMEDOUT, "connect to PC Puck SSH forward");
        int error = 0;
        socklen_t length = sizeof(error);
        if (getsockopt(socket_.get(), SOL_SOCKET, SO_ERROR, &error, &length) < 0)
            connection_error(errno, "check PC Puck SSH forward");
        if (error)
            connection_error(error, "connect to PC Puck SSH forward");
    }
    const int on = 1;
    if (setsockopt(socket_.get(), IPPROTO_TCP, TCP_NODELAY, &on, sizeof(on)) < 0)
        connection_error(errno, "set TCP_NODELAY on PC Puck bridge");
    send_message('H', Magic.data(), Magic.size());
    const auto reply = await_reply('H');
    if (reply.size() != Magic.size() || !std::equal(reply.begin(), reply.end(), Magic.begin()))
        connection_error(EPROTO, "wrong PC Puck bridge version");
}

void RemoteHidTransport::send_message(uint8_t kind, const uint8_t *data, size_t size) {
    std::array<uint8_t, 66> message{};
    if (size > message.size() - 2)
        connection_error(EINVAL, "invalid PC Puck bridge request size");
    message[0] = kind;
    message[1] = uint8_t(size);
    if (size)
        std::copy_n(data, size, message.begin() + 2);
    const auto deadline = now() + IoTimeout;
    size_t offset = 0;
    while (offset < size + 2) {
        const auto count = ::send(socket_.get(), message.data() + offset, size + 2 - offset,
                                  MSG_NOSIGNAL);
        if (count > 0)
            offset += size_t(count);
        else if (count == 0)
            connection_error(ENODEV, "PC Puck bridge disconnected");
        else if (errno != EINTR) {
            if (errno != EAGAIN && errno != EWOULDBLOCK)
                connection_error(errno, "send PC Puck bridge request");
            if (!ready(socket_.get(), POLLOUT, deadline))
                connection_error(ETIMEDOUT, "send PC Puck bridge request");
        }
    }
}

std::optional<RemoteHidTransport::Message> RemoteHidTransport::read_message(double deadline) {
    std::array<uint8_t, 4096> incoming{};
    while (true) {
        if (buffer_.size() >= 2) {
            const size_t length = buffer_[1];
            if (length > 64)
                connection_error(EPROTO, "invalid PC Puck bridge response size");
            if (buffer_.size() >= length + 2) {
                const auto end = buffer_.begin() + length + 2;
                Message message{buffer_[0], {buffer_.begin() + 2, end}};
                buffer_.erase(buffer_.begin(), end);
                return message;
            }
        }
        if (!ready(socket_.get(), POLLIN, deadline))
            return {};
        const auto count = ::recv(socket_.get(), incoming.data(), incoming.size(), 0);
        if (count > 0)
            buffer_.insert(buffer_.end(), incoming.begin(), incoming.begin() + count);
        else if (count == 0)
            connection_error(ENODEV, "PC Puck bridge disconnected");
        else if (errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK)
            connection_error(errno, "receive PC Puck bridge response");
    }
}

std::vector<uint8_t> RemoteHidTransport::await_reply(uint8_t expected) {
    const auto deadline = now() + IoTimeout;
    while (now() < deadline) {
        auto message = read_message(deadline);
        if (!message)
            break;
        if (message->kind == expected)
            return std::move(message->payload);
        if (message->kind == 'e') {
            const std::string details(message->payload.begin(), message->payload.end());
            connection_error(expected == 'g' ? EPIPE : EIO, details.c_str());
        }
        if (message->kind != 'r')
            connection_error(EPROTO, "unexpected PC Puck bridge response");
        if (reports_.size() == 16)
            reports_.pop_front();
        reports_.push_back(std::move(message->payload));
    }
    // A late unsequenced reply must never satisfy the next request.
    close();
    connection_error(ETIMEDOUT, "PC Puck bridge timed out");
}

void RemoteHidTransport::send(const std::array<uint8_t, 64> &report) {
    send_message('S', report.data(), report.size());
    if (!await_reply('s').empty())
        connection_error(EPROTO, "invalid PC Puck bridge acknowledgement");
}

std::array<uint8_t, 64> RemoteHidTransport::feature() {
    send_message('G', nullptr, 0);
    const auto reply = await_reply('g');
    std::array<uint8_t, 64> report{};
    if (reply.size() != report.size())
        connection_error(EPROTO, "invalid PC Puck feature reply");
    std::copy(reply.begin(), reply.end(), report.begin());
    return report;
}

std::optional<std::vector<uint8_t>> RemoteHidTransport::receive(double timeout) {
    std::vector<uint8_t> report;
    if (!reports_.empty()) {
        report = std::move(reports_.front());
        reports_.pop_front();
    } else {
        auto message = read_message(now() + timeout);
        if (!message)
            return {};
        if (message->kind != 'r')
            connection_error(EPROTO, "unexpected PC Puck bridge input");
        report = std::move(message->payload);
    }
    const auto id = report.empty() ? 0 : report[0] & 0x7f;
    if ((report.size() != 46 && report.size() != 54) ||
        (id != 0x42 && id != 0x45 && (id != 0x47 || report.size() != 46)))
        connection_error(EPROTO, "invalid PC Puck motion report");
    return report;
}

double RemoteHidTransport::now() { return monotonic_time(); }
void RemoteHidTransport::wait(double seconds) { sleep_for(seconds); }

void RemoteHidTransport::close() noexcept {
    socket_.reset();
    buffer_.clear();
    reports_.clear();
}
} // namespace ct
