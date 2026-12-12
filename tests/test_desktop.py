import unittest
from unittest.mock import patch

from bridge import ControllerSession
from desktop_backend import PORT, set_manual, ssh_args
from test_bridge import FakePuck


class DesktopTests(unittest.TestCase):
    def test_manual_modes_read_back_and_restore(self):
        device = FakePuck()
        for mode, level in (("on", 50), ("off", 0)):
            with ControllerSession(device) as session:
                self.assertEqual(set_manual(session, mode), level)
                self.assertEqual(device.brightness, level)
            self.assertEqual(device.brightness, 17)

    def test_unconfirmed_changes_fail(self):
        device = FakePuck()
        with ControllerSession(device) as session:
            with patch.object(session, "write", wraps=lambda r: device.write(r) if r[1] == 0x89 else None):
                with self.assertRaisesRegex(OSError, "未确认"):
                    set_manual(session, "off")

    def test_forward_only_binds_to_loopback(self):
        args = ssh_args("frame", "", 52123)
        self.assertEqual(args[-3:], ["-R", f"127.0.0.1:{PORT}:127.0.0.1:52123", "frame"])
        self.assertIn("StrictHostKeyChecking=yes", args)
        for profile in ("-V", "x y", "a\nb"):
            with self.assertRaises(ValueError):
                ssh_args(profile, "", 52123)
