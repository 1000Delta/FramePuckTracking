"""Exchange view state and user commands with the in-process Windows XAML host."""
import ctypes
import json
from pathlib import Path
import sys


def run(tick, *, receiver=False):
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent / "build"))
    host = ctypes.WinDLL(str(base / "XamlHost.dll"))
    callback = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_wchar_p)
    buffer = None
    error = None

    @callback
    def exchange(command):
        nonlocal buffer, error
        try:
            state = tick(json.loads(command) if command else {})
            if state is None:
                return None
            buffer = ctypes.create_unicode_buffer(json.dumps(state, ensure_ascii=False))
            return ctypes.addressof(buffer)
        except Exception as exc:
            error = exc
            return None

    host.ShowPanel.argtypes = [callback, ctypes.c_bool]
    result = host.ShowPanel(exchange, receiver)
    if error:
        raise error
    if result:
        raise OSError(f"XAML host failed: 0x{result & 0xffffffff:08X}")
