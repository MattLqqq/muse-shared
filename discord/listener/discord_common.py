#!/usr/bin/env python3
"""Shared trigger policy, wake-queue and state handling.

Used by both listeners (gateway_listener.py and rest_poller.py) so the
two paths can never drift apart:

- Trigger rule (no author whitelist): an explicit in-content mention of
  our own bot (``<@BOT_ID>`` / ``<@!BOT_ID>``) wakes the agent whoever
  sent it -- including a partner bot -- except our own bot / listener
  bot. A reply's auto-added mention (mentions list only, not in
  content) does not count. ``@everyone`` counts only from a human
  (``mention_everyone`` true and author not a bot); a bot merely
  writing the literal text "@everyone" also carries mention_everyone
  and must not wake anyone.
- Wake queue: ``wake-queue.jsonl`` next to this file, one JSON object
  per line with fields message_id / channel_id / guild_id / author_id /
  author_is_bot / content / trigger / received_at / source / targets
  (source is "gateway" or "rest"). Appends are flock-guarded
  read-check-append with message_id dedup, flush + fsync; malformed
  lines already in the queue are tolerated (skipped for dedup, left in
  place for the watchdog hook to flag as parse_error).
- State: a single ``state.json`` next to this file, keys split by
  writer -- ``poll_watermark`` (rest_poller), ``woken_watermark``
  (the agent, after handling), ``inflight`` = {"key", "ts"}
  (watchdog hook / agent). Updates merge under flock so writers do
  not clobber each other's keys.

Watermarks are Discord snowflakes stored as strings and compared as
strings (length first, then lexicographic). Never mix them up with a
queue line count: a watermark is a message id, not "how many lines
were handled".
"""
import fcntl
import json
import os
import re
from datetime import datetime, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
QUEUE_PATH = os.path.join(BASE, "wake-queue.jsonl")
STATE_PATH = os.path.join(BASE, "state.json")

# CONFIGURE: replace the placeholders with your own bot user ids.
BOT_ID = "<bot_user_id>"            # speaking bot that gets @-tagged
LISTENER_ID = "<listener_bot_id>"   # read-only gateway listener bot

_SNOWFLAKE_RE = re.compile(r"^[0-9]+$")


def is_snowflake(value):
    return isinstance(value, str) and bool(_SNOWFLAKE_RE.match(value))


def snowflake_gt(a, b):
    """True if snowflake string a > b (length, then lexicographic)."""
    a, b = str(a), str(b)
    return (len(a), a) > (len(b), b)


def snowflake_max(values):
    """Largest snowflake string in values, or None when empty."""
    best = None
    for value in values:
        if value is None:
            continue
        value = str(value)
        if best is None or snowflake_gt(value, best):
            best = value
    return best


def trigger_for(d, bot_id=BOT_ID, listener_id=LISTENER_ID):
    """Pure filtering policy: why (if at all) a message wakes the agent.

    Returns "@bot", "@everyone", or None. ``d`` is a Discord message
    object (Gateway MESSAGE_CREATE payload or REST message); both
    carry author / content / mention_everyone.
    """
    author = d.get("author") or {}
    if author.get("id") in (bot_id, listener_id):
        return None
    content = d.get("content") or ""
    if f"<@{bot_id}>" in content or f"<@!{bot_id}>" in content:
        return "@bot"
    if d.get("mention_everyone") and not author.get("bot"):
        return "@everyone"
    return None


def build_event(d, trigger, source):
    """Queue event (field union shared by gateway and REST paths)."""
    author = d.get("author") or {}
    return {
        "message_id": str(d.get("id") or ""),
        "channel_id": str(d.get("channel_id") or ""),
        "guild_id": (str(d["guild_id"]) if d.get("guild_id") else None),
        "author_id": str(author.get("id") or ""),
        "author_is_bot": bool(author.get("bot")),
        "content": d.get("content") or "",
        "trigger": trigger,
        "received_at": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "targets": ["self"] if trigger == "@bot" else ["everyone"],
    }


def enqueue(event, queue_path=QUEUE_PATH):
    """Append event to the wake queue unless its message_id is queued.

    flock read-check-append, flush + fsync. Malformed existing lines
    are tolerated. Returns True when appended, False when the
    message_id was already present (duplicate -- e.g. gateway and
    REST both saw it). Raises OSError on write failure so callers do
    not advance any watermark past an unqueued event.
    """
    message_id = str(event.get("message_id") or "")
    if not message_id:
        raise ValueError("event without message_id cannot be queued")
    parent = os.path.dirname(os.path.abspath(queue_path))
    os.makedirs(parent, exist_ok=True)
    with open(queue_path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            fh.seek(0)
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    existing = json.loads(line)
                except ValueError:
                    continue  # bad line: tolerated, hook flags it
                if isinstance(existing, dict) \
                        and str(existing.get("message_id") or "") == message_id:
                    return False
            fh.seek(0, os.SEEK_END)
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
            return True
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def load_state(state_path=STATE_PATH):
    """Read state.json; missing/corrupt file reads as {}."""
    try:
        with open(state_path, encoding="utf-8") as fh:
            state = json.load(fh)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def update_state(updates, state_path=STATE_PATH):
    """Merge updates into state.json under flock; returns new state.

    A value of None deletes the key. Other writers' keys are
    preserved (poll_watermark / woken_watermark / inflight each have
    a single writer, but they share this one file).
    """
    parent = os.path.dirname(os.path.abspath(state_path))
    os.makedirs(parent, exist_ok=True)
    # Lock a sidecar file: the state file itself is replaced by
    # os.replace below, which would drop a lock held on the old inode.
    lock_path = state_path + ".lock"
    with open(lock_path, "a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            state = load_state(state_path)
            for key, value in updates.items():
                if value is None:
                    state.pop(key, None)
                else:
                    state[key] = value
            tmp = f"{state_path}.tmp.{os.getpid()}"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(state, fh, ensure_ascii=False)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, state_path)
            return state
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
