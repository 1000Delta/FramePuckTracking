"""Follow new local SteamVR VRLink sessions for the connected Frame only."""
import hashlib
import os
import re

from windows_hid import steam_file


def headset_id(serial):
    return hashlib.sha256(serial.encode()).hexdigest()


class VRLink:
    def __init__(self, identity, path=None):
        self.identity = identity
        self.path = path or steam_file("steam.exe").parent / "logs/vrserver.txt"
        self.offset = 0
        self.file_id = None
        self.pending = self.matched = self.profile = self.active = False
        self.restore = None
        self.enter = False
        self.next_poll = 0
        self.status = "等待本机下一次 SteamVR 串流"
        try:
            info = self.path.stat()
            self.offset, self.file_id = info.st_size, info.st_ino
        except FileNotFoundError:
            pass

    def observe(self, line):
        if "vrlink: " not in line:
            return
        msg = line.split("vrlink: ", 1)[1]
        if msg.startswith("Starting session with ID:"):
            self.pending = True
            self.matched = self.profile = False
        elif msg.startswith("SVLRoot::Shutdown() start"):
            self.pending = self.active = self.enter = False
            self.status = "等待本机下一次 SteamVR 串流"
        elif self.pending:
            match = re.search(r"Model Number: .*?Serial Number: (\S+)", msg)
            if match:
                self.matched = headset_id(match[1]) == self.identity
            if "Autodetected Headset, using Steam Frame profile" in msg:
                self.profile = True
            if self.matched and self.profile:
                self.pending = False
                self.enter = self.active = True
                self.status = "本机正在向当前头显串流"

    def poll(self, now):
        if now < self.next_poll:
            return
        self.next_poll = now + 1
        try:
            with self.path.open("rb") as source:
                info = os.fstat(source.fileno())
                if info.st_ino != self.file_id or info.st_size < self.offset:
                    self.offset, self.file_id = 0, info.st_ino
                    self.pending = False
                source.seek(self.offset)
                block = source.read(512 * 1024)
                end = block.rfind(b"\n") + 1
                self.offset += end or (len(block) if len(block) == 512 * 1024 else 0)
                for line in block[:end].splitlines():
                    if b"vrlink: " in line:
                        self.observe(line.decode(errors="replace"))
        except OSError:
            self.status = "等待 SteamVR 日志，保持当前输入"

    def manual(self):
        self.enter = False
        self.restore = None

    def command(self, route, busy, method):
        if busy or route in (None, "returning", "preparing"):
            return
        if self.active:
            if self.enter:
                self.enter = False
                if route in ("native_frame", "frame"):
                    self.restore = method
                    return "route_pc"
            elif route != "pc":
                self.restore = None
        elif self.restore:
            previous, self.restore = self.restore, None
            if route == "pc" and previous == method:
                return "route_frame"
