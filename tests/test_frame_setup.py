import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from frame import setup_frame


class FrameSetupTests(unittest.TestCase):
    def test_probe_distinguishes_missing_incompatible_and_ready(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(setup_frame, "BASE", Path(folder)), \
                contextlib.redirect_stdout(io.StringIO()):
            app = Path(folder) / "app"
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
            (Path(folder) / "app-data").mkdir()
            (Path(folder) / "app-data/camera-calibration.json").touch()
            self.assertEqual(setup_frame.inspect_app(), "ready")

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
