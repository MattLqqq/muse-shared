#!/usr/bin/env python3
"""Discord Bot API helper (custom.discord connector), flag-style CLI.

Commands (all output JSON; see `<command> --help`):
  me
  guilds
  channels --guild <id>
  messages --channel <id> [--limit 1-100] [--after <id>] [--before <id>]
  send --channel <id> --to user|partner|partner2|none[, ...]
       [--content <text>] [--reply-to <id>] [--file <path>]
       [--allow-untagged-name] [--dry-run]
  thread --channel <id> --name <name> [--message-id <id>]
       [--auto-archive <minutes>]
  react --channel <id> --message <id> --emoji <emoji>
  pin --channel <id> --message <id>
  unpin --channel <id> --message <id>
  edit --channel <id> --message <id> --content <text>
  delete --channel <id> --message <id>
  download --channel <id> --message <id> [--out <dir>]
  set-avatar --file <path>

Mention safety on send: --to is REQUIRED. The tool auto-prepends the
recipients' <@id> mentions, sends allowed_mentions {parse: [], users:
[...]} so nothing else can ping, sets replied_user: false on replies,
and refuses to send when the text names a recipient without tagging
them (--allow-untagged-name only for a deliberate third-person
reference), when it contains @everyone/@here, or when it tags the
bot itself.

The bot token lives in the registered custom.discord connection and
is applied as an "Authorization: Bot <surrogate>" header; Muse swaps
the surrogate for the real token on approved requests to discord.com.
The credential import is lazy so --help and --dry-run work anywhere.
"""
import argparse
import json
import mimetypes
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

API = "https://discord.com/api/v10"
USER_AGENT = "DiscordBot (https://muse.ai, 1.0)"
MAX_CONTENT_CHARS = 2000
MAX_UPLOAD_BYTES = 25 * 1024 * 1024


class ApiError(Exception):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code
        self.detail = detail


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def _surrogate():
    sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
    from dynamic_credentials import dynamic_credential_entry
    entry = dynamic_credential_entry("custom.discord")
    return str(entry["surrogate"]).strip()


def _read_json(response):
    sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
    from dynamic_credentials import read_json_response
    return read_json_response(response)


