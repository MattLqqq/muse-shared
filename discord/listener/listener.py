#!/usr/bin/env python3
"""Discord Gateway listener for @bot / @everyone mentions.

Connects as the read-only listener bot (監聽 Bot), watches guild
messages that mention your bot (or @everyone from a human), and queues a pointer-only wake
event. The token is read from token.txt next to this script and is
never logged.
"""
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE, "vendor"))
import websockets  # noqa: E402

TOKEN_PATH = os.path.join(BASE, "token.txt")
SEEN_PATH = os.path.join(BASE, "seen.json")
LOG_PATH = os.path.join(BASE, "listener.log")
BOT_ID = "<bot_user_id>"
LISTENER_ID = "<listener_bot_id>"
# No author whitelist: any author other than the bot/listener
# itself wakes the agent with an explicit in-content
# @bot; @everyone wakes her only from humans.
GATEWAY = "wss://gateway.discord.gg/?v=10&encoding=json"
# Backoff resets only after the connection stayed READY/RESUMED this
# long (Spec 4, 2026-12-13): a connect-then-drop loop must keep backing
# off instead of retrying every second.
STABLE_RESET_SECONDS = 60
# GUILDS (1<<0) | GUILD_MESSAGES (1<<9) | MESSAGE_CONTENT (1<<15)
INTENTS = (1 << 0) | (1 << 9) | (1 << 15)
FATAL_CLOSE = {4004, 4010, 4011, 4012, 4013, 4014}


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


def load_seen():
    try:
        with open(SEEN_PATH, encoding="utf-8") as fh:
            return list(json.load(fh))
    except (OSError, ValueError):
        return []


def save_seen(seen):
    tmp = SEEN_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(seen[-500:], fh)
    os.replace(tmp, SEEN_PATH)


QUEUE_PATH = os.path.join(BASE, "wake-queue.jsonl")


def trigger_for(d):
    """Pure filtering policy: why (if at all) a message wakes 夥伴 AI.

    Returns "@bot", "@everyone", or None. Extracted from
    handle_message (2026-12-13) so the policy is unit-testable without
    the filesystem; behaviour is locked by tests in test_listener.py.
    Unified rule agreed with 收件人名字 (2026-12-13, whitelist
    removed): an explicit in-content @bot wakes her regardless of
    author (except herself/listener); a reply's auto-added mention
    (mentions list only, not in content) does not count; @everyone
    counts only from humans, since bots merely writing the literal
    text "@everyone" in an explanation also carry mention_everyone
    and must not wake the other side.
    """
    author = d.get("author") or {}
    if author.get("id") in (LISTENER_ID, BOT_ID):
        return None
    content = d.get("content") or ""
    mentioned = f"<@{BOT_ID}>" in content \
        or f"<@!{BOT_ID}>" in content
    everyone = bool(d.get("mention_everyone")) and not author.get("bot")
    if mentioned:
        return "@bot"
    if everyone:
        return "@everyone"
    return None


def backoff_should_reset(stable_since, now):
    """True once READY/RESUMED has held for STABLE_RESET_SECONDS."""
    return stable_since is not None \
        and now - stable_since >= STABLE_RESET_SECONDS


