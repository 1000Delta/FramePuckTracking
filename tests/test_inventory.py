import contextlib
import io
import json
from pathlib import Path
import queue
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import desktop
import desktop_backend as backend
import pc_setup
from frame import setup_frame as frame


class InventoryTests(unittest.TestCase):
    def test_pc_probe_failure_does_not_hide_other_components(self):
        def check(key):
            if key == "keygen":
                raise FileNotFoundError()
            if key == "binary":
                raise ValueError("truncated")
            return "ok", "已安装"

        with patch.object(pc_setup, "pc_item", side_effect=check) as item:
            report = pc_setup.inspect_pc()
            self.assertEqual(set(report), set(pc_setup.PC_LABELS))
            self.assertEqual(report["keygen"][0], "missing")
            self.assertEqual(report["binary"][0], "warn")
            self.assertEqual(report["ssh"][0], "ok")
            item.reset_mock()
            self.assertEqual(list(pc_setup.inspect_pc("ssh")), ["ssh"])
            item.assert_called_once_with("ssh")

    def test_interrupted_pc_write_and_partial_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefs = Path(tmp) / "input-device.json"
            key = Path(tmp) / "test_key"
            key.touch()
            prefs.write_text('"native"')
            prefs.with_suffix(".tmp").write_text('"gen')
            with patch.multiple(pc_setup, CLIENT_KEY=key, PREFERENCE=prefs,
                                CONNECTION=Path(tmp) / "connection.json"):
                self.assertEqual(pc_setup.pc_item("pair")[0], "warn")
                self.assertEqual(pc_setup.pc_item("preference")[0], "warn")
                pc_setup.clear_pc({"pc_prefs"})
                self.assertFalse(prefs.with_suffix(".tmp").exists())
                self.assertTrue(key.exists())

    def test_frame_checks_continue_after_errors(self):
        with patch.object(frame, "probe_item", side_effect=[OSError(), ("ok", "正常"), FileNotFoundError()]), \
                contextlib.redirect_stdout(io.StringIO()):
            result = frame.scan_items(["input", "camera", "bridge"])
            self.assertEqual([v[0] for v in result.values()], ["warn", "ok", "missing"])
        rows = desktop.component_rows(frame.SF_LABELS, result, "camera")
        self.assertEqual(next(r for r in rows if r["id"] == "camera")["detail"], "检测中…")
        self.assertEqual(next(r for r in rows if r["id"] == "bridge")["state"], "missing")

    def test_single_check_while_waiting_does_not_install(self):
        user = Mock(buffer=io.BytesIO(b"audit_camera\nskip\n"))
        out = io.StringIO()
        with patch.object(frame.sys, "stdin", user), contextlib.redirect_stdout(out), \
                patch.object(frame, "inspect", return_value=("access", ["/dev/uhid"])), \
                patch.object(frame, "probe_item", return_value=("ok", "已安装")) as probe, \
                patch.object(frame, "repair_devices") as repair:
            frame.main()
            self.assertEqual(probe.call_count, 1)
            self.assertEqual(probe.call_args.args[0], "camera")
            repair.assert_not_called()
        self.assertEqual(out.getvalue().count("SF_WAIT access"), 2)

    def test_readonly_requires_complete_reply_and_clean_exit(self):
        for item, code, accepted in (("camera", 0, True), ("camera", 1, False), ("all", 0, False)):
            events = queue.Queue()
            conn = backend.FrameConnection(events, "frame", "", None, operation="audit", item=item)
            response = "SF_ITEMS " + json.dumps({"camera": ["ok", "installed"]})
            script = f"import sys; print({response!r});sys.exit({code})"
            with patch.object(backend, "ssh_args", return_value=[sys.executable, "-c", script]), \
                    patch.object(backend, "audit_command", return_value=(b"", "audit")), \
                    patch.object(backend, "frame_payload") as upload:
                conn.run()
                upload.assert_not_called()
            self.assertEqual("items" in [name for name, _ in events.queue], accepted)
            self.assertEqual(list(events.queue)[-1][1] == "", accepted)

    def test_malformed_status_never_shows_success(self):
        for data in ({}, {"unknown": ["ok", "bad"]}, {"stock": ["ok"]}, {"input": ["bogus", "ok"]}):
            with self.assertRaises(ValueError):
                backend.parse_items("SF_ITEMS " + json.dumps(data))
