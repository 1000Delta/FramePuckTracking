import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import desktop
import desktop_backend as backend
import frame_pairing as pairing
import pc_setup


class IdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.key = self.root / "key with spaces"
        self.key.write_text("test-only-placeholder")
        self.form = dict(method="ssh", profile="frame", address="192.0.2.3",
                         target="frame.local", user="steamos", identity=str(self.key))
        self.enterContext(patch.object(backend, "ssh_tool", return_value="ssh"))
        self.enterContext(patch.object(backend, "ssh_profile", return_value=(
            dict(hostname="frame.local", user="steamos", port="2222"), ["unused"])))

    def test_explicit_key_isolated_with_alias_and_address_override(self):
        for port in (None, 33001):
            args = backend.ssh_args("frame", self.form["address"], port, str(self.key))
            self.assertEqual(args[args.index("-F")+1], "none")
            self.assertIn("IdentitiesOnly=yes", args)
            self.assertIn("HostKeyAlias=frame.local", args)
            self.assertIn("StrictHostKeyChecking=yes", args)
            self.assertIn("2222", args)
            self.assertEqual(args[args.index("-i")+1], str(self.key))
            self.assertNotIn("unused", args)
            self.assertEqual(args[-1], self.form["address"])
            self.assertEqual("-R" in args, port is not None)
        for bad in ("relative", str(self.key)+".pub", str(self.root / "removed")):
            with self.assertRaises(ValueError):
                backend.ssh_args("frame", "", None, bad)

    def test_devkit_selected_key_skips_pairing_and_cannot_revoke(self):
        (self.root / "FrameAskPass.exe").touch()
        with patch.object(sys, "_MEIPASS", str(self.root), create=True), \
                patch.object(pairing, "ssh_tool", return_value="ssh"), patch.object(pairing, "pair_devkit") as pair:
            args, _, _ = pairing.interactive_ssh("devkit", "frame.local", "steamos", None,
                                                28164, None, lambda msg: None, "", identity_file=str(self.key))
            pair.assert_not_called()
            self.assertIn(str(self.key), args)
        with self.assertRaises(ValueError):
            backend.FrameConnection(queue.Queue(), "", "", None, "devkit", operation="cleanup",
                                    choices={"sf_pair"}, identity_file=str(self.key))

    def test_auto_distinguishes_authenticated_key_from_additional_public_keys(self):
        other = self.root / "other"
        for key, blob in ((self.key, "YWJj"), (other, "ZGVm")):
            Path(str(key)+".pub").write_text("ssh-ed25519 " + blob)
        used, extra = map(pairing.public_fingerprint, (self.key, other))
        trace = (f"debug1: Server accepts key: agent-comment ED25519 {used} agent\n"
                 'Authenticated to device using "publickey".\n')
        output = f"FRAME_KEY_OK\n{extra}\n{used}\n".encode()
        with patch.object(subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, output, trace.encode())
            status, detail = backend.check_authorization(dict(self.form, identity=""), [self.key, other])
            self.assertEqual(status, ("ok", self.key.name))
            self.assertIn("other", detail)
            self.assertNotIn("agent-comment", detail)
            self.assertIn("ClearAllForwardings=yes", run.call_args.args[0])
            run.return_value = subprocess.CompletedProcess([], 255, output, b"Permission denied")
            self.assertEqual(backend.check_authorization(self.form, [self.key])[0][0], "missing")
            run.return_value = subprocess.CompletedProcess([], 0, output, b"")
            self.assertEqual(backend.check_authorization(self.form, [self.key])[0][0], "idle")

    def test_verified_selection_persists_and_failure_preserves_it(self):
        config = self.root / "connection.json"
        window = desktop.Window.__new__(desktop.Window)
        window.events = queue.Queue()
        with patch.object(desktop, "CONFIG", config), patch.object(desktop, "identity_choices", return_value=[]), \
                patch.object(pc_setup, "ssh_missing", return_value=False), patch.object(desktop, "check_authorization") as check:
            for choice, state in ((str(self.key), "ok"), ("other", "missing"), ("", "ok")):
                check.return_value = ((state, "key"), "result")
                window.pc_task("save_identity", dict(self.form, identity=choice, password="ignored"), "auth")
                self.assertEqual(window.events.get(timeout=3)[0], "keys")
                self.assertEqual(window.events.get(timeout=3)[0], "pc_done")
                expected = choice if state == "ok" else str(self.key)
                self.assertEqual(desktop.load_connection()[-1], expected)
                self.assertEqual(json.loads(config.read_text()), dict(self.form, identity=expected))
            self.assertFalse(desktop.connection_form(dict(self.form, method="password"))["identity"])

    @unittest.skipUnless(os.name == "nt", "Windows shell links")
    def test_shortcut_creation_and_collision_in_isolated_shell_folders(self):
        for folder in pc_setup.LINK_FOLDERS.values():
            (self.root / folder).mkdir()
        real_run = subprocess.run

        def isolated(command, **kwargs):
            source = "$root = [Environment]::GetFolderPath($folder)"
            self.assertEqual(command[-1].count(source), 1)
            command[-1] = command[-1].replace(source, "$root = Join-Path $env:TEST_LINK_ROOT $folder")
            kwargs["env"]["TEST_LINK_ROOT"] = str(self.root)
            return real_run(command, **kwargs)

        with patch.object(sys, "frozen", True, create=True), patch.object(subprocess, "run", side_effect=isolated):
            for item in ("links", "menu"):
                self.assertEqual(pc_setup.windows_links(item=item), 0)
                self.assertEqual(pc_setup.windows_links(item=item, create=True), 1)
                self.assertEqual(pc_setup.windows_links(item=item, create=True), 1)
            self.assertEqual(pc_setup.windows_links(), 2)
            with patch.object(sys, "executable", str(self.root / "different.exe")):
                with self.assertRaisesRegex(OSError, "同名"):
                    pc_setup.windows_links(item="links", create=True)
                self.assertEqual(pc_setup.clear_links(), 0)
            self.assertEqual(pc_setup.clear_links(), 2)
            self.assertEqual(pc_setup.windows_links(), 0)
