import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from frame import setup_frame


class FrameSetupTests(unittest.TestCase):
    def test_only_stock_background_process_with_actual_kernel_lock_can_yield(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(setup_frame, "BASE", Path(tmp)), \
                patch.object(setup_frame.os, "getuid", return_value=Path(tmp).stat().st_uid, create=True), \
                patch.object(setup_frame.os, "makedev", return_value=2056, create=True):
            stock = Path(tmp) / "app/controller-utils"
            stock.parent.mkdir()
            stock.touch()
            proc = Path(tmp) / "2690"
            (proc / "fdinfo").mkdir(parents=True)
            (proc / "exe").hardlink_to(stock)
            command = proc / "cmdline"
            command.write_bytes(b"controller-utils\0--background\0")
            lock = Mock(st_dev=2056, st_ino=10758535)
            info = proc / "fdinfo/18"
            record = "lock:\t1: FLOCK  ADVISORY  WRITE 2690 08:08:10758535 0 EOF\n"
            info.write_text(record)
            self.assertTrue(setup_frame.is_background_owner(proc, lock))
            for bogus in (record.replace("2690", "1234"), record.replace("10758535", "1"), ""):
                info.write_text(bogus)
                self.assertFalse(setup_frame.is_background_owner(proc, lock))
            info.write_text(record)
            command.write_bytes(b"controller-utils\0--show\0")
            self.assertFalse(setup_frame.is_background_owner(proc, lock))
            command.write_bytes(b"controller-utils\0--background\0")
            (proc / "exe").unlink()
            (proc / "exe").touch()
            self.assertFalse(setup_frame.is_background_owner(proc, lock))

    def test_probe_distinguishes_missing_incompatible_and_ready(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(setup_frame, "BASE", Path(folder)), \
                contextlib.redirect_stdout(io.StringIO()):
            base = Path(folder) / "controller-utils"
            base.mkdir()
            setup_frame.BASE = base
            app = base / "app"
            self.assertEqual(setup_frame.inspect_app(), "install")
            app.mkdir()
            release = app / "release.json"
            release.write_text('{"version":"0.5.0"}')
            self.assertEqual(setup_frame.inspect_app(), "blocked")
            release.write_text('{"version":"0.4.2"}')
            self.assertEqual(setup_frame.inspect_app(), "install")
            (app / "optical").mkdir()
            for name in ("frame_camera_runtime.py", "frame_camera_hook.so", "frame_input_hook.so"):
                (app / "optical" / name).touch()
            (app / "controller-utils").touch(mode=0o755)
            (base / "app-data").mkdir()
            (base / "app-data/camera-calibration.json").touch()
            self.assertEqual(setup_frame.inspect_app(), "install")
            (app / "optical/frame_camera_runtime.py").write_text("pass")
            (base / "app-data/camera-calibration.json").write_text('{"device":"frame","rig":[1]}')
            driver = base / "native-driver/bin/linuxarm64/driver_controllerutils_native.so"
            driver.parent.mkdir(parents=True)
            import struct
            binary = bytearray(120)
            binary[:6] = b"\x7fELF\x02\x01"
            struct.pack_into("<H", binary, 18, 183)
            struct.pack_into("<Q", binary, 32, 64)
            struct.pack_into("<HH", binary, 54, 56, 1)
            for path in (app / "controller-utils", base / "controller-utils", driver,
                         app / "optical/frame_camera_hook.so", app / "optical/frame_input_hook.so"):
                path.write_bytes(binary)
                path.chmod(0o755)
            units = Path(folder) / "systemd/user"
            for path, token in [(units / "steamvr.service.d/90-controller-utils-camera.conf", "camera-hook.env"),
                                (units / "controller-utils-camera-environment.service", "frame_camera_environment.py"),
                                (units / "steam.service.d/90-controller-utils-input.conf", "input-hook.env"),
                                (app / "frame_camera_environment.py", "LD_PRELOAD"),
                                (base / "app-data/camera-hook.env", "frame_camera_hook.so"),
                                (base / "app-data/input-hook.env", "frame_input_hook.so")]:
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text(token)
            self.assertEqual(setup_frame.inspect_app(), "ready")
            (base / "app-data/input-hook.env").unlink()
            driver.write_bytes(binary[:-1])
            (app / "optical/frame_input_hook.so").unlink()
            items = setup_frame.scan_items(setup_frame.APP_ROWS)
            self.assertEqual(items["driver"][0], "warn")
            self.assertEqual(items["input_config"][0], "warn")
            self.assertEqual(items["input"][0], "missing")
            self.assertEqual(items["camera"][0], "ok")
            self.assertEqual(setup_frame.inspect_app(items), "install")

    def test_recheck_after_bad_password_and_repair(self):
        output = io.StringIO()
        user = Mock(buffer=io.BytesIO(b"configure\nwrong-test-data\nconfigure\ncorrect-test-data\n"))
        denied = ("access", ["/dev/uhid"])
        with patch.object(setup_frame, "inspect", side_effect=[denied, denied, ("ready", [])]), \
                patch.object(setup_frame.sys, "stdin", user), contextlib.redirect_stdout(output), \
                patch.object(setup_frame.subprocess, "run", side_effect=[Mock(returncode=1), Mock(returncode=0)]) as run, \
                patch.object(setup_frame, "repair_devices") as repair:
            setup_frame.main()
            repair.assert_called_once_with(["/dev/uhid"])
            self.assertEqual(run.call_args.kwargs["input"], b"correct-test-data\n")
            self.assertNotIn("test-data", str(run.call_args.args))
        self.assertNotIn("test-data", output.getvalue())
        self.assertEqual(output.getvalue().count("SF_WAIT access"), 2)
        self.assertIn("授权失败", output.getvalue())
        self.assertIn("头显环境可用", output.getvalue())

    def test_cancel_and_skip_do_not_modify_devices(self):
        user = Mock(buffer=io.BytesIO(b"configure\n\nskip\n"))
        with patch.object(setup_frame, "inspect", return_value=("access", ["/dev/uhid"])), \
                patch.object(setup_frame.sys, "stdin", user), contextlib.redirect_stdout(io.StringIO()), \
                patch.object(setup_frame.subprocess, "run") as run, \
                patch.object(setup_frame, "repair_devices") as repair:
            setup_frame.main()
            run.assert_not_called()
            repair.assert_not_called()

    def test_ready_reconnect_does_not_prompt_or_install(self):
        output = io.StringIO()
        with patch.object(setup_frame, "inspect", return_value=("ready", [])) as inspect, \
                patch.object(setup_frame, "install") as install, contextlib.redirect_stdout(output):
            setup_frame.main()
            setup_frame.main()
            self.assertEqual(inspect.call_count, 2)
            install.assert_not_called()
            self.assertNotIn("SF_", output.getvalue())
