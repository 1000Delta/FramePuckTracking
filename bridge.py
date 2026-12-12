import argparse
import select
import socket
import sys
import time
from pathlib import Path

from windows_hid import Puck, SdlHid, steam_sdl


PORT = 28164
MAGIC = b"SCP1"
REPORT_SIZE = 64


def feature_report(opcode, payload):
    return bytes((1, opcode, len(payload), *payload)).ljust(REPORT_SIZE, b"\0")


def setting_report(setting, value):
    return feature_report(0x87, (setting, value, 0))


def motion_report(packet):
    if not packet or packet[0] not in (0x42, 0x45, 0x47):
        return None
    lengths = (46,) if packet[0] == 0x47 else (46, 54)
    if len(packet) not in lengths:
        # Windows HID reads can be padded to the collection's maximum input report size.
        if len(packet) != REPORT_SIZE or any(packet[lengths[-1]:]):
            return None
        packet = packet[:lengths[-1]]
    return packet


def sensor_tick(packet):
    return int.from_bytes(packet[32:34] if packet[0] == 0x47 else packet[30:34], "little")


def query(device, opcode, payload):
    device.write(feature_report(opcode, payload))
    last_error = None
    for _ in range(20):
        try:
            reply = device.feature()
        except OSError as error:
            last_error = error
        else:
            if reply[1] == opcode:
                return reply
        time.sleep(0.02)
    raise OSError(f"no response to feature query 0x{opcode:02x}") from last_error


def identify(device):
    reply = query(device, 0xAE, (1,))
    serial = reply[4:23].split(b"\0", 1)[0]
    if reply[:4] != b"\x01\xae\x14\x01" or len(serial) < 8 or any(
        character not in b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ" for character in serial
    ):
        raise OSError("Puck responded without a valid controller serial. Wake the controller.")
    return serial.decode("ascii")


def pick_collection(api, requested):
    candidates = [entry for entry in api.collections() if entry.controller_slot]
    if requested:
        candidates = [entry for entry in candidates if entry.path.lower() == requested.encode().lower()]
    if not candidates:
        raise OSError("No matching Puck HID collections. Plug in the Puck and run list.")
    active = []
    inaccessible = []
    for entry in candidates:
        try:
            with Puck(api, entry.path) as device:
                deadline = time.monotonic() + 0.12
                while time.monotonic() < deadline:
                    if motion_report(device.read(12)) is not None:
                        active.append(entry.path)
                        break
        except OSError as error:
            inaccessible.append(error)
    if not active:
        if len(inaccessible) == len(candidates):
            raise OSError(f"Every matching Puck slot was inaccessible: {inaccessible[0]}")
        raise OSError("Puck is present, but no controller is sending input. Wake it in Puck mode (white LED).")
    if len(active) > 1:
        raise OSError("Multiple Puck controller slots are active. Select one with --path from list.")
    return active[0]


class ControllerSession:
    def __init__(self, device):
        self.device = device
        self.original_ir = None
        self.ir_changed = False
        self.imu_changed = False

    def read(self, timeout_ms):
        return motion_report(self.device.read(timeout_ms))

    def feature(self):
        reply = self.device.feature()
        if not self.ir_changed and reply[:4] == b"\x01\x89\x03\x24" and reply[4] <= 100 and not reply[5]:
            self.original_ir = reply[4]
        return reply

    def write(self, report):
        if report in (feature_report(0xAE, (1,)), feature_report(0x89, (0x24, 0, 0))):
            self.device.write(report)
            return
        if report == setting_report(0x24, report[4]) and report[4] <= 100:
            if self.original_ir is None:
                raise OSError("read the original IR brightness before changing it")
            self.ir_changed = self.ir_changed or report[4] != self.original_ir
            self.device.write(report)
            self.ir_changed = report[4] != self.original_ir
            return
        if report in (setting_report(0x30, 0), setting_report(0x30, 0x18)):
            if report[4] == 0 and not self.imu_changed:
                return
            self.imu_changed = self.imu_changed or report[4] != 0
            self.device.write(report)
            self.imu_changed = report[4] != 0
            return
        raise OSError("unsupported Puck feature command")

    def restore(self):
        settings = []
        if self.ir_changed:
            settings.append((0x24, self.original_ir))
        if self.imu_changed:
            settings.append((0x30, 0))
        for setting, value in settings:
            try:
                self.write(setting_report(setting, value))
            except OSError as error:
                print(f"Could not restore controller setting 0x{setting:02x}: {error}", file=sys.stderr)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.restore()


class FramedSocket:
    def __init__(self, connection):
        self.connection = connection
        self.buffer = bytearray()

    def send(self, kind, payload=b""):
        if len(payload) > REPORT_SIZE:
            raise ValueError("bridge message exceeds 64 bytes")
        self.connection.sendall(kind + bytes((len(payload),)) + payload)

    def receive(self, timeout):
        if len(self.buffer) < 2 or len(self.buffer) < self.buffer[1] + 2:
            if not select.select([self.connection], [], [], timeout)[0]:
                return None
            data = self.connection.recv(4096)
            if not data:
                raise EOFError("Frame disconnected")
            self.buffer.extend(data)
        if len(self.buffer) < 2:
            return None
        length = self.buffer[1]
        if length > REPORT_SIZE:
            raise ValueError("invalid bridge message length")
        if len(self.buffer) < length + 2:
            return None
        record = bytes(self.buffer[:length + 2])
        del self.buffer[:length + 2]
        return record[:1], record[2:]


