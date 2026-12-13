import socket
import threading
import time
import unittest
from unittest.mock import Mock

from desktop_backend import ControllerWorker

from bridge import (
    ControllerSession,
    FramedSocket,
    MAGIC,
    feature_report,
    motion_report,
    serve_controller,
    setting_report,
)


class FakePuck:
    def __init__(self):
        self.last = 0
        self.brightness = 17
        self.imu = 0
        self.tick = 100
        self.writes = []

    def write(self, data):
        self.writes.append(data)
        self.last = data[1]
        if data[1] == 0x87 and data[3] == 0x24:
            self.brightness = data[4]
        if data[1] == 0x87 and data[3] == 0x30:
            self.imu = data[4]

    def feature(self):
        if self.last == 0x89:
            return feature_report(0x89, (0x24, self.brightness, 0))
        return feature_report(0xAE, (1, *b"SC26TEST1234567890", 0, 0))

    def read(self, timeout_ms):
        time.sleep(timeout_ms / 1000)
        self.tick += 100 if self.imu else 0
        return bytes((0x42, 1)) + bytes([0xFF] * 28) + self.tick.to_bytes(4, "little") + bytes(20)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class BridgeTests(unittest.TestCase):
    def test_tracking_stream_shows_native_press_and_release_then_neutralizes_on_pc(self):
        worker = ControllerWorker(None)
        native = Mock(slot=b"puck")
        native.ready.is_set.return_value = native.is_alive.return_value = True
        native.cancel.is_set.return_value = False
        pressed = FakePuck().read(0)
        released = pressed[:2] + bytes(28) + pressed[30:]
        samples = iter([(None, pressed), (native, pressed), (native, released), (None, pressed)])
        device = FakePuck()
        remaining = 4

        def read(_):
            nonlocal remaining
            remaining -= 1
            worker.native_overlay, data = next(samples)
            return data

        device.read = read
        with socket.create_server(("127.0.0.1", 0)) as listener, \
                socket.create_connection(listener.getsockname()) as client:
            connection, _ = listener.accept()
            with connection:
                wire = FramedSocket(client)
                wire.send(b"H", MAGIC)
                serve_controller(connection, lambda: device, keep_running=lambda: remaining > 0,
                                 routed_report=lambda data: worker.tracking_report(data, b"puck"))
                self.assertEqual(wire.receive(1), (b"H", MAGIC))
                for expected in (released, pressed, released, released):
                    self.assertEqual(wire.receive(1), (b"r", expected[:46]))

    def test_padded_windows_reports_keep_the_sensor_clock(self):
        report = FakePuck().read(0)
        self.assertEqual(motion_report(report + bytes(10)), report)
        self.assertIsNone(motion_report(report + bytes(11)))
        self.assertIsNone(motion_report(b"\x41" + bytes(53)))

    def test_setting_control_requires_a_baseline_and_only_accepts_tracking_settings(self):
        device = FakePuck()
        with ControllerSession(device) as session:
            with self.assertRaisesRegex(OSError, "original IR brightness"):
                session.write(setting_report(0x24, 50))
            with self.assertRaisesRegex(OSError, "unsupported"):
                session.write(setting_report(0x25, 50))
            session.write(setting_report(0x30, 0))
            self.assertEqual(device.writes, [])

    def test_frame_messages_preserve_partial_payloads(self):
        reader, writer = socket.socketpair()
        with reader, writer:
            wire = FramedSocket(reader)
            writer.sendall(b"H")
            self.assertIsNone(wire.receive(1))
            writer.sendall(b"\x04SC")
            self.assertIsNone(wire.receive(1))
            writer.sendall(b"P1G\0")
            self.assertEqual(wire.receive(1), (b"H", MAGIC))
            self.assertEqual(wire.receive(0), (b"G", b""))

    def test_ssh_drop_restores_puck_and_samples_have_neutral_controls(self):
        device = FakePuck()
        errors = []
        with socket.create_server(("127.0.0.1", 0)) as listener:
            with socket.create_connection(listener.getsockname()) as client:
                connection, _ = listener.accept()

                def run():
                    with connection:
                        try:
                            serve_controller(connection, lambda: device)
                        except (EOFError, ConnectionError):
                            pass
                        except Exception as error:
                            errors.append(error)

                worker = threading.Thread(target=run, daemon=True)
                worker.start()
                wire = FramedSocket(client)

                def expect(kind):
                    deadline = time.monotonic() + 1
                    while (remaining := deadline - time.monotonic()) > 0:
                        message = wire.receive(remaining)
                        if message and message[0] == kind:
                            return message[1]
                    self.fail(f"no {kind!r} bridge reply")

                wire.send(b"H", MAGIC)
                self.assertEqual(expect(b"H"), MAGIC)
                wire.send(b"S", feature_report(0x89, (0x24, 0, 0)))
                expect(b"s")
                wire.send(b"G")
                self.assertEqual(expect(b"g")[4], 17)
                wire.send(b"S", setting_report(0x24, 50))
                expect(b"s")
                wire.send(b"S", setting_report(0x30, 0x18))
                expect(b"s")
                report = expect(b"r")
                self.assertEqual(len(report), 46)
                self.assertEqual(report[2:30], bytes(28))
                self.assertNotEqual(report[30:34], bytes(4))
                self.assertEqual(device.brightness, 50)
            worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(device.brightness, 17)
        self.assertEqual(device.imu, 0)
