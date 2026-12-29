"""Offline tests. No account, packages or real secrets needed."""
import base64
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import generate_tokens as session


class SessionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / session.FILENAME
        self.data = b'{"refresh_token":"fake-A"}'
        self.env = dict(GARMIN_TOKENSTORE=folder.name, GITHUB_REPOSITORY="owner/project",
                        GARMIN_TOKENS=base64.b64encode(self.data).decode())
        env = patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def run_mode(self, mode):
        with patch.object(sys, "argv", ["script", mode]):
            session.main()

    def test_email_prompt_after_request(self):
        module = Mock()
        def login(folder):
            self.assertEqual(module.Garmin.call_args.kwargs["prompt_mfa"](), "123456")
            (Path(folder) / session.FILENAME).write_bytes(self.data)
        module.Garmin.return_value.login.side_effect = login
        with patch.dict(sys.modules, garminconnect=module), patch("builtins.input", return_value="test@example.org"), patch("getpass.getpass", side_effect=["fake", "123456"]):
            self.assertEqual(session.sign_in(self.path.parent), self.data)

    @patch("subprocess.run")
    def test_rotation(self, gh):
        gh.return_value.returncode = 0
        self.run_mode("--restore")
        self.assertEqual(self.path.read_bytes(), self.data)
        self.run_mode("--save")
        gh.assert_not_called()
        updated = self.data.replace(b"fake-A", b"fake-B")
        self.path.write_bytes(updated)
        self.run_mode("--save")
        self.assertEqual(gh.call_args.kwargs["input"], base64.b64encode(updated))
        self.assertEqual(gh.call_args.args[0], ["gh","secret","set","GARMIN_TOKENS","--repo","owner/project"])

    def test_missing(self):
        del os.environ["GARMIN_TOKENS"]
        with self.assertRaises(SystemExit):
            self.run_mode("--restore")
        self.assertFalse(self.path.exists())

    def test_invalid(self):
        os.environ["GARMIN_TOKENS"] = "!!!!"
        with self.assertRaises(ValueError):
            self.run_mode("--restore")

    @patch("time.sleep")
    @patch("subprocess.run")
    def test_write_failure(self, gh, sleep):
        gh.return_value.returncode = 1
        with self.assertRaises(SystemExit):
            session.upload("owner/project", self.data, 3)
        self.assertEqual(gh.call_count, 3)

    def test_saved_session_after_sync_exception(self):
        with patch.dict(sys.modules, garminconnect=Mock(), notion_client=Mock()), patch.object(sys, "path", ["src", *sys.path]):
            from garmin_to_notion.clients import init_clients, GarminClient
            from garmin_to_notion.config import load_settings
            os.environ["NOTION_TOKEN"] = "fake"
            self.run_mode("--restore")
            def rotate(folder):
                (Path(folder) / session.FILENAME).write_bytes(b'{"refresh_token":"new"}')
            GarminClient.return_value.login.side_effect = rotate
            with patch.object(session, "upload") as upload:
                with self.assertRaises(RuntimeError):
                    try:
                        init_clients(load_settings())
                        raise RuntimeError("simulated Notion failure")
                    finally:
                        self.run_mode("--save")
                upload.assert_called_once_with("owner/project", b'{"refresh_token":"new"}', attempts=3)
                GarminClient.assert_called_once_with()
