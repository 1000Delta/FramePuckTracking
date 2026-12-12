#include "desktop_control.h"
#include "application.h"
#include "input_route.h"
#include <cerrno>
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <string_view>
#include <system_error>
#include <sys/socket.h>
#include <sys/un.h>

namespace ct {
DesktopControl::DesktopControl() {
    const char *mode = std::getenv("CONTROLLER_UTILS_PC_PUCK");
    if (!mode || std::string_view(mode) != "1")
        return;
    const std::string name = "frame-puck-control-v1-" + std::to_string(getuid());
    sockaddr_un address{};
    address.sun_family = AF_UNIX;
    std::memcpy(address.sun_path + 1, name.data(), name.size());
    listener_.reset(socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0));
    if (!listener_ || bind(listener_.get(), reinterpret_cast<sockaddr *>(&address),
                          offsetof(sockaddr_un, sun_path) + 1 + name.size()) ||
        listen(listener_.get(), 4))
        throw std::system_error(errno, std::generic_category(), "desktop control socket");
}

void DesktopControl::poll(Application &app) {
    if (!listener_)
        return;
    if (!peer_) {
        peer_.reset(accept4(listener_.get(), nullptr, nullptr, SOCK_CLOEXEC | SOCK_NONBLOCK));
        if (!peer_)
            return;
        ucred identity{};
        socklen_t length = sizeof(identity);
        if (getsockopt(peer_.get(), SOL_SOCKET, SO_PEERCRED, &identity, &length) ||
            identity.uid != getuid()) {
            peer_.reset();
            return;
        }
        deadline_ = monotonic_time() + 1;
    }
    char bytes[32];
    const auto count = recv(peer_.get(), bytes, sizeof(bytes), MSG_TRUNC);
    if (count < 0 && (errno == EAGAIN || errno == EINTR) && monotonic_time() < deadline_)
        return;
    if (count > 0 && size_t(count) <= sizeof(bytes)) {
        std::string reply;
        try {
            reply = app.desktop_command(std::string(bytes, count));
        } catch (const std::exception &) {
            reply = "failed";
        }
        send(peer_.get(), reply.data(), reply.size(), MSG_NOSIGNAL);
    }
    peer_.reset();
}

std::string Application::desktop_command(const std::string &command) {
    std::string result = "ok";
    std::string name = command;
    if (command == "route_frame" || command == "route_pc") {
        route::request(command == "route_frame");
        name = "status";
    } else if (command == "route_active" || command == "route_native_active" ||
               command == "route_restored" || command == "route_error") {
        route::confirm(command);
        name = "status";
    } else if (command == "enable" || command == "disable")
        name = (options_.tracking_enabled == (command == "enable")) ? "status" : "toggle";
    else if (name != "status" && name != "recenter" && name != "acquire" &&
             name != "brightness_down" && name != "brightness_up" &&
             name != "smoothing_down" && name != "smoothing_up")
        return "unsupported";

    if ((name == "recenter" || name == "acquire") && !session_) {
        result = "inactive";
    } else if (name != "status") {
        json::Value event(json_object_new_object());
        json_object_object_add(event.get(), "action", json_object_new_string(name.c_str()));
        if (action(event.get())) {
            tracking_resume_.reset();
            retry_ = 0;
            session_->acquire();
        }
    }
    return result + " " + (options_.tracking_enabled ? "1 " : "0 ") +
           (session_ ? "1 " : "0 ") + std::to_string(options_.brightness) + " " +
           std::to_string(options_.smoothing_ms) + " " + route::name();
}
} // namespace ct
