import ctypes
import json
import mmap
import os
import secrets
import struct
import sys
import time
from pathlib import Path


CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FramePuckTracking"
SHORTCUT = CONFIG_DIR / "steam-receiver.json"
CHANNEL = "Local\\FramePuckTracking.Input.v1"
GAMEPAD = struct.Struct("<HBBhhhh")
SAMPLE = struct.Struct("<Id12s")
SIZE = 64
# Bytes 0..15 belong to the bridge, 16..63 to the Steam-launched receiver.
STATE = struct.Struct("<4sId")


def shortcut_id():
    try:
        value = int(os.environ.get("SteamGameId", "0"))
    except ValueError:
        return None
    return value if is_shortcut(value) else None


def is_shortcut(value):
    return isinstance(value, int) and 0 < value < 1 << 64 and value & 0xffffffff == 0x02000000


def saved_shortcut():
    try:
        item = json.loads(SHORTCUT.read_text("utf-8"))
        if is_shortcut(item["id"]) and Path(item["exe"]) == Path(sys.executable):
            return item["id"]
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return library_shortcut()


def library_shortcut():
    # Read the real ID assigned by the signed-in Steam client, even if this
    # shortcut hasn't run yet. Steam owns this file; the bridge only reads it.
    import winreg
    from windows_hid import steam_sdl
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess") as steam:
            account = winreg.QueryValueEx(steam, "ActiveUser")[0]
        path = steam_sdl().parent / "userdata" / str(account) / "config/shortcuts.vdf"
        return shortcut_in_library(path.read_bytes(), sys.executable)
    except (OSError, ValueError, IndexError, struct.error):
        return None


def shortcut_in_library(data, executable):
    stack = [{}]
    at = 0
    while at < len(data):
        kind = data[at]
        at += 1
        if kind == 8:
            item = stack.pop()
            exe = item.get("exe", "")
            if isinstance(exe, str) and Path(exe.strip('"')) == Path(executable) and isinstance(item.get("appid"), int):
                return (item["appid"] << 32) | 0x02000000
            continue
        end = data.index(0, at)
        key = data[at:end].decode("utf-8", "replace").lower()
        at = end + 1
        if kind == 0:
            stack.append({})
        elif kind == 1:
            end = data.index(0, at)
            stack[-1][key] = data[at:end].decode("utf-8", "replace")
            at = end + 1
        elif kind in (2, 7):
            stack[-1][key] = struct.unpack_from("<I" if kind == 2 else "<Q", data, at)[0]
            at += 4 if kind == 2 else 8
        else:
            return None
    return None


def map_gamepad(report, sample):
    buttons, lt, rt, lx, ly, rx, ry = GAMEPAD.unpack(sample)
    # Steam's XInput mapping drives standard controls. Keep Puck-only sensors,
    # grip/pad contacts, Steam button and IMU on the original report.
    origins = ((0x1000,1),(0x2000,2),(0x4000,4),(0x8000,8),
               (0x80,0x20),(0x20,0x40),(0x200,0x200),(2,0x400),(8,0x800),
               (4,0x1000),(1,0x2000),(0x10,0x4000),(0x40,0x8000),(0x100,0x80000))
    bits = int.from_bytes(report[2:6], "little") & ~(0x800000 | 0x8000000)
    for mask, puck in origins:
        bits = (bits | puck) if buttons & mask else (bits & ~puck)
    if lt >= 128:
        bits |= 0x8000000
    if rt >= 128:
        bits |= 0x800000
    return report[:2] + struct.pack("<Ihhhhhh", bits, lt*32767//255, rt*32767//255,
                                    lx, ly, rx, ry) + report[18:]


class InputLease:
    def __init__(self, *, focus_only=False):
        game = saved_shortcut()
        if not game:
            raise OSError("请把本 EXE 添加为非 Steam 游戏，并从 Steam 库启动一次，登记输入接收器。")
        self.memory = mmap.mmap(-1, SIZE, tagname=CHANNEL)
        self.memory[:] = bytes(SIZE)
        self.memory[49] = int(focus_only)
        self.started = time.monotonic()
        self.stopped = False
        self.ticket = secrets.randbelow(2**32-1)+1
        self.heartbeat()
        try:
            os.startfile("steam://rungameid/" + str(game))
        except OSError:
            self.close()
            raise

    def heartbeat(self, a_pressed_at=0.):
        if not self.stopped:
            self.memory[:16] = STATE.pack(b"FPI1", self.ticket, time.monotonic())
            struct.pack_into("<d", self.memory, 56, a_pressed_at)

    def sample(self):
        first = self.memory[16:16+SAMPLE.size]
        sequence, stamp, data = SAMPLE.unpack(first)
        if sequence and not sequence & 1 and time.monotonic() - stamp < .25 and first == self.memory[16:16+SAMPLE.size]:
            return data
        return None

    def receiver_alive(self):
        # A temporary gap releases inputs in the bridge. Only end the lease
        # when the receiver itself stops ticking.
        return time.monotonic() - struct.unpack_from("<d", self.memory, 40)[0] < 10

    def stop(self):
        self.stopped = True
        self.memory[:16] = STATE.pack(b"FPI1", 0, time.monotonic())

    def close(self):
        self.stop()
        self.memory.close()

    @property
    def error(self):
        return {1: "接收器已失去前台焦点。", 2: "检测到多个 XInput 手柄，无法确定要透传的设备。",
                3: "接收器未检测到游戏手柄。请在 Steam 为该快捷方式启用 Steam Input 并选用游戏手柄布局。",
                4: "Steam 输入接收器已关闭。"}.get(self.memory[48])


