import ctypes as c
import os
from dataclasses import dataclass
from pathlib import Path


VENDOR_ID = 0x28DE
PUCK_ID = 0x1304
REPORT_SIZE = 64


class DeviceInfo(c.Structure):
    pass


DeviceInfo._fields_ = [
    ("path", c.c_char_p),
    ("vendor_id", c.c_ushort),
    ("product_id", c.c_ushort),
    ("serial_number", c.c_wchar_p),
    ("release_number", c.c_ushort),
    ("manufacturer_string", c.c_wchar_p),
    ("product_string", c.c_wchar_p),
    ("usage_page", c.c_ushort),
    ("usage", c.c_ushort),
    ("interface_number", c.c_int),
    ("interface_class", c.c_int),
    ("interface_subclass", c.c_int),
    ("interface_protocol", c.c_int),
    ("bus_type", c.c_int),
    ("next", c.POINTER(DeviceInfo)),
]


@dataclass(frozen=True)
class Collection:
    path: bytes
    interface: int
    usage_page: int
    usage: int

    @property
    def controller_slot(self):
        interface = self.interface
        if interface < 0:
            parts = self.path.lower().split(b"&mi_")
            if len(parts) == 2 and parts[1][:2] in (b"02", b"03", b"04", b"05"):
                interface = int(parts[1][:2], 16)
        return 2 <= interface <= 5 and self.usage_page == 0xFF00 and self.usage == 1


def steam_file(filename):
    import winreg

    candidates = []
    for hive, key, name in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(hive, key) as steam:
                candidates.append(Path(winreg.QueryValueEx(steam, name)[0]) / filename)
        except OSError:
            pass
    if root := os.environ.get("ProgramFiles(x86)"):
        candidates.append(Path(root) / "Steam" / filename)
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(f"Steam's {filename} was not found.")


def steam_sdl():
    return steam_file("SDL3.dll")


class SdlHid:
    def __init__(self, path):
        self.dll = c.CDLL(str(path.resolve(strict=True)))
        self.error = self.bind("SDL_GetError", c.c_char_p)
        init = self.bind("SDL_hid_init", c.c_int)
        self.exit = self.bind("SDL_hid_exit", c.c_int)
        self.enumerate = self.bind(
            "SDL_hid_enumerate", c.POINTER(DeviceInfo), c.c_ushort, c.c_ushort
        )
        self.free = self.bind("SDL_hid_free_enumeration", None, c.POINTER(DeviceInfo))
        self.open_path = self.bind("SDL_hid_open_path", c.c_void_p, c.c_char_p)
        self.close_device = self.bind("SDL_hid_close", c.c_int, c.c_void_p)
        self.read_timeout = self.bind(
            "SDL_hid_read_timeout", c.c_int, c.c_void_p, c.c_void_p, c.c_size_t, c.c_int
        )
        args = (c.c_int, c.c_void_p, c.c_void_p, c.c_size_t)
        self.get_feature = self.bind("SDL_hid_get_feature_report", *args)
        self.set_feature = self.bind("SDL_hid_send_feature_report", *args)
        if init() < 0:
            raise self.failure("initialize HID")

    def bind(self, name, result, *args):
        func = getattr(self.dll, name)
        func.restype = result
        func.argtypes = args
        return func

    def failure(self, operation):
        return OSError(f"{operation}: {(self.error() or b'unknown error').decode(errors='replace')}")

    def collections(self):
        head = self.enumerate(VENDOR_ID, PUCK_ID)
        devices = []
        try:
            current = head
            while current:
                info = current.contents
                devices.append(Collection(info.path, info.interface_number, info.usage_page, info.usage))
                current = info.next
        finally:
            if head:
                self.free(head)
        return devices

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.exit()


class Puck:
    def __init__(self, api, path):
        self.api = api
        self.handle = api.open_path(path)
        if not self.handle:
            raise api.failure("open Puck HID collection")

    def write(self, report):
        payload = (c.c_ubyte * REPORT_SIZE).from_buffer_copy(report)
        count = self.api.set_feature(self.handle, payload, REPORT_SIZE)
        if count < REPORT_SIZE:
            raise self.api.failure(f"write Puck feature report ({count}/{REPORT_SIZE} bytes)")

    def feature(self):
        payload = (c.c_ubyte * REPORT_SIZE)(1)
        count = self.api.get_feature(self.handle, payload, REPORT_SIZE)
        if not 2 <= count <= REPORT_SIZE:
            raise self.api.failure("read Puck feature report")
        return bytes(payload)

    def read(self, timeout_ms):
        payload = (c.c_ubyte * REPORT_SIZE)()
        count = self.api.read_timeout(self.handle, payload, REPORT_SIZE, timeout_ms)
        if not 0 <= count <= REPORT_SIZE:
            raise self.api.failure("read Puck input report")
        return bytes(payload[:count])

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.api.close_device(self.handle)
