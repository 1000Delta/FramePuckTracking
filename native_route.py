"""Forward a PC Puck slot to a temporary native Steam Controller on Frame."""
import ctypes
import errno
import os
import secrets
import select
import shlex
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

from bridge import feature_report, pick_collection, query
from frame.native_probe import packet, send
from windows_hid import Puck, SdlHid, steam_sdl


def relay(stream, device, cancel, ready, duration=None):
    stream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    counts = Counter()
    cached = None
    settings = {}
    started = last_input = time.monotonic()
    opened = False
    while not cancel.is_set():
        now = time.monotonic()
        if duration is not None and now - started >= duration:
            break
        if now - last_input > 5:
            raise OSError("Puck 输入已中断，请唤醒手柄后重试。")
        if duration is None and not ready.is_set() and now - started > 30:
            raise OSError("Frame 未打开原生手柄，请检查 Steam 是否正在运行。")
        if select.select([stream], [], [], 0)[0]:
            msg = packet(stream)
            if msg[:1] in (b"O", b"E"):
                if msg == b"E\x04":
                    opened = True
                counts[(msg[:1].decode(), msg[1:2].hex())] += 1
            else:
                kind, req, number, typ = struct.unpack_from("<IIBB", msg)
                error = errno.EIO
                if kind == 13:
                    length, = struct.unpack_from("<H", msg, 10)
                    data = msg[12:12+length]
                    cached = None
                    counts[("set", number, typ, data[:2].hex())] += 1
                    if (typ == 0 and number == 1 and len(data) >= 3 and data[0] == 1
                            and data[2] <= len(data)-3):
                        opcode, payload = data[1], data[3:3+data[2]]
                        if opcode in (0x83, 0x89, 0xae):
                            try:
                                reply = bytearray(query(device, opcode, payload))
                                if opcode == 0x89:
                                    for i in range(3, min(len(reply)-2, 3+reply[2]), 3):
                                        if reply[i] in settings:
                                            reply[i+1:i+3] = settings[reply[i]]
                                cached = bytes(reply)
                                error = 0
                            except OSError:
                                pass
                        elif opcode == 0x87 and len(payload) % 3 == 0:
                            for i in range(0, len(payload), 3):
                                settings[payload[i]] = payload[i+1:i+3]
                            error = 0
                        elif opcode == 0x81 and not payload:
                            # The virtual slot never publishes a desktop keyboard or mouse.
                            error = 0
                        elif opcode == 0xed and payload.endswith(b"\0"):
                            # The virtual wired controller has no wireless pairing records.
                            empty_slot = payload[:-1] in (b"esb/bond", b"esb/bond_2")
                            cached = feature_report(opcode, bytes(24) if empty_slot else b"")
                            error = 0
                    send(stream, b"S" + struct.pack("<IH", req, error))
                elif kind == 9:
                    counts[("get", number, typ)] += 1
                    data = cached if typ == 0 and number == 1 and cached else b""
                    send(stream, b"G" + struct.pack("<IHH", req, 0 if data else error, len(data)) + data)
        data = device.read(4)
        if data and data[0] in (0x42, 0x45, 0x44, 0x79, 0x43, 0x7b):
            sizes = {0x42:54, 0x45:46, 0x44:6, 0x79:2, 0x43:15, 0x7b:13}
            send(stream, b"I" + data[:sizes[data[0]]])
            counts[("input", hex(data[0]))] += 1
            if data[0] in (0x42, 0x45):
                last_input = time.monotonic()
                if opened:
                    ready.set()
    send(stream, b"Q")
    return counts


