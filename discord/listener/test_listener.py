#!/usr/bin/env python3
"""Tests for the dual Discord listeners + watchdog hook.

Stdlib unittest only. Run from this directory:
    python3 -m unittest test_listener -v

Covers: shared trigger policy (discord_common), queue dedup / bad
lines / field union, state.json key merging, snowflake string
comparison, gateway backoff/session/intents, REST poller seeding
(no replay) and watermark discipline, and the real
../hook/discord-watchdog.sh against a temp listener dir with a stub
hook runtime recording wake/silent calls.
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
import discord_common as common  # noqa: E402
import gateway_listener as gw  # noqa: E402
import rest_poller as poller  # noqa: E402

HOOK = os.path.join(BASE, "..", "hook", "discord-watchdog.sh")
HUMAN = {"id": "111", "username": "example-user"}
PARTNER_BOT = {"id": "222", "username": "partner-bot", "bot": True}
OTHER_BOT = {"id": "333", "username": "otherbot", "bot": True}


def msg(author, content="", mentions=(), everyone=False, mid="1000",
        channel="2000"):
    return {
        "id": mid,
        "channel_id": channel,
        "guild_id": "3000",
        "author": author,
        "content": content,
        "mentions": [{"id": m} for m in mentions],
        "mention_everyone": everyone,
    }


class TriggerForTest(unittest.TestCase):
    """Explicit in-content @bot from anyone but self/listener, or
    human @everyone; no whitelist; reply auto-mentions and bot
    @everyone do not trigger."""

    def test_reply_auto_mention_only_ignored(self):
        for author in (HUMAN, PARTNER_BOT, OTHER_BOT):
            self.assertIsNone(
                common.trigger_for(msg(author, mentions=[common.BOT_ID])))

    def test_human_mention_in_content(self):
        self.assertEqual(
            common.trigger_for(msg(HUMAN, content=f"<@{common.BOT_ID}> hi")),
            "@bot")

    def test_nickname_mention_in_content(self):
        self.assertEqual(
            common.trigger_for(msg(HUMAN, content=f"<@!{common.BOT_ID}> hi")),
            "@bot")

    def test_human_everyone(self):
        self.assertEqual(
            common.trigger_for(msg(HUMAN, content="@everyone",
                                   everyone=True)),
            "@everyone")

    def test_mention_beats_everyone(self):
        self.assertEqual(
            common.trigger_for(msg(
                HUMAN, content=f"<@{common.BOT_ID}> @everyone",
                mentions=[common.BOT_ID], everyone=True)),
            "@bot")

    def test_partner_bot_explicit_mention_triggers(self):
        self.assertEqual(
            common.trigger_for(msg(
                PARTNER_BOT, content=f"<@{common.BOT_ID}> hi",
                mentions=[common.BOT_ID])), "@bot")

    def test_bot_everyone_only_ignored(self):
        for author in (PARTNER_BOT, OTHER_BOT):
            self.assertIsNone(
                common.trigger_for(
                    msg(author, content="@everyone", everyone=True)))

    def test_self_and_listener_ignored(self):
        for bot_id in (common.BOT_ID, common.LISTENER_ID):
            author = {"id": bot_id, "username": "self", "bot": True}
            self.assertIsNone(
                common.trigger_for(msg(
                    author, content=f"<@{common.BOT_ID}> hi",
                    mentions=[common.BOT_ID])))

    def test_no_mention_ignored(self):
        self.assertIsNone(common.trigger_for(msg(HUMAN, content="hello")))


class SnowflakeTest(unittest.TestCase):
    def test_length_then_lexicographic(self):
        self.assertTrue(common.snowflake_gt("1000", "999"))
        self.assertFalse(common.snowflake_gt("999", "1000"))
        self.assertTrue(common.snowflake_gt("1001", "1000"))
        self.assertFalse(common.snowflake_gt("1000", "1000"))

    def test_max(self):
        self.assertEqual(common.snowflake_max(["999", "1000", None]),
                         "1000")
        self.assertIsNone(common.snowflake_max([]))


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.queue = os.path.join(self.dir, "wake-queue.jsonl")

    def read_queue(self):
        with open(self.queue, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def test_event_field_union(self):
        event = common.build_event(
            msg(HUMAN, content=f"<@{common.BOT_ID}> hi"), "@bot",
            source="gateway")
        self.assertEqual(
            set(event),
            {"message_id", "channel_id", "guild_id", "author_id",
             "author_is_bot", "content", "trigger", "received_at",
             "source", "targets"})
        self.assertEqual(event["source"], "gateway")
        self.assertEqual(event["targets"], ["self"])
        self.assertFalse(event["author_is_bot"])

    def test_enqueue_dedup_by_message_id(self):
        event = common.build_event(msg(HUMAN), "@bot", source="gateway")
        self.assertTrue(common.enqueue(event, self.queue))
        dupe = dict(event, source="rest")
        self.assertFalse(common.enqueue(dupe, self.queue),
                         "gateway+rest overlap must queue once")
        self.assertEqual(len(self.read_queue()), 1)

    def test_enqueue_tolerates_bad_lines(self):
        with open(self.queue, "w", encoding="utf-8") as fh:
            fh.write("{not json\n123\n")
        event = common.build_event(msg(HUMAN), "@bot", source="rest")
        self.assertTrue(common.enqueue(event, self.queue))
        with open(self.queue, encoding="utf-8") as fh:
            lines = fh.read().strip().split("\n")
        self.assertEqual(len(lines), 3, "bad lines stay for the hook")


class StateTest(unittest.TestCase):
    def test_update_merges_preserving_other_writers_keys(self):
        state_path = os.path.join(tempfile.mkdtemp(), "state.json")
        common.update_state({"poll_watermark": "1000"}, state_path)
        common.update_state({"woken_watermark": "999"}, state_path)
        common.update_state(
            {"inflight": {"key": "events", "ts": 123}}, state_path)
        state = common.load_state(state_path)
        self.assertEqual(state["poll_watermark"], "1000")
        self.assertEqual(state["woken_watermark"], "999")
        self.assertEqual(state["inflight"]["key"], "events")
        common.update_state({"inflight": None}, state_path)
        state = common.load_state(state_path)
        self.assertNotIn("inflight", state)
        self.assertEqual(state["poll_watermark"], "1000")


class GatewayTest(unittest.TestCase):
    def test_intents(self):
        self.assertEqual(gw.INTENTS, 33280)

    def test_backoff_resets_only_after_60s_stable(self):
        self.assertFalse(gw.backoff_should_reset(None, 10_000.0))
        self.assertFalse(gw.backoff_should_reset(1_000.0, 1_059.0))
        self.assertTrue(gw.backoff_should_reset(1_000.0, 1_060.0))

    def test_invalidate_clears_all_session_state(self):
        listener = gw.Listener("dummy")
        listener.session_id = "s"
        listener.seq = 42
        listener.resume_url = "wss://resume.example"
        listener.invalidate_session()
        self.assertIsNone(listener.session_id)
        self.assertIsNone(listener.seq)
        self.assertIsNone(listener.resume_url)
        self.assertEqual(listener.next_url(), gw.GATEWAY)

    def test_handle_message_queues_once(self):
        queue = os.path.join(tempfile.mkdtemp(), "wake-queue.jsonl")
        listener = gw.Listener("dummy", queue_path=queue)
        d = msg(HUMAN, content=f"<@{common.BOT_ID}> hi")
        self.assertTrue(listener.handle_message(d))
        self.assertFalse(listener.handle_message(d), "dedup on replay")
        self.assertFalse(listener.handle_message(msg(HUMAN, mid="1001")))
        with open(queue, encoding="utf-8") as fh:
            events = [json.loads(line) for line in fh]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["source"], "gateway")


class PollerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.queue = os.path.join(self.dir, "wake-queue.jsonl")
        self.state = os.path.join(self.dir, "state.json")
        self.calls = []

    def fake_fetch(self, messages_by_after):
        def fetch(channel_id, after=None, limit=50):
            self.calls.append((channel_id, after, limit))
            return list(messages_by_after.get(after, []))
        return fetch

    def test_first_run_seeds_without_replay(self):
        history = [msg(HUMAN, content=f"<@{common.BOT_ID}> old",
                       mid="5000")]
        fetch = self.fake_fetch({None: history})
        watermark = poller.poll_once(
            fetch=fetch, channels=["2000"],
            queue_path=self.queue, state_path=self.state)
        self.assertEqual(watermark, "5000")
        self.assertFalse(os.path.exists(self.queue),
                         "first run must not replay history")
        self.assertEqual(common.load_state(self.state)["poll_watermark"],
                         "5000")

    def test_poll_queues_triggers_and_advances(self):
        common.update_state({"poll_watermark": "1000"}, self.state)
        batch = [
            msg(HUMAN, content="no mention", mid="1002"),
            msg(PARTNER_BOT, content=f"<@{common.BOT_ID}> ping",
                mid="1001"),
            msg(OTHER_BOT, content="@everyone", everyone=True, mid="1003"),
        ]
        fetch = self.fake_fetch({"1000": batch})
        watermark = poller.poll_once(
            fetch=fetch, channels=["2000"],
            queue_path=self.queue, state_path=self.state)
        self.assertEqual(watermark, "1003")
        self.assertEqual(self.calls[0], ("2000", "1000", 50))
        with open(self.queue, encoding="utf-8") as fh:
            events = [json.loads(line) for line in fh]
        self.assertEqual([e["message_id"] for e in events], ["1001"])
        self.assertEqual(events[0]["source"], "rest")

    def test_queue_failure_does_not_advance_watermark(self):
        common.update_state({"poll_watermark": "1000"}, self.state)
        batch = [msg(HUMAN, content=f"<@{common.BOT_ID}> ping",
                     mid="1001")]
        fetch = self.fake_fetch({"1000": batch})
        bad_queue = os.path.join(self.dir, "nope", "sub", "q.jsonl")
        os.makedirs(os.path.join(self.dir, "nope"))
        with open(os.path.join(self.dir, "nope", "sub"), "w") as fh:
            fh.write("blocker")  # queue parent cannot be created
        with self.assertRaises(OSError):
            poller.poll_once(fetch=fetch, channels=["2000"],
                             queue_path=bad_queue, state_path=self.state)
        self.assertEqual(common.load_state(self.state)["poll_watermark"],
                         "1000")

    def test_backoff_caps_at_300(self):
        self.assertEqual(poller.next_backoff(20), 40)
        self.assertEqual(poller.next_backoff(200), 300)
        self.assertEqual(poller.next_backoff(300), 300)


class WatchdogHookTest(unittest.TestCase):
    """Real discord-watchdog.sh against a temp listener dir."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.runtime = os.path.join(self.dir, "runtime.sh")
        with open(self.runtime, "w", encoding="utf-8") as fh:
            fh.write('wake() { echo "WAKE $2"; }\n'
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

    def spawn_named(self, filename, pidfile):
        path = os.path.join(self.dir, filename)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("import time\ntime.sleep(60)\n")
        proc = subprocess.Popen([sys.executable, path])
        self.procs.append(proc)
        with open(os.path.join(self.dir, pidfile), "w",
                  encoding="utf-8") as fh:
            fh.write(str(proc.pid))
        time.sleep(0.2)
        return proc

    def spawn_both(self):
        self.spawn_named("gateway_listener.py", "gateway_listener.pid")
        self.spawn_named("rest_poller.py", "rest_poller.pid")

    def write_queue(self, lines):
        with open(os.path.join(self.dir, "wake-queue.jsonl"), "w",
                  encoding="utf-8") as fh:
            for line in lines:
                fh.write(line + "\n")

    def write_state(self, state):
        with open(os.path.join(self.dir, "state.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(state, fh)

    def read_state(self):
        with open(os.path.join(self.dir, "state.json"),
                  encoding="utf-8") as fh:
            return json.load(fh)

    def run_hook(self):
        env = dict(os.environ, HATCH_HOOK_RUNTIME=self.runtime,
                   DISCORD_LISTENER_DIR=self.dir)
        out = subprocess.run(["bash", HOOK], env=env,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        kind, _, payload = out.stdout.strip().partition(" ")
        return kind, json.loads(payload)

    def event(self, mid):
        return json.dumps({"message_id": mid, "channel_id": "2000",
                           "trigger": "@bot", "source": "gateway"})

    def test_healthy_and_no_events_is_silent(self):
        self.spawn_both()
        self.write_queue([])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "SILENT")
        self.assertTrue(payload["listener_alive"])

    def test_dead_gateway_wakes_and_writes_inflight(self):
        self.spawn_named("rest_poller.py", "rest_poller.pid")
        self.write_queue([])
        self.write_state({"poll_watermark": "1000"})
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertFalse(payload["gateway_alive"])
        self.assertTrue(payload["rest_poller_alive"])
        state = self.read_state()
        self.assertIn("inflight", state)
        self.assertEqual(state["poll_watermark"], "1000",
                         "hook must not clobber poll_watermark")
        kind, _ = self.run_hook()
        self.assertEqual(kind, "SILENT", "inflight suppresses re-wake")

    def test_dead_rest_poller_wakes(self):
        self.spawn_named("gateway_listener.py", "gateway_listener.pid")
        self.write_queue([])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertTrue(payload["gateway_alive"])
        self.assertFalse(payload["rest_poller_alive"])

    def test_gateway_process_is_not_the_rest_poller(self):
        # rest pidfile points at a gateway_listener.py process: the
        # exclusion must keep it from passing as the poller.
        self.spawn_named("gateway_listener.py", "gateway_listener.pid")
        self.spawn_named("gateway_listener.py", "rest_poller.pid")
        self.write_queue([])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertFalse(payload["rest_poller_alive"])

    def test_events_after_woken_watermark_only(self):
        self.spawn_both()
        self.write_queue([self.event("999"), self.event("1000"),
                          self.event("1001")])
        self.write_state({"woken_watermark": "1000"})
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertEqual([e["message_id"] for e in payload["events"]],
                         ["1001"])
        self.assertEqual(payload["max_message_id"], "1001")

    def test_snowflake_length_beats_lexicographic(self):
        self.spawn_both()
        self.write_queue([self.event("1000")])
        self.write_state({"woken_watermark": "999"})
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertEqual(payload["new_events"], 1)

    def test_parse_error_same_batch_valid_events_kept(self):
        self.spawn_both()
        self.write_queue([self.event("1001"), "{not json", "123",
                          json.dumps({"channel_id": "2000",
                                      "message_id": "abc"})])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertTrue(payload["parse_error"])
        self.assertEqual(payload["invalid_count"], 3)
        self.assertEqual([e["message_id"] for e in payload["events"]],
                         ["1001"])

    def test_expired_inflight_rewakes(self):
        self.spawn_both()
        self.write_queue([self.event("1001")])
        kind, _ = self.run_hook()
        self.assertEqual(kind, "WAKE")
        state = self.read_state()
        state["inflight"]["ts"] = int(time.time()) - 601
        self.write_state(state)
        kind, _ = self.run_hook()
        self.assertEqual(kind, "WAKE", "inflight TTL is 600s")

    def test_new_event_during_inflight_rewakes(self):
        self.spawn_both()
        self.write_queue([self.event("1001")])
        kind, _ = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.write_queue([self.event("1001"), self.event("1002")])
        kind, payload = self.run_hook()
        self.assertEqual(kind, "WAKE")
        self.assertEqual(payload["max_message_id"], "1002")


if __name__ == "__main__":
    unittest.main()
