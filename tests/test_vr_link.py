import tempfile
import unittest
from pathlib import Path

from vr_link import VRLink, headset_id

START = "vrlink: Starting session with ID: test"
DEVICE = "vrlink: Model Number: Deckard MP, Serial Number: TEST (5)"
PROFILE = "vrlink: Autodetected Headset, using Steam Frame profile"
END = "vrlink: SVLRoot::Shutdown() start"


class LinkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "vrserver.txt"
        self.path.write_text("\n".join([START, DEVICE, PROFILE, ""]))
        self.link = VRLink(headset_id("TEST"), self.path)

    def start(self):
        for line in (START, DEVICE, PROFILE):
            self.link.observe(line)

    def test_ignore_history_wrong_device_and_partial_lines(self):
        self.link.poll(0)
        self.assertFalse(self.link.active)
        with self.path.open("a") as f:
            f.write("\n".join([START, DEVICE.replace("TEST","OTHER"), PROFILE, START, DEVICE, PROFILE]))
        self.link.poll(1)
        self.assertFalse(self.link.active)
        with self.path.open("a") as f:
            f.write("\n")
        self.link.poll(2)
        self.assertTrue(self.link.active)

    def test_restore_only_automatic_switch(self):
        self.start()
        self.assertIsNone(self.link.command("native_frame", True, "native"))
        self.assertEqual(self.link.command("native_frame", False, "native"), "route_pc")
        self.link.observe(END)
        self.assertIsNone(self.link.command("returning", False, "native"))
        self.assertEqual(self.link.command("pc", False, "native"), "route_frame")
        self.assertIsNone(self.link.command("pc", False, "native"))
        self.start()
        self.assertIsNone(self.link.command("pc", False, "native"))
        self.link.observe(END)
        self.assertIsNone(self.link.command("pc", False, "native"))

    def test_manual_override_cancels_restore(self):
        self.start()
        self.link.command("frame", False, "generic")
        self.link.manual()
        self.link.observe(END)
        self.assertIsNone(self.link.command("pc", False, "generic"))
