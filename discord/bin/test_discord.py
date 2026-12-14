#!/usr/bin/env python3
"""Tests for the flag-style discord.py helper (no network).

Run from this directory:
    python3 -m unittest test_discord -v

Covers mention enforcement (auto-tag, untagged-name block,
@everyone/@here block, self-tag block, allowed_mentions pinning),
CLI parsing/dry-run for every subcommand, and download filename /
extension safety.
"""
import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest

BASE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "discord_helper", os.path.join(BASE, "discord.py"))
helper = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(helper)


def run_cli(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = helper.main(argv)
    return code, json.loads(out.getvalue())


class PrepareSendTest(unittest.TestCase):
    def test_auto_prepends_mentions_and_pins_allowed_mentions(self):
        content, allowed = helper.prepare_send(["user,partner"], "hello")
        self.assertIn(f"<@{helper.RECIPIENTS['user']}>", content)
        self.assertIn(f"<@{helper.RECIPIENTS['partner']}>", content)
        self.assertEqual(allowed["parse"], [])
        self.assertEqual(set(allowed["users"]),
                         {helper.RECIPIENTS["user"],
                          helper.RECIPIENTS["partner"]})
        self.assertFalse(allowed["replied_user"])

    def test_to_none_tags_nobody(self):
        content, allowed = helper.prepare_send(["none"], "hello")
        self.assertEqual(content, "hello")
        self.assertEqual(allowed["users"], [])

    def test_to_required_and_validated(self):
        with self.assertRaises(ValueError):
            helper.prepare_send([], "hello")
        with self.assertRaises(ValueError):
            helper.prepare_send(["nobody"], "hello")
        with self.assertRaises(ValueError):
            helper.prepare_send(["none,user"], "hello")

    def test_untagged_name_blocked_unless_allowed(self):
        with self.assertRaises(ValueError):
            helper.prepare_send(["user"], "Partner please look")
        content, _ = helper.prepare_send(
            ["user"], "Partner please look", allow_untagged=True)
        self.assertIn("Partner", content)

    def test_everyone_and_here_blocked(self):
        for text in ("@everyone hi", "@here hi"):
            with self.assertRaises(ValueError):
                helper.prepare_send(["user"], text)

    def test_self_tag_blocked(self):
        with self.assertRaises(ValueError):
            helper.prepare_send(["user"], f"<@{helper.SELF_ID}> hi")

    def test_already_tagged_not_duplicated(self):
        uid = helper.RECIPIENTS["user"]
        content, _ = helper.prepare_send(["user"], f"<@{uid}> hi")
        self.assertEqual(content.count(f"<@{uid}>"), 1)


class CliDryRunTest(unittest.TestCase):
    def test_send_dry_run_with_reply_and_file(self):
        with tempfile.NamedTemporaryFile(
                "w", suffix=".txt", delete=False) as fh:
            fh.write("attachment")
            path = fh.name
        self.addCleanup(os.unlink, path)
        code, payload = run_cli([
            "send", "--channel", "123", "--to", "user",
            "--content", "hi", "--reply-to", "456",
            "--file", path, "--dry-run"])
        self.assertEqual(code, 0)
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["message_reference"]["message_id"],
                         "456")
        self.assertFalse(payload["allowed_mentions"]["replied_user"])
        self.assertEqual(payload["file"], path)

    def test_send_requires_content_or_file(self):
        code, payload = run_cli([
            "send", "--channel", "123", "--to", "user", "--dry-run"])
        self.assertEqual(code, 2)
        self.assertIn("error", payload)

    def test_send_everyone_blocked_via_cli(self):
        code, _payload = run_cli([
            "send", "--channel", "123", "--to", "user",
            "--content", "@everyone hi", "--dry-run"])
        self.assertEqual(code, 2)

    def test_removed_commands_rejected(self):
        for argv in (["send-file", "123", "x"],
                     ["send-embed", "123", "t"],
                     ["create-thread", "123", "456"]):
            with self.assertRaises(SystemExit) as ctx:
                with contextlib.redirect_stderr(io.StringIO()):
                    helper.main(argv)
            self.assertEqual(ctx.exception.code, 2)

    def test_limit_range_validated(self):
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                helper.main(["messages", "--channel", "123",
                             "--limit", "101"])


class DownloadSafetyTest(unittest.TestCase):
    def test_sanitize_filename(self):
        self.assertEqual(helper.sanitize_filename("../../etc/passwd"),
                         "passwd")
        self.assertEqual(helper.sanitize_filename("a b:c.png"),
                         "a_b_c.png")

    def test_executable_extensions_blocked(self):
        for ext in (".exe", ".sh", ".ps1", ".py", ".dll"):
            self.assertIn(ext, helper.DOWNLOAD_BLOCKED_EXTS)
            self.assertNotIn(ext, helper.DOWNLOAD_ALLOWED_EXTS)

    def test_cdn_hosts_only(self):
        self.assertEqual(helper.DOWNLOAD_ALLOWED_HOSTS,
                         {"cdn.discordapp.com", "media.discordcdn.net"})


if __name__ == "__main__":
    unittest.main()