class NativeRoute(threading.Thread):
    def __init__(self, context, slot=None):
        super().__init__(daemon=True)
        self.context = context
        self.slot = slot
        self.cancel = threading.Event()
        self.ready = threading.Event()
        self.error = ""

    def run(self):
        try:
            with SdlHid(steam_sdl()) as api:
                # Tracking may start after the native relay chose its own slot.
                self.slot = self.slot or pick_collection(api, None)
                with Puck(api, self.slot) as device:
                    descriptor = ctypes.create_string_buffer(4096)
                    read = api.bind("SDL_hid_get_report_descriptor", ctypes.c_int,
                                    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t)
                    size = read(device.handle, descriptor, len(descriptor))
                    if not 0 < size <= len(descriptor):
                        raise api.failure("read Puck descriptor")
                    self.connect(device, descriptor.raw[:size])
        except (OSError, ValueError, EOFError, subprocess.SubprocessError, struct.error) as exc:
            if not self.cancel.is_set():
                self.error = str(exc) or "原生输入通道已断开。"

    def connect(self, device, descriptor):
        args, login_env, cwd, script = self.context
        token = secrets.token_hex(16)
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(.2)
            args = args.copy()
            args[args.index("-R")+1] = f"127.0.0.1:28165:127.0.0.1:{listener.getsockname()[1]}"
            helper = shlex.join(["/usr/bin/python3", "-IB", script, "28165", token, "wired"])
            drop = 'exec 3<>/dev/uhid; u=$1; g=$2; shift 2; exec /usr/bin/setpriv --reuid="$u" --regid="$g" --init-groups --no-new-privs "$@"'
            command = ('if test -w /dev/uhid; then exec 3<>/dev/uhid; exec ' + helper +
                       '; else exec sudo -S -p ' + shlex.quote("FRAME_PUCK_SUDO\n") +
                       ' /bin/sh -ec ' + shlex.quote(drop) +
                       ' frame-puck "$(id -u)" "$(id -g)" ' + helper + '; fi')
            askpass = Path(getattr(sys, "_MEIPASS", Path(__file__).parent / "build")) / "FrameAskPass.exe"
            diagnostics = []
            with tempfile.TemporaryDirectory(prefix="frame-puck-native-") as lifetime:
                marker = Path(lifetime) / "active"
                marker.mkdir()
                env = dict(login_env or os.environ, FRAME_PUCK_AUTH_LIFETIME=str(marker),
                           FRAME_PUCK_AUTH_TARGET=(login_env or {}).get("FRAME_PUCK_AUTH_TARGET", args[-1]))
                proc = subprocess.Popen(args + [command], env=env, cwd=cwd, stdin=subprocess.PIPE,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                        creationflags=subprocess.CREATE_NO_WINDOW)

                def read_errors():
                    for raw in proc.stderr:
                        line = raw.decode("utf8", "replace").strip()
                        if line == "FRAME_PUCK_SUDO" and not self.cancel.is_set():
                            # The dialog writes directly into SSH. The app never stores the password.
                            try:
                                result = subprocess.run([str(askpass), "Frame UHID sudo password:"],
                                    env=env, stdout=proc.stdin, creationflags=subprocess.CREATE_NO_WINDOW)
                                if result.returncode == 0:
                                    continue
                            except OSError:
                                pass
                            diagnostics.append("原生手柄授权已取消。")
                            proc.terminate()
                            return
                        elif line:
                            diagnostics[:] = [line]

                reader = threading.Thread(target=read_errors, daemon=True)
                reader.start()
                try:
                    deadline = time.monotonic() + 120
                    while not self.cancel.is_set():
                        if proc.poll() is not None:
                            reader.join(.3)
                            raise OSError(diagnostics[-1] if diagnostics else "原生手柄 SSH 会话结束。")
                        if time.monotonic() >= deadline:
                            raise TimeoutError("等待头显授权超时，请重试。")
                        try:
                            conn, _ = listener.accept()
                        except TimeoutError:
                            continue
                        with conn:
                            conn.settimeout(3)
                            if not secrets.compare_digest(packet(conn), token.encode()):
                                continue
                            send(conn, descriptor)
                            relay(conn, device, self.cancel, self.ready)
                        break
                finally:
                    # Removing this empty marker directory closes any active password dialog.
                    marker.rmdir()
                    try:
                        proc.wait(timeout=.6)
                    except subprocess.TimeoutExpired:
                        proc.terminate()
                        proc.wait()
                    reader.join(2)
                    proc.stdin.close()
                    proc.stderr.close()


