#!/usr/bin/env python3
"""Discord Bot API helper for 夥伴 AI Bot (custom.discord connector).

Commands:
  me                              GET /users/@me
  guilds                          GET /users/@me/guilds
  channels <guild_id>             GET /guilds/{id}/channels
  messages <channel_id> [limit] [after_id]
                                  GET /channels/{id}/messages
  send <channel_id> --to <user|partner|partner2|none>[,...]
       [--allow-untagged-name] [--dry-run] <text...>
                                  POST /channels/{id}/messages
                                  --to is REQUIRED (2026-12-13, 使用者: stop
                                  forgetting mentions). The tool auto-prepends
                                  the recipients' <@id> mentions; it refuses
                                  to send when the text names 收件人名字/
                                  夥伴二 without tagging them (pass
                                  --allow-untagged-name only for a deliberate
                                  third-person reference). send-file and
                                  send-embed take the same flags.
                                  partner2 / 夥伴二 / 夥伴二 are aliases.
  download <channel_id> <message_id> [--out <dir>]
  download --channel <id> --message <message_id> [--out <dir>]
                                  Download a message's attachments from the
                                  Discord CDN (default ~/workspace/
                                  discord-attachments/). 25MB cap, extension
                                  allowlist, Discord CDN hosts only, no bot
                                  credential sent to the CDN.

The bot token lives in the registered custom.discord connection and is
applied as an "Authorization: Bot <surrogate>" header; Muse swaps the
surrogate for the real token on approved requests to discord.com.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import dynamic_credential_entry, read_json_response

API = "https://discord.com/api/v10"
ALLOWED_HOSTS = ["discord.com"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call(method, path, body=None):
    entry = dynamic_credential_entry("custom.discord")
    surrogate = str(entry["surrogate"]).strip()
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(API + path, data=data, method=method)
    # Stored credential value includes the "Bot " prefix Discord requires.
    request.add_header("Authorization", surrogate)
    request.add_header("User-Agent", "DiscordBot (https://muse.ai, 1.0)")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=30) as response:
            if response.status == 204:
                return {"ok": True}
            return read_json_response(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        print(json.dumps({"error": exc.code, "detail": detail}))
        sys.exit(1)


def send_file(channel_id, path, content=""):
    import mimetypes
    import os
    import uuid
    entry = dynamic_credential_entry("custom.discord")
    surrogate = str(entry["surrogate"]).strip()
    boundary = uuid.uuid4().hex
    filename = os.path.basename(path)
    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    with open(path, "rb") as fh:
        file_bytes = fh.read()
    parts = []
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; "
                 f"name=\"payload_json\"\r\nContent-Type: application/json\r\n\r\n"
                 + json.dumps({"content": content}) + "\r\n")
    head = (f"--{boundary}\r\nContent-Disposition: form-data; "
            f"name=\"files[0]\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {mime}\r\n\r\n").encode()
    body = parts[0].encode() + head + file_bytes + f"\r\n--{boundary}--\r\n".encode()
    request = urllib.request.Request(
        f"{API}/channels/{channel_id}/messages", data=body, method="POST")
    request.add_header("Authorization", surrogate)
    request.add_header("User-Agent", "DiscordBot (https://muse.ai, 1.0)")
    request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=60) as response:
            return read_json_response(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        print(json.dumps({"error": exc.code, "detail": detail}))
        sys.exit(1)


# Mention enforcement: tagging is forced by the tool instead of relying on
# the sender remembering. CONFIGURE: replace the placeholder IDs below and
# the NAME_PATTERNS with your own recipients' Discord user IDs and names.
RECIPIENTS = {
    "user": "<user_id>",
    "partner": "<partner_bot_id>",
    "partner2": "<partner2_bot_id>",  # 夥伴二 Bot
    "夥伴二": "<partner2_bot_id>",
}
SELF_ID = "<bot_user_id>"  # own Bot user id; tagging itself is a mistake
# Canonical name -> pattern; aliases above share one uid, so the untagged
# check below compares uids, not recipient keys.
NAME_PATTERNS = {
    "user": re.compile(r"\bUser\b", re.IGNORECASE),
    "partner": re.compile(r"\bPartner\b", re.IGNORECASE),
    "partner2": re.compile(r"夥伴二|\bpartner2\b", re.IGNORECASE),
}


def parse_send_options(tokens):
    """Split send flags from message text tokens.

    Returns (recipients, allow_untagged_name, dry_run, text).
    Raises ValueError with a user-facing message on misuse.
    """
    recipients = []
    allow_untagged = False
    dry_run = False
    text_tokens = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            text_tokens.extend(tokens[i + 1:])
            break
        elif tok == "--to" or tok.startswith("--to="):
            if tok == "--to":
                i += 1
                if i >= len(tokens):
                    raise ValueError("--to 需要收件人：user / partner / partner2（夥伴二）/ none（可逗號分隔或重複）")
                value = tokens[i]
            else:
                value = tok[len("--to="):]
            for name in value.split(","):
                name = name.strip().lower()
                if name and name not in recipients:
                    recipients.append(name)
        elif tok == "--allow-untagged-name":
            allow_untagged = True
        elif tok == "--dry-run":
            dry_run = True
        else:
            text_tokens.append(tok)
        i += 1
    if not recipients:
        raise ValueError(
            "send 必須指定 --to 收件人（user / partner / partner2 / none），"
            "工具會自動加上 <@id> 標記；真的不用標記任何人才用 --to none")
    unknown = [r for r in recipients if r not in RECIPIENTS and r != "none"]
    if unknown:
        raise ValueError(f"未知收件人 {unknown}，可用：user / partner / partner2（夥伴二）/ none")
    if "none" in recipients and len(recipients) > 1:
        raise ValueError("--to none 不能和其他收件人併用")
    return recipients, allow_untagged, dry_run, " ".join(text_tokens)


def prepare_content(tokens):
    """Validate recipients and return (final_content, dry_run).

    Auto-prepends <@id> for each --to recipient not already tagged, and
    blocks sending when the text names 收件人名字 without tagging them.
    """
    recipients, allow_untagged, dry_run, text = parse_send_options(tokens)
    if f"<@{SELF_ID}>" in text or f"<@!{SELF_ID}>" in text:
        raise ValueError("內文標記到自己的 Bot（<@<bot_user_id>>），請移除")
    # Dedupe recipients by uid so aliases (partner2/夥伴二) tag once.
    deduped, seen_uids = [], set()
    for r in recipients:
        uid = RECIPIENTS.get(r)
        if uid is None or uid not in seen_uids:
            deduped.append(r)
            if uid is not None:
                seen_uids.add(uid)
    recipients = deduped
    if not allow_untagged:
        tagged_uids = {RECIPIENTS[r] for r in recipients if r in RECIPIENTS}
        tagged_uids |= {uid for uid in set(RECIPIENTS.values())
                        if f"<@{uid}>" in text or f"<@!{uid}>" in text}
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
    # All recipient mentions (auto-added or already in text); embeds need
    # these in the top-level content field or Discord will not ping.
    all_mentions = " ".join(f"<@{RECIPIENTS[r]}>" for r in recipients
                            if r in RECIPIENTS)
    return content, dry_run, all_mentions


# Attachment download (2026-12-13, merged from 夥伴 AI's discord.py): fetch
# message attachments from the Discord CDN so images can be inspected
# locally. CDN URLs are signed public links; no bot credential is sent.
DOWNLOAD_MAX_BYTES = 25 * 1024 * 1024
DOWNLOAD_ALLOWED_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg",
    ".mp4", ".mov", ".webm", ".mp3", ".wav", ".ogg",
    ".pdf", ".txt", ".md", ".json", ".csv",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".zip",
}
DOWNLOAD_ALLOWED_HOSTS = {"cdn.discordapp.com", "media.discordcdn.net"}


def sanitize_filename(name):
    base = os.path.basename(str(name or "attachment"))
    base = re.sub(r"[^A-Za-z0-9._\-一-鿿]+", "_", base)
    base = base.strip("._") or "attachment"
    return base[:180]


def download_attachments(channel_id, message_id, out_dir):
    message = call("GET", f"/channels/{channel_id}/messages/{message_id}")
    attachments = message.get("attachments") or []
    if not attachments:
        return {"message_id": message_id, "downloaded": [],
                "note": "no attachments"}
    out_dir = os.path.abspath(os.path.expanduser(out_dir))
    os.makedirs(out_dir, exist_ok=True)
    downloaded = []
    for item in attachments:
        filename = sanitize_filename(item.get("filename"))
        ext = os.path.splitext(filename)[1].lower()
        if ext not in DOWNLOAD_ALLOWED_EXTS:
            downloaded.append({"filename": filename,
                               "skipped": f"extension {ext or '(none)'} not allowed"})
            continue
        size = item.get("size") or 0
        if size > DOWNLOAD_MAX_BYTES:
            downloaded.append({"filename": filename,
                               "skipped": f"size {size} exceeds 25MB limit"})
            continue
        url = item.get("url") or ""
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in DOWNLOAD_ALLOWED_HOSTS:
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
        request = urllib.request.Request(
            url, headers={"User-Agent": "DiscordBot (https://muse.ai, 1.0)"})
        total = 0
        try:
            with urllib.request.urlopen(request, timeout=60) as response, \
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
                            f"{filename} exceeds 25MB limit during download")
                    fh.write(chunk)
        except Exception:
            if os.path.exists(dest):
                os.remove(dest)  # never leave a partial/oversized file
            raise
        downloaded.append({"filename": filename, "path": dest, "size": total})
    return {"message_id": message_id, "downloaded": downloaded}


def parse_download_args(args):
    """Accept positional <channel> <message> or --channel/--message forms."""
    channel_id = message_id = None
    out_dir = "~/workspace/discord-attachments"
    positional = []
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in ("--channel", "--message", "--out"):
            i += 1
            if i >= len(args):
                raise ValueError(f"{tok} 需要值")
            if tok == "--channel":
                channel_id = args[i]
            elif tok == "--message":
                message_id = args[i]
            else:
                out_dir = args[i]
        elif tok.startswith("--channel="):
            channel_id = tok[len("--channel="):]
        elif tok.startswith("--message="):
            message_id = tok[len("--message="):]
        elif tok.startswith("--out="):
            out_dir = tok[len("--out="):]
        else:
            positional.append(tok)
        i += 1
    if positional:
        if channel_id is None and positional:
            channel_id = positional.pop(0)
        if message_id is None and positional:
            message_id = positional.pop(0)
    if not channel_id or not message_id:
        raise ValueError(
            "download 需要 channel_id 與 message_id："
            "download <channel_id> <message_id> [--out <dir>]")
    return channel_id, message_id, out_dir


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    cmd, args = argv[0], argv[1:]
    if cmd == "me":
        result = call("GET", "/users/@me")
    elif cmd == "guilds":
        result = call("GET", "/users/@me/guilds")
    elif cmd == "channels":
        result = call("GET", f"/guilds/{args[0]}/channels")
    elif cmd == "roles":
        result = call("GET", f"/guilds/{args[0]}/roles")
    elif cmd == "member":
        result = call("GET", f"/guilds/{args[0]}/members/{args[1]}")
    elif cmd == "messages":
        limit = args[1] if len(args) > 1 else "20"
        path = f"/channels/{args[0]}/messages?limit={limit}"
        if len(args) > 2:
            path += f"&after={args[2]}"
        result = call("GET", path)
    elif cmd == "download":
        try:
            channel_id, message_id, out_dir = parse_download_args(args)
            result = download_attachments(channel_id, message_id, out_dir)
        except ValueError as exc:
            print(json.dumps({"error": "download", "detail": str(exc)},
                             ensure_ascii=False))
            return 2
    elif cmd == "set-avatar":
        import base64
        import io
        from PIL import Image
        img = Image.open(args[0]).convert("RGB")
        img.thumbnail((512, 512))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        data_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        result = call("PATCH", "/users/@me", {"avatar": data_uri})
    elif cmd == "send":
        try:
            content, dry_run, _mentions = prepare_content(args[1:])
        except ValueError as exc:
            print(json.dumps({"error": "mention_check", "detail": str(exc)},
                             ensure_ascii=False))
            return 2
        if dry_run:
            result = {"dry_run": True, "content": content}
        else:
            result = call("POST", f"/channels/{args[0]}/messages",
                          {"content": content})
    elif cmd == "react":
        import urllib.parse
        emoji = urllib.parse.quote(args[2])
        result = call("PUT", f"/channels/{args[0]}/messages/{args[1]}/reactions/{emoji}/@me") or {"ok": True}
    elif cmd == "send-embed":
        try:
            content, dry_run, mentions = prepare_content(args[2:])
        except ValueError as exc:
            print(json.dumps({"error": "mention_check", "detail": str(exc)},
                             ensure_ascii=False))
            return 2
        description = content
        if mentions and description.startswith(mentions):
            description = description[len(mentions):].strip()
        if dry_run:
            result = {"dry_run": True, "content": mentions,
                      "title": args[1], "description": description}
        else:
            result = call("POST", f"/channels/{args[0]}/messages",
                          {"content": mentions,
                           "embeds": [{"title": args[1],
                                       "description": description,
                                       "color": 0xF7A8B8}]})
    elif cmd == "create-thread":
        result = call("POST", f"/channels/{args[0]}/messages/{args[1]}/threads",
                      {"name": " ".join(args[2:]) or "討論串", "auto_archive_duration": 1440})
    elif cmd == "send-file":
        try:
            content, dry_run, _mentions = prepare_content(args[2:])
        except ValueError as exc:
            print(json.dumps({"error": "mention_check", "detail": str(exc)},
                             ensure_ascii=False))
            return 2
        if dry_run:
            result = {"dry_run": True, "file": args[1], "content": content}
        else:
            result = send_file(args[0], args[1], content)
    else:
        print(__doc__)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
