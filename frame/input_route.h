#pragma once
#include "controller/report.h"
#include <atomic>

namespace ct::route {
enum State { PC, Preparing, Frame, Returning, Unavailable, NoGamepad, NativeFrame };
inline std::atomic<State> state{PC};
// Called only from the Controller Utils control thread.
void request(bool to_frame);
void confirm(const std::string &reply);
void tick(bool connected, const std::vector<ControllerInput> &reports);
const char *name();
} // namespace ct::route
