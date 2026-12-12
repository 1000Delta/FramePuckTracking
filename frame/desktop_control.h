#pragma once
#include "platform/linux/resource.h"

namespace ct {
class Application;
class DesktopControl {
    FileDescriptor listener_, peer_;
    double deadline_ = 0;

  public:
    DesktopControl();
    void poll(Application &app);
};
} // namespace ct
