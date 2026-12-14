#!/usr/bin/env python3
"""Characterization + regression tests for the Discord listener.

Stdlib unittest only (no new dependency). Run:
    python3 -m unittest test_listener -v
from this directory. Covers the 2026-12-13 batch agreed with 使用者:
Spec 1-5 fixes plus the pure filtering function. Hook-script cases run
the real ~/hooks/scripts/discord-listener.sh against a temp HOME with a
stub hook runtime that records wake/silent calls.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import listener as L  # noqa: E402

HOOK = os.path.expanduser("~/hooks/scripts/discord-listener.sh")
HUMAN = {"id": "<user_id>", "username": "example-user"}
PARTNER_BOT = {"id": "<partner_bot_id>", "username": "夥伴 AI", "bot": True}
OTHER_BOT = {"id": "999", "username": "otherbot", "bot": True}


def msg(author, content="", mentions=(), everyone=False):
    return {
        "id": "1",
        "channel_id": "2",
        "author": author,
        "content": content,
        "mentions": [{"id": m} for m in mentions],
        "mention_everyone": everyone,
    }


class TriggerForTest(unittest.TestCase):
    """Unified rule (2026-12-13): explicit in-content @bot from
    anyone but herself/listener, or human @everyone; no whitelist,
    reply auto-mentions and bot @everyone do not trigger."""

    def test_reply_auto_mention_only_ignored(self):
        # Mention in the mentions list but not in content = reply
        # auto-mention; must not wake (human or bot author alike).
        for author in (HUMAN, PARTNER_BOT, OTHER_BOT):
            self.assertIsNone(
                L.trigger_for(msg(author, mentions=[L.BOT_ID])))

    def test_human_mention_in_content(self):
        self.assertEqual(
            L.trigger_for(msg(HUMAN, content=f"<@{L.BOT_ID}> hi")),
            "@bot")

    def test_human_everyone(self):
        self.assertEqual(
            L.trigger_for(msg(HUMAN, content="@everyone", everyone=True)),
            "@everyone")

    def test_mention_beats_everyone(self):
        self.assertEqual(
            L.trigger_for(msg(
                HUMAN, content=f"<@{L.BOT_ID}> @everyone",
                mentions=[L.BOT_ID], everyone=True)),
            "@bot")

    def test_partner_bot_mention(self):
        self.assertEqual(
            L.trigger_for(msg(
                PARTNER_BOT, content=f"<@{L.BOT_ID}> hi",
                mentions=[L.BOT_ID])), "@bot")

    def test_bot_everyone_only_ignored(self):
        for author in (PARTNER_BOT, OTHER_BOT):
            self.assertIsNone(
                L.trigger_for(
                    msg(author, content="@everyone", everyone=True)))

    def test_other_bot_explicit_mention_triggers(self):
        # Whitelist removed 2026-12-13: e.g. 夥伴二 explicitly @bot
        # in content wakes her, same as 夥伴 AI.
        self.assertEqual(
            L.trigger_for(msg(
                OTHER_BOT, content=f"<@{L.BOT_ID}> hi",
                mentions=[L.BOT_ID])), "@bot")

    def test_self_and_listener_ignored(self):
        for bot_id in (L.BOT_ID, L.LISTENER_ID):
            author = {"id": bot_id, "username": "self", "bot": True}
            self.assertIsNone(
                L.trigger_for(msg(
                    author, content=f"<@{L.BOT_ID}> hi",
                    mentions=[L.BOT_ID])))

    def test_no_mention_ignored(self):
        self.assertIsNone(L.trigger_for(msg(HUMAN, content="hello")))


class BackoffTest(unittest.TestCase):
    """Spec 4: backoff resets only after 60s stable READY/RESUMED."""

    def test_not_stable_never_resets(self):
        self.assertFalse(L.backoff_should_reset(None, 10_000.0))

    def test_under_60s_no_reset(self):
        self.assertFalse(L.backoff_should_reset(1_000.0, 1_059.0))

    def test_at_and_over_60s_resets(self):
        self.assertTrue(L.backoff_should_reset(1_000.0, 1_060.0))
        self.assertTrue(L.backoff_should_reset(1_000.0, 1_600.0))


class SessionTest(unittest.TestCase):
    """Spec 5: non-resumable session clears resume_url too."""

    def setUp(self):
        self._seen = L.SEEN_PATH
        L.SEEN_PATH = os.path.join(tempfile.mkdtemp(), "seen.json")
        self.addCleanup(setattr, L, "SEEN_PATH", self._seen)
        self.listener = L.Listener("dummy-token-for-tests")

    def test_invalidate_clears_all_session_state(self):
        self.listener.session_id = "s"
        self.listener.seq = 42
        self.listener.resume_url = "wss://resume.example"
        self.listener.invalidate_session()
        self.assertIsNone(self.listener.session_id)
        self.assertIsNone(self.listener.seq)
        self.assertIsNone(self.listener.resume_url)

    def test_next_url_uses_gateway_without_session(self):
        self.listener.resume_url = "wss://resume.example"
        self.listener.session_id = None
        self.listener.seq = None
        self.assertEqual(self.listener.next_url(), L.GATEWAY)

    def test_next_url_uses_resume_url_with_session(self):
        self.listener.resume_url = "wss://resume.example"
        self.listener.session_id = "s"
        self.listener.seq = 42
        self.assertEqual(
            self.listener.next_url(),
            "wss://resume.example/?v=10&encoding=json")


class DeadCodeTest(unittest.TestCase):
    def test_dead_constants_removed(self):
        self.assertFalse(hasattr(L, "WAKE_TO"))
        self.assertFalse(hasattr(L, "MUSE_MAIL"))


class HookScriptTest(unittest.TestCase):
    """Specs 1-3 against the real hook script in a temp HOME."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.dir = os.path.join(
            self.home, "workspace", "custom-connectors",
            "custom.discord-listener")
        os.makedirs(self.dir)
        os.makedirs(os.path.join(self.home, "hooks", "state"))
        self.runtime = os.path.join(self.home, "runtime.sh")
        with open(self.runtime, "w", encoding="utf-8") as fh:
            fh.write(
                'wake() { echo "WAKE $2"; }\n'
                'silent() { echo "SILENT $2"; }\n'
                'log() { :; }\n')
        self.procs = []
        self.addCleanup(self._kill_procs)

    def _kill_procs(self):
        for proc in self.procs:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    def write_queue(self, lines, watermark=0):
        with open(os.path.join(self.dir, "wake-queue.jsonl"), "w",
                  encoding="utf-8") as fh:
            for line in lines:
                fh.write(line + "\n")
        with open(os.path.join(
                self.home, "hooks", "state", "discord-listener.count"),
                "w", encoding="utf-8") as fh:
            fh.write(str(watermark))

    def spawn_named(self, filename):
        path = os.path.join(self.home, filename)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("import time\ntime.sleep(60)\n")
        proc = subprocess.Popen([sys.executable, path])
        self.procs.append(proc)
        with open(os.path.join(self.dir, "listener.pid"), "w",
                  encoding="utf-8") as fh:
            fh.write(str(proc.pid))
        time.sleep(0.2)
        return proc

    def run_hook(self):
        env = dict(os.environ, HOME=self.home,
                   HATCH_HOOK_RUNTIME=self.runtime)
        out = subprocess.run(
            ["bash", HOOK], env=env, capture_output=True, text=True,
            timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        kind, _, payload = out.stdout.strip().partition(" ")
        return kind, json.loads(payload)

    @property
    def inflight(self):
        return os.path.join(
            self.home, "hooks", "state", "discord-listener.inflight")

    def test_spec1_dead_listener_writes_inflight_and_suppresses(self):
        self.write_queue([])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertFalse(payload["listener_alive"])
        self.assertTrue(os.path.exists(self.inflight),
                        "dead branch must write inflight (Spec 1)")
        kind, _ = self.run_hook()
        self.assertEqual(kind, "SILENT",
                         "second poll must not re-wake while inflight")

    def test_spec1_dead_listener_still_delivers_pending_events(self):
        event = {"channel_id": "2", "message_id": "111",
                 "author": "example-user", "timestamp": "t"}
        self.write_queue([json.dumps(event)])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertFalse(payload["listener_alive"])
        self.assertEqual(
            [e["message_id"] for e in payload.get("events", [])], ["111"],
            "down branch must fall through to the queue check")

    def test_spec2_bad_lines_flagged_valid_events_kept(self):
        self.spawn_named("listener.py")
        valid = {"channel_id": "2", "message_id": "111",
                 "author": "example-user", "timestamp": "t"}
        self.write_queue([
            json.dumps(valid),
            "123",
            json.dumps({"channel_id": "2", "message_id": 456}),
        ])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertTrue(payload.get("parse_error"),
                        "non-object / non-string message_id = parse_error")
        self.assertEqual(
            [e["message_id"] for e in payload.get("events", [])], ["111"],
            "valid events are still delivered")

    def test_spec2_non_numeric_string_id_is_parse_error(self):
        # 夥伴 AI sync 2026-12-13: "abc" is a string but not a Discord
        # snowflake; it must be invalid, not silently queued.
        self.spawn_named("listener.py")
        valid = {"channel_id": "2", "message_id": "111",
                 "author": "example-user", "timestamp": "t"}
        self.write_queue([
            json.dumps(valid),
            json.dumps({"channel_id": "2", "message_id": "abc"}),
            json.dumps({"channel_id": "x", "message_id": "222"}),
        ])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertTrue(payload.get("parse_error"))
        self.assertEqual(payload.get("invalid_count"), 2)
        self.assertEqual(
            [e["message_id"] for e in payload.get("events", [])], ["111"])

    def test_dead_inflight_with_stale_pid_does_not_suppress(self):
        # 夥伴 AI sync 2026-12-13: listener restarted (new pid) and died
        # again while the old dead inflight is still within TTL; the
        # pid in the inflight key must let the second death re-wake.
        self.write_queue([])
        with open(os.path.join(self.dir, "listener.pid"), "w",
                  encoding="utf-8") as fh:
            fh.write("222222")
        with open(self.inflight, "w", encoding="utf-8") as fh:
            fh.write(f"0 {int(time.time())} dead 111111")
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertFalse(payload["listener_alive"])

    def test_spec3_gateway_listener_is_not_the_listener(self):
        self.spawn_named("gateway_listener.py")
        self.write_queue([])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertFalse(payload["listener_alive"])

    def test_spec3_real_listener_is_alive(self):
        self.spawn_named("listener.py")
        self.write_queue([])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "SILENT")
        self.assertTrue(payload["listener_alive"])

    def test_events_inflight_does_not_suppress_dead_wake(self):
        # Listener dies while an events worker is inflight: that worker
        # was told the listener was alive, so the dead wake must fire.
        self.write_queue([])
        with open(self.inflight, "w", encoding="utf-8") as fh:
            fh.write(f"0 {int(time.time())} events")
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertFalse(payload["listener_alive"])

    def test_invalid_json_line_is_parse_error(self):
        self.spawn_named("listener.py")
        self.write_queue(["{not json"])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertTrue(payload.get("parse_error"))
        self.assertEqual(payload.get("events"), [])

    def test_spec3_non_numeric_pid_is_dead_not_crash(self):
        with open(os.path.join(self.dir, "listener.pid"), "w",
                  encoding="utf-8") as fh:
            fh.write("not-a-pid")
        self.write_queue([])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertFalse(payload["listener_alive"])


if __name__ == "__main__":
    unittest.main()