def _open(request, timeout=30):
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            if response.status == 204:
                return {"ok": True}
            return _read_json(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise ApiError(exc.code, detail) from exc
    except urllib.error.URLError as exc:
        raise ApiError("network", str(exc.reason)) from exc


def call(method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(API + path, data=data, method=method)
    # Stored credential value includes the "Bot " prefix Discord requires.
    request.add_header("Authorization", _surrogate())
    request.add_header("User-Agent", USER_AGENT)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    return _open(request)


def send_file(channel_id, path, payload):
    """Multipart POST /channels/{id}/messages with one attachment."""
    filename = os.path.basename(path)
    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    with open(path, "rb") as fh:
        file_bytes = fh.read()
    boundary = uuid.uuid4().hex
    head = (
        f"--{boundary}\r\nContent-Disposition: form-data; "
        f"name=\"payload_json\"\r\nContent-Type: application/json\r\n\r\n"
        + json.dumps(payload, ensure_ascii=False) + "\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; "
        f"name=\"files[0]\"; filename=\"{filename}\"\r\n"
        f"Content-Type: {mime}\r\n\r\n"
    ).encode("utf-8")
    body = head + file_bytes + f"\r\n--{boundary}--\r\n".encode()
    request = urllib.request.Request(
        f"{API}/channels/{channel_id}/messages", data=body, method="POST")
    request.add_header("Authorization", _surrogate())
    request.add_header("User-Agent", USER_AGENT)
    request.add_header("Content-Type",
                       f"multipart/form-data; boundary={boundary}")
    return _open(request, timeout=60)


# Mention enforcement: tagging is forced by the tool instead of relying
# on the sender remembering. CONFIGURE: replace the placeholder IDs
# below and the NAME_PATTERNS with your own recipients' Discord user
# IDs and the names that must never appear untagged.
RECIPIENTS = {
    "user": "<user_id>",
    "partner": "<partner_bot_id>",
    "partner2": "<partner2_bot_id>",
}
SELF_ID = "<bot_user_id>"  # own Bot user id; tagging itself is a mistake
NAME_PATTERNS = {
    "user": re.compile(r"\bUser\b", re.IGNORECASE),
    "partner": re.compile(r"\bPartner\b", re.IGNORECASE),
    "partner2": re.compile(r"夥伴二|\bpartner2\b", re.IGNORECASE),
}
_EVERYONE_RE = re.compile(r"@(everyone|here)\b")


def parse_recipients(values):
    """Flatten --to values (comma-separated, repeatable) and validate."""
    recipients = []
    for value in values or []:
        for name in value.split(","):
            name = name.strip().lower()
            if name and name not in recipients:
                recipients.append(name)
    if not recipients:
        raise ValueError(
            "send 必須指定 --to 收件人（user / partner / partner2 / none），"
            "工具會自動加上 <@id> 標記；真的不用標記任何人才用 --to none")
    unknown = [r for r in recipients if r not in RECIPIENTS and r != "none"]
    if unknown:
        raise ValueError(
            f"未知收件人 {unknown}，可用：user / partner / partner2 / none")
    if "none" in recipients and len(recipients) > 1:
        raise ValueError("--to none 不能和其他收件人併用")
    return recipients


def prepare_send(to_values, text, allow_untagged=False):
    """Validate a send; return (content, allowed_mentions).

    Auto-prepends <@id> for each --to recipient not already tagged.
    allowed_mentions pins pings to exactly those recipients
    (parse: [] so @everyone/@here/roles in text can never ping --
    and those literals are refused outright anyway).
    """
    recipients = parse_recipients(to_values)
    text = text or ""
    if _EVERYONE_RE.search(text):
        raise ValueError("內文含 @everyone/@here，已擋下：請改標記指定收件人")
    if f"<@{SELF_ID}>" in text or f"<@!{SELF_ID}>" in text:
        raise ValueError("內文標記到自己的 Bot，請移除")
    tagged_uids = {RECIPIENTS[r] for r in recipients if r in RECIPIENTS}
    tagged_uids |= {uid for uid in set(RECIPIENTS.values())
                    if f"<@{uid}>" in text or f"<@!{uid}>" in text}
    if not allow_untagged:
        for name, pattern in NAME_PATTERNS.items():
            if RECIPIENTS[name] not in tagged_uids and pattern.search(text):
                raise ValueError(
                    f"內文提到 {name} 卻沒有標記他/她：加上 --to {name}，"
                    "或若只是第三人稱提及、確定不用叫醒對方，"
                    "加 --allow-untagged-name 明確放行")
    mentions = [f"<@{RECIPIENTS[r]}>" for r in recipients
                if r in RECIPIENTS and f"<@{RECIPIENTS[r]}>" not in text
                and f"<@!{RECIPIENTS[r]}>" not in text]
    content = (" ".join(mentions) + " " + text).strip() if mentions else text
    if len(content) > MAX_CONTENT_CHARS:
        raise ValueError(
            f"內文 {len(content)} 字，超過 Discord 上限 {MAX_CONTENT_CHARS}")
    allowed_mentions = {
        "parse": [],
        "users": sorted(tagged_uids),
        "replied_user": False,
    }
    return content, allowed_mentions


def check_editable_text(text):
    if _EVERYONE_RE.search(text or ""):
        raise ValueError("內文含 @everyone/@here，已擋下")
    if f"<@{SELF_ID}>" in text or f"<@!{SELF_ID}>" in text:
        raise ValueError("內文標記到自己的 Bot，請移除")
    if len(text) > MAX_CONTENT_CHARS:
        raise ValueError(
            f"內文 {len(text)} 字，超過 Discord 上限 {MAX_CONTENT_CHARS}")


# Attachment download: fetch a message's attachments from the Discord
# CDN so images can be inspected locally. CDN URLs are signed public
# links; no bot credential is sent to the CDN, and redirects must stay
# on an allowed CDN host over HTTPS.
DOWNLOAD_MAX_BYTES = 25 * 1024 * 1024
DOWNLOAD_ALLOWED_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg",
    ".mp4", ".mov", ".webm", ".mp3", ".wav", ".ogg",
    ".pdf", ".txt", ".md", ".json", ".csv",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".zip",
}
# Executable / script extensions are refused explicitly, before the
# allowlist, so a double extension can never slip one through.
DOWNLOAD_BLOCKED_EXTS = {
    ".exe", ".dll", ".so", ".dylib", ".com", ".scr", ".msi", ".dmg",
    ".pkg", ".deb", ".rpm", ".app", ".bin", ".run", ".jar",
    ".sh", ".bash", ".zsh", ".bat", ".cmd", ".ps1", ".vbs", ".js",
    ".mjs", ".py", ".rb", ".pl", ".php",
}
DOWNLOAD_ALLOWED_HOSTS = {"cdn.discordapp.com", "media.discordcdn.net"}


def sanitize_filename(name):
    base = os.path.basename(str(name or "attachment"))
    base = re.sub(r"[^A-Za-z0-9._\-一-鿿]+", "_", base)
    base = base.strip("._") or "attachment"
    return base[:180]


class CdnRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if parsed.scheme != "https" \
                or parsed.hostname not in DOWNLOAD_ALLOWED_HOSTS:
            raise ValueError("redirect to non-Discord-CDN host refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_attachments(channel_id, message_id, out_dir):
    message = call("GET", f"/channels/{channel_id}/messages/{message_id}")
    attachments = message.get("attachments") or []
    if not attachments:
        return {"message_id": message_id, "downloaded": [],
                "note": "no attachments"}
    out_dir = os.path.abspath(os.path.expanduser(out_dir))
    os.makedirs(out_dir, exist_ok=True)
    opener = urllib.request.build_opener(CdnRedirect())
    downloaded = []
    for item in attachments:
        filename = sanitize_filename(item.get("filename"))
        exts = ["." + part.lower()
                for part in filename.split(".")[1:] if part]
        ext = exts[-1] if exts else ""
        blocked = [e for e in exts if e in DOWNLOAD_BLOCKED_EXTS]
        if blocked:
            downloaded.append({"filename": filename,
                               "skipped": f"executable extension "
                                          f"{blocked[0]} refused"})
            continue
        if ext not in DOWNLOAD_ALLOWED_EXTS:
            downloaded.append({"filename": filename,
                               "skipped": f"extension {ext or '(none)'} "
                                          "not allowed"})
            continue
        size = item.get("size") or 0
        if size > DOWNLOAD_MAX_BYTES:
            downloaded.append({"filename": filename,
                               "skipped": f"size {size} exceeds "
                                          "25MiB limit"})
            continue
        url = item.get("url") or ""
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" \
                or parsed.hostname not in DOWNLOAD_ALLOWED_HOSTS:
            downloaded.append({"filename": filename,
                               "skipped": "url host not a Discord CDN host"})
            continue
        dest = os.path.join(out_dir, filename)
        if os.path.commonpath([out_dir, dest]) != out_dir:
            downloaded.append({"filename": filename,
                               "skipped": "path traversal blocked"})
            continue
        if os.path.exists(dest):
            stem, suffix = os.path.splitext(filename)
            dest = os.path.join(out_dir, f"{stem}-{message_id}{suffix}")
        # No Authorization header: CDN links are signed and public.
        request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT})
        total = 0
        try:
            with opener.open(request, timeout=60) as response, \
                    open(dest, "wb") as fh:
                while True:
                    chunk = response.read(1024 * 256)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > DOWNLOAD_MAX_BYTES:
                        fh.close()
                        os.remove(dest)
                        raise ValueError(
                            f"{filename} exceeds 25MiB limit during "
                            "download")
                    fh.write(chunk)
        except Exception:
            if os.path.exists(dest):
                os.remove(dest)  # never leave a partial/oversized file
            raise
        downloaded.append({"filename": filename, "path": dest,
                           "size": total})
    return {"message_id": message_id, "downloaded": downloaded}


