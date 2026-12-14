#!/usr/bin/env python3
"""Discord Gateway listener (primary wake path).

Connects as the read-only listener bot, watches guild messages that
explicitly mention our bot (or @everyone from a human), and queues a
wake event via discord_common.enqueue (source="gateway"). The REST
poller (rest_poller.py) covers messages missed while this process or
the VM was down; queue dedup by message_id makes the overlap safe.

The token is read from token.txt next to this script (mode 0600) and
is never logged. Trigger policy and queue/state formats live in
discord_common.py -- shared with the REST poller, do not fork them.
"""
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "vendor"))
try:
    import websockets
except ImportError:  # tests / py_compile without the dependency
    websockets = None

import discord_common as common  # noqa: E402

TOKEN_PATH = os.path.join(BASE, "token.txt")
LOG_PATH = os.path.join(BASE, "gateway_listener.log")
BOT_ID = common.BOT_ID
LISTENER_ID = common.LISTENER_ID
trigger_for = common.trigger_for
GATEWAY = "wss://gateway.discord.gg/?v=10&encoding=json"
# Backoff resets only after the connection stayed READY/RESUMED this
# long: a connect-then-drop loop must keep backing off instead of
# retrying every second.
STABLE_RESET_SECONDS = 60
# GUILD_MESSAGES (1<<9) | MESSAGE_CONTENT (1<<15) = 33280. No other
# intents: this bot only reads guild message content.
INTENTS = (1 << 9) | (1 << 15)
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


def backoff_should_reset(stable_since, now):
    """True once READY/RESUMED has held for STABLE_RESET_SECONDS."""
    return stable_since is not None \
        and now - stable_since >= STABLE_RESET_SECONDS


class Listener:
    def __init__(self, token, queue_path=common.QUEUE_PATH):
        self.token = token
        self.queue_path = queue_path
        self.seq = None
        self.session_id = None
        self.resume_url = None
        # Monotonic time of READY/RESUMED; gates backoff reset.
        self.stable_since = None
        self.hb_pending = False

    def invalidate_session(self):
        """Drop all resumable state (resume_url included)."""
        self.session_id = None
        self.seq = None
        self.resume_url = None

    def next_url(self):
        """Resume URL only when there is a session to resume."""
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
                # Previous heartbeat never ACKed (op 11): zombie /
                # half-open connection, force reconnect instead of
                # waiting forever.
                log("heartbeat ACK missing, closing for reconnect")
                await ws.close(code=4000)
                return
            self.hb_pending = True
            await ws.send(json.dumps({"op": 1, "d": self.seq}))

    def handle_message(self, d):
        """Queue a wake event if the message triggers; returns bool."""
        trigger = trigger_for(d)
        if trigger is None:
            return False
        event = common.build_event(d, trigger, source="gateway")
        if not event["message_id"]:
            return False
        author = d.get("author") or {}
        try:
            appended = common.enqueue(event, self.queue_path)
        except OSError as exc:
            # Not queued = not consumed; the REST poller will re-see
            # this message and queue it. Duplicate-on-replay beats
            # silent loss.
            log(f"wake queue failed for message "
                f"{event['message_id']}: {exc!r}")
            return False
        if appended:
            log(f"mention detected ({trigger}) "
                f"channel={event['channel_id']} "
                f"message={event['message_id']} "
                f"author={author.get('username')}")
        return appended

    async def run_once(self, url):
        self.stable_since = None
        self.hb_pending = False
        async with websockets.connect(url, max_size=2**22,
                                      open_timeout=30) as ws:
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
                                    "browser": "discord-gateway-listener",
                                    "device": "discord-gateway-listener",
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
            except Exception as exc:  # noqa: BLE001
                code = getattr(exc, "code", None)
                if websockets is not None and isinstance(
                        exc, websockets.ConnectionClosed):
                    log(f"connection closed code={code}")
                    if code in FATAL_CLOSE:
                        log("fatal close code, stopping")
                        return
                    if code in (4007, 4009):
                        self.invalidate_session()
                else:
                    log(f"connection error: {exc!r}")
            # Reset only if this connection held READY/RESUMED for
            # >=60s, however it ended; connect-then-drop keeps
            # backing off (1s doubling to a 60s cap).
            if backoff_should_reset(self.stable_since, time.monotonic()):
                backoff = 1
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)


def main():
    if websockets is None:
        log("websockets package missing "
            "(pip install websockets, or vendor/ next to this file)")
        return 1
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
    log("gateway listener starting")
    asyncio.run(Listener(token).run_forever())
    return 0


if __name__ == "__main__":
    sys.exit(main())