def serve_controller(connection, open_controller, keep_running=lambda: True, on_ready=lambda: None,
                     on_brightness=lambda value: None, routed_report=lambda report: None):
    connection.settimeout(1)
    connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    wire = FramedSocket(connection)
    deadline = time.monotonic() + 2
    while (remaining := deadline - time.monotonic()) > 0:
        hello = wire.receive(remaining)
        if hello is not None:
            break
    else:
        raise TimeoutError("Frame did not send its bridge handshake")
    if hello != (b"H", MAGIC):
        raise ValueError("unsupported Frame bridge protocol")
    with open_controller() as device, ControllerSession(device) as session:
        wire.send(b"H", MAGIC)
        on_ready()
        last_report = time.monotonic()
        while keep_running():
            request = wire.receive(0)
            if request is not None:
                kind, payload = request
                try:
                    if kind == b"S" and len(payload) == REPORT_SIZE:
                        session.write(payload)
                        wire.send(b"s")
                    elif kind == b"G" and not payload:
                        reply = session.feature()
                        wire.send(b"g", reply)
                        if reply[:4] == b"\x01\x89\x03\x24" and reply[4] <= 100 and not reply[5]:
                            on_brightness(reply[4])
                    else:
                        raise ValueError("invalid bridge request")
                except OSError as error:
                    wire.send(b"e", str(error).encode(errors="replace")[:REPORT_SIZE])
            report = session.read(4)
            if report is not None:
                last_report = time.monotonic()
                routed = routed_report(report)
                if routed is None:
                    clock_offset = 32 if report[0] == 0x47 else 30
                    report = report[:2] + bytes(clock_offset - 2) + report[clock_offset:46]
                else:
                    report = routed
                wire.send(b"r", report)
            elif time.monotonic() - last_report > 2:
                raise OSError("Puck stopped reporting input. Wake the controller to reconnect.")


def probe(device, seconds, brightness):
    print(f"Controller responded ({identify(device)[-4:]}). Move it while sampling.", flush=True)
    with ControllerSession(device) as session:
        query(session, 0x89, (0x24, 0, 0))
        session.write(setting_report(0x24, brightness))
        reply = query(session, 0x89, (0x24, 0, 0))
        if reply[:6] != bytes((1, 0x89, 3, 0x24, brightness, 0)):
            raise OSError("IR brightness readback did not match the requested value")

        def sample(duration):
            count = 0
            ticks = set()
            deadline = time.monotonic() + duration
            while time.monotonic() < deadline:
                if packet := session.read(12):
                    count += 1
                    ticks.add(sensor_tick(packet))
            return count, len(ticks)

        _, baseline_ticks = sample(0.35)
        if baseline_ticks < 2:
            session.write(setting_report(0x30, 0x18))
        count, ticks = sample(seconds)
        print(f"IR brightness read back as {brightness}. Input reports: {count}. Distinct IMU ticks: {ticks}.")
        if ticks < 10:
            raise OSError("Puck did not stream changing IMU timestamps")


def main():
    parser = argparse.ArgumentParser(description="Steam Controller Puck bridge for Steam Frame")
    parser.add_argument("action", choices=("list", "probe", "serve"))
    parser.add_argument("--sdl", type=Path, help="override the path to Steam's SDL3.dll")
    parser.add_argument("--path", help="select a Puck vendor HID collection shown by list")
    parser.add_argument("--seconds", type=float, default=3, help="duration of the IMU probe")
    parser.add_argument("--brightness", type=int, default=50, help="temporary IR brightness during probe")
    args = parser.parse_args()
    if not 0.5 <= args.seconds <= 30 or not 1 <= args.brightness <= 100:
        parser.error("use --seconds 0.5–30 and --brightness 1–100")
    try:
        with SdlHid(args.sdl or steam_sdl()) as api:
            if args.action == "list":
                entries = api.collections()
                for entry in entries:
                    print(f"{entry.interface:2} {entry.usage_page:04x}:{entry.usage:04x} "
                          f"{'slot' if entry.controller_slot else 'other':5} {entry.path.decode()}")
                if not entries:
                    print("No Steam Controller Puck detected.")
                    return 2
            elif args.action == "probe":
                with Puck(api, pick_collection(api, args.path)) as device:
                    probe(device, args.seconds, args.brightness)
            else:
                with socket.create_server(("127.0.0.1", PORT), backlog=1) as listener:
                    print(f"Waiting for Frame SSH forwarding on 127.0.0.1:{PORT}.", flush=True)
                    last_message = None
                    while True:
                        connection, _ = listener.accept()
                        with connection:
                            try:
                                serve_controller(connection, lambda: Puck(api, pick_collection(api, args.path)))
                            except (OSError, EOFError, ValueError) as error:
                                message = str(error)
                                if message != last_message:
                                    print(f"Session ended: {message}", file=sys.stderr, flush=True)
                                last_message = message
        return 0
    except KeyboardInterrupt:
        return 130
    except (OSError, AttributeError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