def receiver(game):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    temporary = SHORTCUT.with_suffix(".tmp")
    temporary.write_text(json.dumps({"id": game, "exe": sys.executable}), encoding="utf-8")
    temporary.replace(SHORTCUT)
    from xaml_host import run
    with mmap.mmap(-1, SIZE, tagname=CHANNEL) as memory:
        ticket = STATE.unpack(memory[:16])[1]
        def requested():
            magic, enabled, stamp = STATE.unpack(memory[:16])
            return magic == b"FPI1" and enabled == ticket and ticket and time.monotonic() - stamp < 3

        if not requested():
            ctypes.windll.user32.MessageBoxW(None, "接收器已登记。可以在控制台选择「发往 Frame」。", "Steam Input", 0x40)
            return
        focus_only = bool(memory[49])
        api = ctypes.WinDLL("XInput1_4")
        user = ctypes.windll.user32
        user.GetForegroundWindow.restype = ctypes.c_void_p
        user.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        last_pad = time.monotonic()
        sequence = 0
        status = ""
        selected = None
        previous = {}
        presses = {}
        source = 0
        choices = []
        def poll(request):
            nonlocal sequence, last_pad, selected, previous, status, choices, source
            if not requested():
                return None
            if request.get("action") == "return":
                memory[48] = 4
                return None
            if "slot" in request:
                source = int(request["slot"])
                selected = source - 1 if source else None
            now = time.monotonic()
            struct.pack_into("<d", memory, 40, now)
            pid = ctypes.c_ulong()
            user.GetWindowThreadProcessId(user.GetForegroundWindow(), ctypes.byref(pid))
            if focus_only:
                foreground = pid.value == os.getpid()
                pad = foreground and any(api.XInputGetState(i, ctypes.create_string_buffer(16)) == 0
                                         for i in range(4))
                memory[50] = 2 if pad else 1 if foreground else 0
                status = ("前台 · 已检测到 XInput，输入仅由原生 SC 转发。" if pad else
                          "前台 · 等待 Steam 游戏手柄布局。" if foreground else
                          "窗口已失焦，PC 可能恢复桌面操作。")
                return dict(status=status, choices=[], slot=0, focusOnly=True)
            if pid.value != os.getpid():
                status = "等待接收窗口回到前台…"
                struct.pack_into("<I", memory, 16, 0)
                previous.clear()
                presses.clear()
            else:
                pads = {}
                for index in range(4):
                    data = ctypes.create_string_buffer(16)
                    if api.XInputGetState(index, data) == 0:
                        pads[index] = data.raw[4:]
                choices = [index+1 for index in pads]
                if len(pads) > 1:
                    now_a = struct.unpack_from("<d", memory, 56)[0]
                    for index, reading in pads.items():
                        if index in previous:
                            old = int.from_bytes(previous[index][:2], "little")
                            new = int.from_bytes(reading[:2], "little")
                            if new & ~old or any(a >= 128 > b for a,b in zip(reading[2:4],previous[index][2:4])):
                                presses[index] = now
                    if selected is None and .08 < now-now_a < .35:
                        matches = [i for i in pads if abs(presses.get(i, 0)-now_a) < .15]
                        if len(matches) == 1:
                            selected = matches[0]
                    if selected is None:
                        status = "请按一下 Steam Controller 的 A 键，或选择输入槽位。"
                elif len(pads) == 1 and selected is None:
                    selected = next(iter(pads))
                previous = pads
                if selected in pads:
                    sequence += 2
                    struct.pack_into("<I", memory, 16, sequence-1)
                    struct.pack_into("<d12s", memory, 20, now, pads[selected])
                    struct.pack_into("<I", memory, 16, sequence)
                    last_pad = now
                    status = f"Steam Input 已连接 · XInput {selected+1}"
                elif sequence:
                    struct.pack_into("<I", memory, 16, 0)
                    status = "等待已选手柄重新连接…"
                elif now-last_pad > (60 if pads else 15):
                    memory[48] = 3
                    return None
            return dict(status=status, choices=choices, slot=source, focusOnly=False)

        try:
            run(poll, receiver=True)
        finally:
            if requested() and not memory[48]:
                memory[48] = 4
