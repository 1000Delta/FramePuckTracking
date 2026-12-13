import struct
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import frame_pairing as pairing
from desktop import NATIVE, Window
from desktop_backend import ControllerWorker
from input_route import GAMEPAD, InputLease, SAMPLE, SIZE, map_gamepad, shortcut_in_library


class PairRouteTests(unittest.TestCase):
    def test_pc_streaming_marks_controls_for_model_only(self):
        app = Window.__new__(Window)
        app.worker = ControllerWorker(None)
        app.link = Mock()
        app.link.cancel.is_set.return_value = False
        app.native = app.lease = app.route_ack = None
        app.closing = False
        app.route = "pc"
        app.sync_route()
        for kind in (0x42, 0x45, 0x47):
            data = bytes([kind]) + bytes(range(1,46))
            sample = app.worker.tracking_report(data, b"slot")
            self.assertEqual(sample, bytes([kind | 128]) + data[1:])
        app.link.cancel.set()
        app.link.cancel.is_set.return_value = True
        app.sync_route()
        self.assertIsNone(app.worker.tracking_report(data, b"slot"))
        app.link.commands.put.assert_not_called()

    def test_focus_receiver_never_forwards_or_stops_native_route(self):
        app = Window.__new__(Window)
        app.worker = ControllerWorker(None)
        app.link = Mock()
        app.link.cancel.is_set.return_value = False
        app.pending = app.route_ack = app.lease = None
        app.native = Mock()
        app.route = "native_frame"
        app.closing = False
        with patch("desktop.InputLease") as factory:
            lease = factory.return_value
            lease.error = None
            lease.memory = bytearray(SIZE)
            app.dispatch({"action":"focus_receiver"})
            factory.assert_called_once_with(focus_only=True)
            for state in (2, 0, 1):
                lease.memory[50] = state
                app.sync_route()
                self.assertIsNone(app.worker.input_receiver)
                self.assertIs(app.worker.native_overlay, app.native)
            lease.error = "closed"
            app.sync_route()
            lease.close.assert_called_once()
            lease.sample.assert_not_called()
            app.link.commands.put.assert_not_called()
            app.native.cancel.set.assert_not_called()

    def test_native_route_uses_only_native_receiver_and_waits_for_shutdown(self):
        window = Mock()
        window.link.cancel.is_set.return_value = False
        window.closing = False
        window.route, window.route_ack = "preparing", None
        window.native = window.lease = None
        window.mode = "auto"
        window.input_method = NATIVE
        window.focus_note = ""
        window.worker = ControllerWorker(None)
        window.worker.sample_time = 0
        window.stop_route.side_effect = lambda: Window.stop_route(window)
        with patch("desktop.NativeRoute") as receiver, patch("desktop.InputLease") as generic:
            native = receiver.return_value
            native.is_alive.return_value = True
            native.ready.is_set.return_value = False
            Window.sync_route(window)
            native.start.assert_called_once()
            window.link.commands.put.assert_not_called()
            native.ready.is_set.return_value = True
            Window.sync_route(window)
            window.link.commands.put.assert_called_once_with("route_native_active")
            self.assertIsNone(window.worker.native_overlay)
            window.route, window.route_ack = "native_frame", None
            Window.sync_route(window)
            self.assertIs(window.worker.native_overlay, native)
            self.assertIsNone(window.worker.input_receiver)
            window.route, window.route_ack = "returning", None
            Window.sync_route(window)
            self.assertIsNone(window.worker.native_overlay)
            native.cancel.set.assert_called_once()
            self.assertIsNone(window.route_ack)
            native.is_alive.return_value = False
            Window.sync_route(window)
            window.link.commands.put.assert_called_with("route_restored")
            generic.assert_not_called()

    def test_native_overlay_requires_live_matching_slot_and_never_maps_xinput(self):
        worker = ControllerWorker(None)
        native = worker.native_overlay = Mock(slot=b"slot1")
        native.ready.is_set.return_value = True
        native.cancel.is_set.return_value = False
        native.is_alive.return_value = True
        for kind, size in ((0x42, 54), (0x45, 46), (0x47, 46)):
            report = bytes([kind]) + bytes(range(1, size))
            self.assertEqual(worker.tracking_report(report, b"slot1"), report[:46])
            self.assertIsNone(worker.tracking_report(report, b"slot2"))
        for signal, invalid in ((native.ready.is_set, False), (native.cancel.is_set, True),
                                (native.is_alive, False)):
            signal.return_value = invalid
            self.assertIsNone(worker.tracking_report(report, b"slot1"))
            signal.return_value = not invalid

    def test_quiet_receiver_keeps_frame_selected_until_heartbeat_expires(self):
        window = Mock()
        window.route = "frame"
        window.closing = False
        window.link.cancel.is_set.return_value = False
        lease = InputLease.__new__(InputLease)
        lease.memory = bytearray(SIZE)
        lease.stopped, lease.ticket = False, 1
        window.lease, window.worker.a_pressed_at = lease, 0.
        with patch("input_route.time.monotonic", return_value=100):
            struct.pack_into("<d", lease.memory, 40, 99.9)
            self.assertIsNone(lease.sample())
            Window.sync_route(window)
            window.link.commands.put.assert_not_called()
            self.assertIs(window.worker.input_receiver, lease)
            SAMPLE.pack_into(lease.memory, 16, 2, 99.99, bytes(12))
            self.assertEqual(lease.sample(), bytes(12))
            struct.pack_into("<d", lease.memory, 40, 89.)
            Window.sync_route(window)
            window.link.commands.put.assert_called_once_with("route_pc")

    def test_devkit_approval_and_refusal(self):
        posted = []
        class Server(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"login":"steamos"}')
            def do_POST(self):
                posted.append(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(200 if len(posted) == 1 else 403)
                self.end_headers()
        with HTTPServer(("127.0.0.1", 0), Server) as http, TemporaryDirectory() as directory:
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            request = pairing.devkit_request
            cancel = threading.Event()
            def local(host, path, body, flag):
                return request(host, path, body, flag, http.server_port)
            try:
                with patch.object(pairing, "devkit_request", local), patch.object(pairing, "ensure_key", return_value="TEST"), patch.object(pairing, "wait_for_sshd"):
                    notify = lambda msg: None
                    login, identity = pairing.pair_devkit("127.0.0.1", "steamos", cancel, notify, Path(directory)/"key")
                    self.assertEqual(login, "steamos")
                    self.assertIn("IdentitiesOnly=yes", identity)
                    self.assertTrue(posted[0].startswith(b"ssh-rsa TEST FramePuck@"))
                    self.assertTrue(posted[0].strip().endswith(pairing.REGISTER_TOKEN.encode()))
                    with self.assertRaisesRegex(ValueError, "配对未获批准"):
                        pairing.pair_devkit("127.0.0.1", "steamos", cancel, notify, Path(directory)/"key")
            finally:
                http.shutdown()
                thread.join()

    def test_mapped_xinput_replaces_physical_buttons_and_preserves_sensor_clock(self):
        original = bytearray(54)
        original[2:6] = (1 | 0x20000).to_bytes(4, "little")
        original[30:46] = bytes(range(16))
        result = map_gamepad(bytes(original), GAMEPAD.pack(0x2000, 0, 255, -2, 3, -4, 5))
        self.assertEqual(int.from_bytes(result[2:6],"little"), 2 | 0x20000 | 0x800000)
        self.assertEqual(result[30:46], original[30:46])
        self.assertEqual(int.from_bytes(result[10:12],"little",signed=True), -2)

    def test_shortcut_matches_exact_executable(self):
        item = b'\0shortcuts\0\x000\0\x02appid\0\x01\x02\x03\x89\x01exe\0"C:\\App.exe"\0\x08\x08'
        self.assertEqual(shortcut_in_library(item,r"C:\App.exe"), 0x8903020102000000)
        self.assertIsNone(shortcut_in_library(item,r"C:\Other.exe"))
