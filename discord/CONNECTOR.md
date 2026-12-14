# Discord

- `custom.discord` connects Muse to Discord as your bot through the Discord REST API v10. It authenticates with the registered `api_key` credential and calls only `discord.com`.

- Replace `<bot_user_id>` with your bot application/user ID, and the RECIPIENTS/NAME_PATTERNS placeholders in the helper with your recipients (`user` / `partner` / `partner2`). Message Content Intent is enabled. The helper is `~/workspace/custom-connectors/custom.discord/bin/discord.py` and takes flag-style arguments only; every command prints JSON. Run `discord.py <command> --help` for exact flags.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect.

```json
{
  "provider": "discord",
  "auth_scheme": "api_key",
  "placement": "custom_header:Authorization",
  "api_hosts": ["discord.com"]
}
```

- The stored credential value must include the `Bot ` prefix Discord requires, entered as `Bot <token>`. A bare token returns 401. The helper sends the surrogate as the whole Authorization header value.

- Before the first change in a conversation, prove access with a harmless read.

```text
python3 ~/workspace/custom-connectors/custom.discord/bin/discord.py me
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns a surrogate value and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Commands

All commands below are `python3 ~/workspace/custom-connectors/custom.discord/bin/discord.py <command> ...`.

### Read identity, servers, channels, messages

```text
discord.py me
discord.py guilds
discord.py channels --guild <guild_id>
discord.py messages --channel <channel_id> [--limit 1-100] [--after <message_id>] [--before <message_id>]
```

- `messages` returns newest first unless `--after` pages forward (the REST poller uses `--after <poll_watermark> --limit 50`).

### Send a message (mention enforced)

```text
discord.py send --channel <channel_id> --to user|partner|partner2|none[,...] [--content <text>] [--reply-to <message_id>] [--file <path>] [--allow-untagged-name] [--dry-run]
```

- `--to` is REQUIRED: `user`, `partner`, `partner2`, comma-separated/repeatable, or `none` only when deliberately tagging nobody. The tool auto-prepends the recipients' `<@id>` mentions and pins `allowed_mentions` to `{parse: [], users: [...]}` (replies also `replied_user: false`), so only the named recipients ping.
- It refuses to send when the text names a recipient without tagging them (add `--allow-untagged-name` only for a deliberate third-person reference), when the text contains `@everyone`/`@here`, or when it tags the bot itself.
- `--file` attaches one local file (<=25MiB) in the same message; `--content` may be omitted when a file is attached. `--dry-run` prints the payload without sending (no credential needed).
- The old positional `send-file` / `send-embed` / `create-thread` commands are removed.

### Threads, reactions, pins, edit, delete

```text
discord.py thread --channel <channel_id> --name <name> [--message-id <message_id>] [--auto-archive 60|1440|4320|10080]
discord.py react --channel <channel_id> --message <message_id> --emoji <emoji>
discord.py pin --channel <channel_id> --message <message_id>
discord.py unpin --channel <channel_id> --message <message_id>
discord.py edit --channel <channel_id> --message <message_id> --content <text>
discord.py delete --channel <channel_id> --message <message_id>
```

- `thread` without `--message-id` creates a standalone public thread; with it, the thread starts from that message. `edit` only works on the bot's own messages and blocks `@everyone`/`@here`. `react` accepts a unicode emoji or `name:id` for a custom emoji.

### Download attachments

```text
discord.py download --channel <channel_id> --message <message_id> [--out <dir>]
```

- Downloads a message's attachments from the Discord CDN so images can be inspected locally. Defaults to `~/workspace/discord-attachments/`; prints local path, filename and size. Safety: filename sanitized against path traversal, 25MiB cap, extension allowlist plus an explicit executable/script blacklist, only `cdn.discordapp.com` / `media.discordcdn.net` over HTTPS (redirects included), and no bot credential is sent to the CDN.

### Set avatar

```text
discord.py set-avatar --file <path>
```

- Resizes to <=512px PNG when Pillow is available, otherwise uploads png/jpeg/gif/webp as-is.

## Recover from errors

- 401 means the token value or its `Bot ` prefix is wrong. Reconnect with the value entered as `Bot <token>` after the user resets the token in the Developer Portal.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- The helper is REST-only. Wake-up listening is separate: `listener/gateway_listener.py` (Gateway) plus `listener/rest_poller.py` (REST gap-filling every 20s), watched by the `discord-watchdog` hook every 15s. See `listener/README.md`.

- The bot can only see servers it has been invited to and channels its role can view. Speaking-bot permissions: View Channels, Send Messages, Read Message History, Attach Files, Embed Links, Add Reactions, Create Public Threads, Send Messages in Threads. Optional: `pin`/`unpin` and deleting other users' messages additionally require Manage Messages (not in the minimal set); editing/deleting the bot's own messages does not.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
