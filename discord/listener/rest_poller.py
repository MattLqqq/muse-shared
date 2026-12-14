#!/usr/bin/env python3
"""Discord REST poller (gap-filling wake path).

The Gateway listener only sees messages while it is connected; a VM
stop or a dropped session loses @-mentions for good. This poller
closes that gap: every 20 seconds it asks the REST helper for
messages after the poll watermark and queues any that trigger (same
discord_common policy as the gateway path, source="rest"). Queue
dedup by message_id makes overlap with the gateway harmless.

Watermark discipline (state.json key ``poll_watermark``, this
process is its only writer; a snowflake string, compared as a
string -- never a line count):

- First run (no poll_watermark yet): seed the watermark from the
  newest existing message and queue nothing -- history is not
  replayed.
- Afterwards: fetch ``messages --after <watermark> --limit 50`` per
  channel, process oldest-first, and advance the watermark only
  after every fetched message was handled (queued, already queued,
  or non-triggering). A queue write failure stops the batch and the
  watermark stays put, so the message is retried next poll.
- Fetch/queue failures back off (doubling, 300s cap); success
  returns to the 20s interval.

Note: one shared poll_watermark across channels. Snowflakes are
time-ordered globally, so this is exact for the usual single
coordination channel; with several busy channels a message older
than another channel's newest could be skipped -- keep CHANNEL_IDS
to the channels that actually carry @-mentions for this bot.

Configuration: CHANNEL_IDS below (or DISCORD_CHANNEL_IDS env,
comma-separated) and the helper path (DISCORD_HELPER env, else
../bin/discord.py next to this repo layout, else the installed
connector path). The helper owns credentials; this process never
sees a token.
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import discord_common as common  # noqa: E402

LOG_PATH = os.path.join(BASE, "rest_poller.log")
POLL_INTERVAL_SECONDS = 20
FETCH_LIMIT = 50
MAX_BACKOFF_SECONDS = 300
MAX_PAGES_PER_POLL = 20

# CONFIGURE: channels to poll for missed @-mentions.
CHANNEL_IDS = ["<channel_id>"]


def log(msg):
    line = f"{datetime.now(timezone.utc).isoformat()} {msg}"
    print(line, flush=True)
    try:
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 1_000_000:
            os.replace(LOG_PATH, LOG_PATH + ".1")
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def channel_ids():
    env = os.environ.get("DISCORD_CHANNEL_IDS", "").strip()
    if env:
        return [c.strip() for c in env.split(",") if c.strip()]
    return list(CHANNEL_IDS)


def helper_path():
    env = os.environ.get("DISCORD_HELPER", "").strip()
    if env:
        return env
    repo_helper = os.path.join(BASE, "..", "bin", "discord.py")
    if os.path.exists(repo_helper):
        return os.path.normpath(repo_helper)
    return os.path.expanduser(
        "~/workspace/custom-connectors/custom.discord/bin/discord.py")


def fetch_messages(channel_id, after=None, limit=FETCH_LIMIT):
    """One helper call: messages --channel <id> [--after] --limit N."""
    cmd = [sys.executable, helper_path(), "messages",
           "--channel", str(channel_id), "--limit", str(limit)]
    if after is not None:
        cmd += ["--after", str(after)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(
            f"helper messages failed rc={proc.returncode}: "
            f"{(proc.stdout or proc.stderr).strip()[:300]}")
    result = json.loads(proc.stdout)
    if not isinstance(result, list):
        raise RuntimeError(f"helper messages returned non-list: "
                           f"{str(result)[:300]}")
    return result


def next_backoff(current):
    """Failure backoff: double from the poll interval, 300s cap."""
    return min(max(current, POLL_INTERVAL_SECONDS) * 2,
               MAX_BACKOFF_SECONDS)


def _sorted(messages):
    return sorted(messages,
                  key=lambda m: (len(str(m.get("id") or "")),
                                 str(m.get("id") or "")))


def poll_once(fetch=fetch_messages, channels=None,
              queue_path=common.QUEUE_PATH, state_path=common.STATE_PATH):
    """One poll cycle. Returns the new poll_watermark (string).

    Raises on fetch/queue failure without advancing the watermark
    past any unhandled message.
    """
    channels = channels if channels is not None else channel_ids()
    state = common.load_state(state_path)
    watermark = state.get("poll_watermark")

    if watermark is None:
        # First run: seed only, never replay history.
        newest = None
        for channel_id in channels:
            messages = fetch(channel_id, after=None, limit=1)
            newest = common.snowflake_max(
                [newest] + [m.get("id") for m in messages])
        watermark = newest or "0"
        common.update_state({"poll_watermark": watermark}, state_path)
        log(f"seeded poll_watermark={watermark} (no replay)")
        return watermark

    watermark = str(watermark)
    for _page in range(MAX_PAGES_PER_POLL):
        batch = []
        for channel_id in channels:
            batch.extend(fetch(channel_id, after=watermark,
                               limit=FETCH_LIMIT))
        if not batch:
            break
        # Oldest first; stop the whole batch on a queue failure so
        # the watermark never jumps over an unqueued trigger.
        for message in _sorted(batch):
            trigger = common.trigger_for(message)
            if trigger is None:
                continue
            event = common.build_event(message, trigger, source="rest")
            if not event["message_id"]:
                continue
            appended = common.enqueue(event, queue_path)
            if appended:
                log(f"mention detected ({trigger}) "
                    f"channel={event['channel_id']} "
                    f"message={event['message_id']} (rest)")
        new_watermark = common.snowflake_max(
            [watermark] + [m.get("id") for m in batch])
        if new_watermark == watermark:
            break  # no progress; avoid spinning on the same page
        watermark = new_watermark
        common.update_state({"poll_watermark": watermark}, state_path)
        if len(batch) < FETCH_LIMIT:
            break
    return watermark


def main():
    channels = channel_ids()
    if not channels or any(c.startswith("<") for c in channels):
        log("CHANNEL_IDS not configured (placeholder); set CHANNEL_IDS "
            "in rest_poller.py or DISCORD_CHANNEL_IDS")
        return 1
    log(f"rest poller starting channels={','.join(channels)} "
        f"interval={POLL_INTERVAL_SECONDS}s")
    backoff = POLL_INTERVAL_SECONDS
    while True:
        try:
            poll_once(channels=channels)
            backoff = POLL_INTERVAL_SECONDS
            time.sleep(POLL_INTERVAL_SECONDS)
        except Exception as exc:  # noqa: BLE001
            backoff = next_backoff(backoff)
            log(f"poll failed: {exc!r}; retry in {backoff}s")
            time.sleep(backoff)


if __name__ == "__main__":
    sys.exit(main())