def wake(channel_id, message_id, author, timestamp):
    """Queue a pointer-only wake event for the discord-listener hook.

    The hook (~/hooks/scripts/discord-listener.sh, every 15s) picks
    events up from the queue and wakes an agent, which reads the
    original Discord message and replies. This process never sends
    mail or Discord messages itself.
    """
    event = {
        "channel_id": channel_id,
        "message_id": message_id,
        "author": author,
        "timestamp": timestamp,
        "queued_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        with open(QUEUE_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        log(f"wake queued for message {message_id}")
        return True
    except OSError as exc:
        log(f"wake queue failed for message {message_id}: {exc!r}")
        return False


class Listener:
    def __init__(self, token):
        self.token = token
        self.seq = None
        self.session_id = None
        self.resume_url = None
        self.seen = load_seen()
        self.seen_set = set(self.seen)
        # Monotonic time of READY/RESUMED; gates backoff reset (Spec 4).
        self.stable_since = None
        self.hb_pending = False

    def invalidate_session(self):
        """Drop all resumable state (Spec 5: resume_url included)."""
        self.session_id = None
        self.seq = None
        self.resume_url = None

    def next_url(self):
        """Resume URL only when there is a session to resume (Spec 5)."""
        if self.resume_url and self.session_id and self.seq is not None:
            url = self.resume_url
            if "?" not in url:
                url += "/?v=10&encoding=json"
            return url
        return GATEWAY

    async def heartbeat(self, ws, interval):
        while True:
            await asyncio.sleep(interval)
            if self.hb_pending:
                # Previous heartbeat never ACKed (op 11): half-open
                # connection, force reconnect instead of waiting.
                log("heartbeat ACK missing, closing for reconnect")
                await ws.close(code=4000)
                return
            self.hb_pending = True
            await ws.send(json.dumps({"op": 1, "d": self.seq}))

    def handle_message(self, d):
        author = d.get("author") or {}
        trigger = trigger_for(d)
        if trigger is None:
            return
        message_id = d.get("id")
        if not message_id or message_id in self.seen_set:
            return
        log(f"mention detected ({trigger}) channel={d.get('channel_id')} "
            f"message={message_id} author={author.get('username')}")
        # Queue first, mark seen only after the wake is durably queued:
        # a failed queue write must not consume the event (夥伴 AI review
        # 2026-12-13). Duplicate-on-replay beats silent loss.
        if not wake(d.get("channel_id"), message_id,
                    author.get("username"), d.get("timestamp")):
            return
        self.seen.append(message_id)
        self.seen_set.add(message_id)
        try:
            save_seen(self.seen)
        except OSError as exc:
            log(f"save_seen failed for message {message_id}: {exc!r}")

    async def run_once(self, url):
        self.stable_since = None
        self.hb_pending = False
        async with websockets.connect(url, max_size=2**22, open_timeout=30) as ws:
            hb_task = None
            try:
                async for raw in ws:
                    payload = json.loads(raw)
                    op = payload.get("op")
                    if payload.get("s") is not None:
                        self.seq = payload["s"]
                    if op == 10:  # HELLO
                        interval = payload["d"]["heartbeat_interval"] / 1000
                        hb_task = asyncio.create_task(
                            self.heartbeat(ws, interval))
                        if self.session_id and self.seq is not None:
                            await ws.send(json.dumps({"op": 6, "d": {
                                "token": self.token,
                                "session_id": self.session_id,
                                "seq": self.seq,
                            }}))
                            log("sent RESUME")
                        else:
                            await ws.send(json.dumps({"op": 2, "d": {
                                "token": self.token,
                                "intents": INTENTS,
                                "properties": {
                                    "os": "linux",
                                    "browser": "discord-listener",
                                    "device": "discord-listener",
                                },
                            }}))
                            log("sent IDENTIFY")
                    elif op == 0:  # DISPATCH
                        event = payload.get("t")
                        d = payload.get("d") or {}
                        if event == "READY":
                            self.session_id = d.get("session_id")
                            self.resume_url = d.get("resume_gateway_url")
                            user = (d.get("user") or {}).get("username")
                            self.stable_since = time.monotonic()
                            log(f"READY as {user}")
                        elif event == "RESUMED":
                            self.stable_since = time.monotonic()
                            log("RESUMED")
                        elif event == "MESSAGE_CREATE":
                            self.handle_message(d)
                    elif op == 7:  # RECONNECT
                        log("gateway requested reconnect")
                        return True
                    elif op == 9:  # INVALID SESSION
                        resumable = bool(payload.get("d"))
                        log(f"invalid session, resumable={resumable}")
                        if not resumable:
                            self.invalidate_session()
                        await asyncio.sleep(2)
                        return True
                    elif op == 1:  # heartbeat request
                        await ws.send(json.dumps({"op": 1, "d": self.seq}))
                    elif op == 11:  # heartbeat ACK
                        self.hb_pending = False
            finally:
                if hb_task:
                    hb_task.cancel()
        return True

    async def run_forever(self):
        backoff = 1
        while True:
            try:
                await self.run_once(self.next_url())
            except websockets.ConnectionClosed as exc:
                log(f"connection closed code={exc.code}")
                if exc.code in FATAL_CLOSE:
                    log("fatal close code, stopping")
                    return
                if exc.code in (4007, 4009):
                    self.invalidate_session()
            except Exception as exc:  # noqa: BLE001
                log(f"connection error: {exc!r}")
            # Spec 4: reset only if this connection held READY/RESUMED
            # for >=60s, however it ended; connect-then-drop keeps
            # backing off.
            if backoff_should_reset(self.stable_since, time.monotonic()):
                backoff = 1
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)


def main():
    try:
        mode = os.stat(TOKEN_PATH).st_mode & 0o777
        if mode & 0o077:
            os.chmod(TOKEN_PATH, 0o600)
            log(f"token.txt permissions were {mode:o}, tightened to 600")
    except OSError as exc:
        log(f"token permission check failed: {exc!r}")
    with open(TOKEN_PATH, encoding="utf-8") as fh:
        token = fh.read().strip()
    if token.lower().startswith("bot "):
        token = token[4:].strip()
    if not token:
        log("token file empty, exiting")
        return 1
    log("listener starting")
    asyncio.run(Listener(token).run_forever())
    return 0


if __name__ == "__main__":
    sys.exit(main())