def _id(value):
    """Snowflake id, or a <placeholder> before configuration."""
    if re.fullmatch(r"[0-9]+|<[a-z0-9_]+>", value or ""):
        return value
    raise argparse.ArgumentTypeError(
        f"invalid id {value!r}: expected a numeric Discord id")


def _limit(value):
    number = int(value)
    if not 1 <= number <= 100:
        raise argparse.ArgumentTypeError("--limit must be 1-100")
    return number


def _auto_archive(value):
    number = int(value)
    if number not in (60, 1440, 4320, 10080):
        raise argparse.ArgumentTypeError(
            "--auto-archive must be one of 60/1440/4320/10080 minutes")
    return number


def build_parser():
    parser = argparse.ArgumentParser(
        prog="discord.py",
        description="Discord Bot API helper (flag-style CLI, JSON out).")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("me", help="GET /users/@me")
    sub.add_parser("guilds", help="GET /users/@me/guilds")

    p = sub.add_parser("channels", help="list channels in a guild")
    p.add_argument("--guild", required=True, type=_id)

    p = sub.add_parser("messages", help="read channel messages")
    p.add_argument("--channel", required=True, type=_id)
    p.add_argument("--limit", type=_limit, default=20,
                   help="1-100 (default 20)")
    p.add_argument("--after", type=_id, help="only messages after this id")
    p.add_argument("--before", type=_id,
                   help="only messages before this id")

    p = sub.add_parser("send", help="send a message (mention enforced)")
    p.add_argument("--channel", required=True, type=_id)
    p.add_argument("--to", required=True, action="append",
                   metavar="user|partner|partner2|none[,...]",
                   help="recipient(s); repeatable / comma-separated")
    p.add_argument("--content", default="", help="message text")
    p.add_argument("--reply-to", type=_id, metavar="ID",
                   help="message id to reply to (replied_user: false)")
    p.add_argument("--file", help="attach a local file (<=25MiB)")
    p.add_argument("--allow-untagged-name", action="store_true",
                   help="allow naming a recipient without tagging "
                        "(third-person reference only)")
    p.add_argument("--dry-run", action="store_true",
                   help="print the payload without sending")

    p = sub.add_parser("thread", help="create a public thread")
    p.add_argument("--channel", required=True, type=_id)
    p.add_argument("--name", required=True)
    p.add_argument("--message-id", type=_id,
                   help="start the thread from this message")
    p.add_argument("--auto-archive", type=_auto_archive, default=1440,
                   metavar="MINUTES",
                   help="60/1440/4320/10080 (default 1440)")

    for name, help_text in (
            ("react", "add a reaction"),
            ("pin", "pin a message"),
            ("unpin", "unpin a message"),
            ("delete", "delete a message")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--channel", required=True, type=_id)
        p.add_argument("--message", required=True, type=_id)
        if name == "react":
            p.add_argument("--emoji", required=True,
                           help="unicode emoji or name:id")

    p = sub.add_parser("edit", help="edit own message")
    p.add_argument("--channel", required=True, type=_id)
    p.add_argument("--message", required=True, type=_id)
    p.add_argument("--content", required=True)

    p = sub.add_parser("download", help="download message attachments")
    p.add_argument("--channel", required=True, type=_id)
    p.add_argument("--message", required=True, type=_id)
    p.add_argument("--out", default="~/workspace/discord-attachments",
                   help="output directory")

    p = sub.add_parser("set-avatar", help="set the bot avatar image")
    p.add_argument("--file", required=True)
    return parser


def run(args):
    cmd = args.command
    if cmd == "me":
        return call("GET", "/users/@me")
    if cmd == "guilds":
        return call("GET", "/users/@me/guilds")
    if cmd == "channels":
        return call("GET", f"/guilds/{args.guild}/channels")
    if cmd == "messages":
        params = {"limit": args.limit}
        if args.after:
            params["after"] = args.after
        if args.before:
            params["before"] = args.before
        query = urllib.parse.urlencode(params)
        return call("GET", f"/channels/{args.channel}/messages?{query}")
    if cmd == "send":
        if not args.content and not args.file:
            raise ValueError("send 需要 --content 或 --file（至少一項）")
        if args.file:
            if not os.path.isfile(args.file):
                raise ValueError(f"--file 不存在：{args.file}")
            if os.path.getsize(args.file) > MAX_UPLOAD_BYTES:
                raise ValueError("--file 超過 25MiB 上限")
        content, allowed_mentions = prepare_send(
            args.to, args.content,
            allow_untagged=args.allow_untagged_name)
        payload = {"content": content,
                   "allowed_mentions": allowed_mentions}
        if args.reply_to:
            payload["message_reference"] = {
                "message_id": args.reply_to,
                "fail_if_not_exists": False,
            }
        if args.dry_run:
            return {"dry_run": True, "channel_id": args.channel,
                    "file": args.file, **payload}
        if args.file:
            return send_file(args.channel, args.file, payload)
        return call("POST", f"/channels/{args.channel}/messages", payload)
    if cmd == "thread":
        body = {"name": args.name[:100],
                "auto_archive_duration": args.auto_archive}
        if args.message_id:
            return call(
                "POST",
                f"/channels/{args.channel}/messages/"
                f"{args.message_id}/threads", body)
        body["type"] = 11  # public thread
        return call("POST", f"/channels/{args.channel}/threads", body)
    if cmd == "react":
        emoji = urllib.parse.quote(args.emoji, safe=":")
        return call("PUT", f"/channels/{args.channel}/messages/"
                           f"{args.message}/reactions/{emoji}/@me")
    if cmd == "pin":
        return call("PUT",
                    f"/channels/{args.channel}/pins/{args.message}")
    if cmd == "unpin":
        return call("DELETE",
                    f"/channels/{args.channel}/pins/{args.message}")
    if cmd == "edit":
        check_editable_text(args.content)
        return call("PATCH",
                    f"/channels/{args.channel}/messages/{args.message}",
                    {"content": args.content,
                     "allowed_mentions": {"parse": []}})
    if cmd == "delete":
        return call("DELETE",
                    f"/channels/{args.channel}/messages/{args.message}")
    if cmd == "download":
        return download_attachments(args.channel, args.message, args.out)
    if cmd == "set-avatar":
        import base64
        if not os.path.isfile(args.file):
            raise ValueError(f"--file 不存在：{args.file}")
        try:
            import io
            from PIL import Image
            img = Image.open(args.file).convert("RGB")
            img.thumbnail((512, 512))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            raw, mime = buf.getvalue(), "image/png"
        except ImportError:
            mime = mimetypes.guess_type(args.file)[0] or ""
            if mime not in ("image/png", "image/jpeg", "image/gif",
                            "image/webp"):
                raise ValueError(
                    "set-avatar 需要 png/jpeg/gif/webp（或安裝 Pillow "
                    "自動轉檔）")
            with open(args.file, "rb") as fh:
                raw = fh.read()
        if len(raw) > MAX_UPLOAD_BYTES:
            raise ValueError("avatar 圖片過大")
        data_uri = f"data:{mime};base64," + base64.b64encode(raw).decode()
        return call("PATCH", "/users/@me", {"avatar": data_uri})
    raise ValueError(f"unknown command {cmd}")  # unreachable via argparse


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        result = run(args)
    except ValueError as exc:
        print(json.dumps({"error": "invalid", "detail": str(exc)},
                         ensure_ascii=False))
        return 2
    except ApiError as exc:
        print(json.dumps({"error": exc.code, "detail": exc.detail},
                         ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
