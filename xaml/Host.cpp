#include <windows.h>
#undef GetCurrentTime
#include <windows.ui.xaml.hosting.desktopwindowxamlsource.h>
#include <winrt/Windows.UI.Xaml.Hosting.h>
#include "Panel.h"

using namespace Hosting;
using Tick = const wchar_t* (__stdcall *)(const wchar_t*);

struct DesktopHost {
    ControlPanel panel;
    HWND child{};
    Tick tick{};

    static LRESULT CALLBACK handle(HWND hwnd, UINT msg, WPARAM w, LPARAM l) {
        auto self = reinterpret_cast<DesktopHost*>(GetWindowLongPtrW(hwnd,GWLP_USERDATA));
        if (!self) return DefWindowProcW(hwnd,msg,w,l);
        switch (msg) {
        case WM_SIZE:
            SetWindowPos(self->child, nullptr, 0, 0, LOWORD(l), HIWORD(l), SWP_NOZORDER | SWP_SHOWWINDOW);
            return 0;
        case WM_GETMINMAXINFO: {
            auto min = reinterpret_cast<MINMAXINFO*>(l);
            int dpi = GetDpiForWindow(hwnd);
            min->ptMinTrackSize = {MulDiv(self->panel.receiver ? 410 : 580,dpi,96),
                                   MulDiv(self->panel.receiver ? 320 : 500,dpi,96)};
            return 0;
        }
        case WM_DPICHANGED: {
            auto rect = reinterpret_cast<RECT*>(l);
            SetWindowPos(hwnd,nullptr,rect->left,rect->top,rect->right-rect->left,
                         rect->bottom-rect->top,SWP_NOZORDER);
            return 0;
        }
        case WM_CLOSE:
            PostQuitMessage(0);
            return 0;
        }
        return DefWindowProcW(hwnd,msg,w,l);
    }
    void refresh() {
        auto command = panel.next();
        auto data = tick(command.c_str());
        if (data) panel.update(data);
        else PostQuitMessage(0);
    }
};

extern "C" __declspec(dllexport) HRESULT __stdcall ShowPanel(Tick tick, bool receiver) try {
    SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    init_apartment(apartment_type::single_threaded);
    auto manager = WindowsXamlManager::InitializeForCurrentThread();
    DesktopHost host;
    host.tick = tick;
    WNDCLASSW cls{};
    cls.lpfnWndProc = DesktopHost::handle;
    cls.hInstance = GetModuleHandleW(nullptr);
    cls.lpszClassName = L"FramePuck.Xaml";
    cls.hCursor = LoadCursor(nullptr, IDC_ARROW);
    check_bool(RegisterClassW(&cls));
    RECT area{};
    SystemParametersInfoW(SPI_GETWORKAREA,0,&area,0);
    auto dpi = GetDpiForSystem();
    int width = (std::min)(MulDiv(receiver ? 480 : 720,dpi,96),int(area.right-area.left));
    int height = (std::min)(MulDiv(receiver ? 340 : 820,dpi,96),int(area.bottom-area.top));
    auto hwnd = CreateWindowExW(0,cls.lpszClassName, receiver ? L"Frame Puck · Steam Input" : L"Frame Puck Tracking",
        WS_OVERLAPPEDWINDOW,(area.left+area.right-width)/2,(area.top+area.bottom-height)/2,
        width,height,nullptr,nullptr,cls.hInstance,nullptr);
    check_pointer(hwnd);
    DesktopWindowXamlSource source;
    auto native = source.as<IDesktopWindowXamlSourceNative2>();
    check_hresult(native->AttachToWindow(hwnd));
    check_hresult(native->get_WindowHandle(&host.child));
    SetWindowLongPtrW(hwnd,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(&host));
    host.panel.init(receiver);
    source.Content(host.panel.root);
    host.refresh();
    ShowWindow(hwnd,SW_SHOW);
    SetForegroundWindow(hwnd);
    SetTimer(hwnd,1,receiver ? 8 : 80,nullptr);
    MSG msg{};
    while (GetMessageW(&msg,nullptr,0,0)>0) {
        if (msg.hwnd == hwnd && msg.message == WM_TIMER) {
            host.refresh();
            continue;
        }
        BOOL handled = false;
        native->PreTranslateMessage(&msg,&handled);
        if (!handled) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
    KillTimer(hwnd,1);
    source.Close();
    DestroyWindow(hwnd);
    manager.Close();
    return S_OK;
} catch (...) {
    auto error = to_hresult();
    MessageBoxW(nullptr, hresult_error(error, take_ownership_from_abi).message().c_str(), L"Frame Puck · XAML", MB_ICONERROR);
    return error;
}
