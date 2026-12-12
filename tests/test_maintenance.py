import contextlib
import hashlib
import io
import json
from pathlib import Path
import queue
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import desktop
import desktop_backend
import frame_pairing
import pc_setup
from frame import setup_frame as frame


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / "state"
        self.base = self.root / "cu"
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(patch.multiple(frame, BASE=self.base, STATE=self.state))
        self.enterContext(patch.multiple(pc_setup, CONNECTION=self.root / "connection.json",
                                         PREFERENCE=self.root / "input-device.json",
                                         SHORTCUT=self.root / "steam-receiver.json",
                                         CLIENT_KEY=self.root / "test_key"))

    def test_only_windows_system_ssh_is_selected(self):
        with patch.object(frame_pairing, "system_directory", return_value=self.root):
            folder = self.root / "OpenSSH"
            folder.mkdir()
            (folder / "ssh.exe").touch()
            self.assertTrue(pc_setup.ssh_missing())
            (folder / "ssh-keygen.exe").touch()
            self.assertEqual(frame_pairing.ssh_tool(), str(folder / "ssh.exe"))
            with patch.object(pc_setup.subprocess, "run") as run:
                self.assertIn("无需重复", pc_setup.install_ssh())
                run.assert_not_called()

    def test_install_only_the_client_and_handle_cancel_restart_and_failure(self):
        with patch.object(pc_setup, "system_directory", return_value=self.root), \
                patch.object(pc_setup, "ssh_missing", return_value=True), \
                patch.object(pc_setup, "verify_clients") as verify, \
                patch.object(pc_setup.subprocess, "run") as run:
            run.return_value.returncode = 1223
            self.assertIn("已取消", pc_setup.install_ssh())
            command = run.call_args.args[0][-1]
            self.assertIn("OpenSSH.Client~~~~0.0.1.0 /NoRestart", command)
            self.assertNotIn("OpenSSH.Server", command)
            run.return_value.returncode = 3010
            self.assertIn("重启", pc_setup.install_ssh())
            run.return_value.returncode = 0x800f0954
            with self.assertRaisesRegex(OSError, "800F0954"):
                pc_setup.install_ssh()
            verify.assert_not_called()
            run.return_value.returncode = 0
            pc_setup.install_ssh()
            verify.assert_called_once()

    def test_reset_preserves_key_and_unrelated_files(self):
        settings = dict(method="password", target="frame.local", user="steamos", profile="", address="")
        with patch.object(pc_setup, "steam_sdl"), patch.object(pc_setup, "ssh_tool"), \
                patch.object(pc_setup, "ensure_key") as ensure:
            pc_setup.configure_pc(settings)
            ensure.assert_not_called()
        self.assertEqual(json.loads(pc_setup.CONNECTION.read_text()), settings)
        keep = [self.root / "known_hosts", self.root / "shortcuts.vdf", pc_setup.CLIENT_KEY]
        for path in [*keep, pc_setup.PREFERENCE, pc_setup.SHORTCUT]:
            path.touch()
        pc_setup.clear_pc({'pc_cache', 'pc_prefs'})
        self.assertTrue(all(path.exists() for path in keep))
        self.assertFalse(any(path.exists() for path in (pc_setup.PREFERENCE, pc_setup.CONNECTION, pc_setup.SHORTCUT)))

    def test_default_pc_cleanup_preserves_preferences_and_keys(self):
        keep = [pc_setup.CONNECTION, pc_setup.PREFERENCE, pc_setup.CLIENT_KEY]
        for path in [*keep, pc_setup.SHORTCUT]:
            path.touch()
        with patch.object(pc_setup, "clear_links", return_value=0):
            pc_setup.clear_pc({"pc_links", "pc_cache"})
        self.assertFalse(pc_setup.SHORTCUT.exists())
        self.assertTrue(all(path.exists() for path in keep))
        with self.assertRaises(ValueError):
            pc_setup.clear_pc(set())

    def test_frame_default_cleanup_skips_acl_install_and_pairing(self):
        with patch.object(frame.platform, "machine", return_value="aarch64"), \
                patch.object(frame.os, "geteuid", return_value=1000, create=True), \
                patch.object(frame, "clean_bridge") as bridge, patch.object(frame, "restore_devices") as acl, \
                patch.object(frame, "install") as install, patch.object(frame, "revoke_pairing") as revoke:
            frame.clean_frame(["sf_bridge"])
            bridge.assert_called_once()
            acl.assert_not_called()
            install.assert_not_called()
            revoke.assert_not_called()

    def test_revoke_requires_exact_machine_label_and_key(self):
        keys = self.root / ".ssh/authorized_keys"
        keys.parent.mkdir()
        exact = b"ssh-rsa QUJD FramePuck@PC"
        keep = b"ssh-rsa RUZH FramePuck@PC\nssh-rsa QUJD Other\n"
        keys.write_bytes(keep + exact + b"\n")
        with patch.object(Path, "home", return_value=self.root), \
                patch.object(frame.os, "getuid", return_value=keys.stat().st_uid, create=True):
            with self.assertRaises(RuntimeError):
                frame.revoke_pairing(hashlib.sha256(b"ssh-rsa QUJD Other").hexdigest())
            self.assertIn(exact, keys.read_bytes())
            frame.revoke_pairing(hashlib.sha256(exact).hexdigest())
            self.assertEqual(keys.read_bytes(), keep)

    def test_invalid_frame_choices_cannot_start_cleanup(self):
        for choices in (set(), {"sf_pair"}, {"sf_bridge", "unsupported"}):
            with self.assertRaises(ValueError):
                desktop_backend.FrameConnection(queue.Queue(), "frame", "", 12345,
                                                operation="cleanup", choices=choices)

    def test_mismatched_key_never_deleted(self):
        pc_setup.CLIENT_KEY.touch()
        pc_setup.CLIENT_KEY.with_suffix(".pub").write_bytes(b"ssh-rsa OLD")
        with patch.object(pc_setup, "ssh_tool", return_value="mock"), \
                patch.object(pc_setup.subprocess, "run", return_value=Mock(stdout=b"ssh-rsa DIFFERENT")):
            with self.assertRaisesRegex(OSError, "不匹配"):
                pc_setup.clear_pc({'pc_key'})
        self.assertTrue(pc_setup.CLIENT_KEY.exists())

    def test_cancel_or_active_session_prevents_cleanup(self):
        app = desktop.Window.__new__(desktop.Window)
        app.pc_busy = app.reconnect = False
        app.link = app.lease = app.native = app.pending = None
        action = dict(action="cleanup", method="devkit", target="example.local")
        with patch.object(app, "toggle") as toggle:
            app.dispatch(action)
            self.assertIn("example.local", app.confirmation())
            app.dispatch({"action": "cancel"})
            self.assertIsNone(app.pending)
            app.link = object()
            app.dispatch(action)
            self.assertIsNone(app.pending)
            toggle.assert_not_called()

    def test_cleanup_requires_success_marker_and_clean_exit(self):
        for output, code, success in (("SF_CLEANED", 0, True), ("SF_CLEANED", 1, False), ("failed", 0, False)):
            events = queue.Queue()
            conn = desktop_backend.FrameConnection(events, "frame", "", 12345, operation="cleanup", choices={"sf_bridge"})
            script = f"import sys; sys.stdin.buffer.read(1); print('SF_CHECK'); print('{output}'); sys.exit({code})"
            with patch.object(desktop_backend, "ssh_args", return_value=[sys.executable, "-c", script]), \
                    patch.object(desktop_backend, "frame_payload", return_value=b"x"):
                conn.run()
            last = list(events.queue)[-1]
            self.assertEqual(last[0], "disconnected")
            self.assertEqual(last[1] == "", success)
            self.assertNotIn("connected", [k for k, v in events.queue])

    def test_read_only_probe_only_checks_bridge_artifacts(self):
        share = self.root / ".local/share"
        app = share / "controller-utils/app"
        app.mkdir(parents=True)
        (app / "controller-utils").touch()
        state = share / "frame-puck-tracking"
        state.mkdir()
        (state / "installed.json").touch()
        (state / "uhid.json").touch()
        def probe():
            exec(desktop_backend.VERIFY_FRAME, {})
        with patch.object(Path, "home", return_value=self.root), \
                patch.object(frame.platform, "machine", return_value="aarch64"), \
                patch.object(frame.os, "geteuid", return_value=1000, create=True), \
                patch.object(frame.subprocess, "check_output", side_effect=["vr", "", "vr", "active", "vr", "", "vr", "", "other"]):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                probe()
                self.assertEqual(out.getvalue().strip(), "SF_BRIDGE_ABSENT")
            with self.assertRaisesRegex(SystemExit, "桥接服务"):
                probe()
            helper = app / "controller-utils-pc-puck"
            helper.touch()
            with self.assertRaisesRegex(SystemExit, "专用桥接程序"):
                probe()
            self.assertTrue(helper.exists())
            helper.unlink()
            (state / "session.abc123").mkdir()
            with self.assertRaisesRegex(SystemExit, "会话残留"):
                probe()
            with self.assertRaisesRegex(SystemExit, "无法确认"):
                probe()

    def test_verification_never_uploads_and_requires_marker_and_exit_zero(self):
        args = desktop_backend.ssh_args("frame", "", None)
        self.assertNotIn("-R", args)
        self.assertIn("ClearAllForwardings=yes", args)
        for output, code, success in (("SF_BRIDGE_ABSENT", 0, True), ("SF_BRIDGE_ABSENT", 1, False),
                                      ("SF_CLEANED", 0, False), ("", 0, False), ("offline", 255, False)):
            events = queue.Queue()
            conn = desktop_backend.FrameConnection(events, "frame", "", None, operation="verify")
            script = f"import sys; print('{output}'); sys.exit({code})"
            with patch.object(desktop_backend, "ssh_args", return_value=[sys.executable, "-c", script]), \
                    patch.object(desktop_backend, "frame_payload") as payload:
                conn.run()
                payload.assert_not_called()
            self.assertEqual(conn.verified, success)
            self.assertEqual(list(events.queue)[-1][1] == "", success)

    def test_pc_cleanup_requires_fresh_verification_and_does_not_survive_cancel(self):
        for verified, reason, cancel, next_action in (
                (False, "头显尚未清理", False, "go_frame"), (False, "offline", False, "dismiss"),
                (False, "", False, "dismiss"), (True, "", True, None), (True, "", False, None)):
            app = desktop.Window.__new__(desktop.Window)
            app.pc_busy = app.reconnect = app.closing = app.open_setup = False
            app.link = app.lease = app.native = app.pending = None
            app.events = queue.Queue()
            app.log = []
            form = dict(action="clear_pc", method="password", profile="", address="",
                        target="example.local", user="steamos")
            with patch.object(desktop_backend.FrameConnection, "start"), patch.object(app, "pc_task") as task:
                app.dispatch(form)
                app.dispatch(dict(action="confirm", pc_cache=True))
                self.assertEqual(app.link.operation, "verify")
                self.assertEqual(app.link.target, "example.local")
                task.assert_not_called()
                if cancel:
                    app.dispatch(dict(action="cancel"))
                app.link.verified = verified
                app.finish_verification(reason)
                if verified and not cancel:
                    task.assert_called_once_with("clear_pc", {"pc_cache"})
                else:
                    if next_action:
                        self.assertEqual(app.pending["action"], "blocked")
                        app.dispatch(dict(action="confirm", pc_key=True))
                        app.dispatch(dict(action=next_action))
                        self.assertEqual(app.open_setup, next_action == "go_frame")
                    task.assert_not_called()
                self.assertIsNone(app.pending)

    def test_frame_cleanup_only_removes_recognized_files(self):
        app = self.base / "app"
        app.mkdir(parents=True)
        original = app / "controller-utils"
        original.touch()
        binary = app / "controller-utils-pc-puck"
        binary.write_bytes(b"frame-puck-control-v1-")
        stale = self.state / "session.abcd12"
        stale.mkdir(parents=True)
        (stale / "bundle").touch()
        other = self.state / "session.other1"
        other.mkdir()
        (other / "mine").touch()
        with patch.object(frame.platform, "machine", return_value="aarch64"), \
                patch.object(frame.os, "geteuid", return_value=1000, create=True), \
                patch.object(frame.runpy, "run_path") as run:
            frame.clean_frame(["sf_bridge", "sf_app"])
            run.assert_not_called()
        self.assertTrue(original.exists() and (other / "mine").exists())
        self.assertFalse(binary.exists() or stale.exists())

    def test_changed_install_is_preserved(self):
        binary = self.base / "app/controller-utils"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"updated")
        frame.write_receipt(self.state / "installed.json", {"digest": "old"})
        with self.assertRaisesRegex(RuntimeError, "已更改"):
            frame.install(uninstall=True)
        self.assertTrue(binary.exists())

    def test_acl_restore_guards_other_changes_and_verifies_result(self):
        device = self.root / "uhid"
        device.touch()
        before = "user::rw-\ngroup::r--\nother::---"
        after = "user::rw-\nuser:1000:rw-\ngroup::r--\nmask::rw-\nother::---"
        receipt = self.state / "uhid.json"
        frame.write_receipt(receipt, dict(device=[1], before=before, after=after))
        with patch.object(frame, "DEVICES", [(str(device), 0)]), patch.object(Path, "is_char_device", return_value=True), \
                patch.object(frame, "device_stamp", return_value=[1]), patch.object(frame, "authorize") as auth, \
                patch.object(frame.os, "getuid", return_value=1000, create=True), \
                patch.object(frame, "acl", side_effect=["unrelated", after, before]), \
                patch.object(frame.subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "其他变更"):
                frame.restore_devices()
            auth.assert_not_called()
            run.assert_not_called()
            frame.restore_devices()
            self.assertIn("user:1000", run.call_args.args[0])
            self.assertFalse(receipt.exists())
