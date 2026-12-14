# Discord

- `custom.discord` connects Muse to Discord as your bot through the Discord REST API v10. It authenticates with the registered `api_key` credential and calls only `discord.com`.

- Replace `<bot_user_id>` with your bot application/user ID. Message Content Intent is enabled. The helper is `~/workspace/custom-connectors/custom.discord/bin/discord.py`.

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

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Read bot identity and servers

- `me` reads the bot user. `guilds` lists servers the bot has joined. Both are reads. Verified 2026-12-13, guilds was empty before the bot was invited anywhere.

```text
python3 ~/workspace/custom-connectors/custom.discord/bin/discord.py me
python3 ~/workspace/custom-connectors/custom.discord/bin/discord.py guilds
```

## List channels

- Lists channels in one server by guild ID. Untested until the bot joins a server.

```text
python3 ~/workspace/custom-connectors/custom.discord/bin/discord.py channels <guild_id>
```

## Read messages

- Reads recent messages in one channel, newest first. The optional third argument is a message ID to page after, for polling only new messages. Untested until the bot joins a server.

```text
python3 ~/workspace/custom-connectors/custom.discord/bin/discord.py messages <channel_id> [limit] [after_id]
```

## Send a message

- Posts one message to a channel. This changes data.
- `--to` is REQUIRED : `user`, `partner`, `partner2` (alias `夥伴二`), comma-separated, or `none` only when deliberately tagging nobody. The tool auto-prepends the recipients' `<@id>` mentions and refuses to send when the text names 收件人名字 without tagging them; add `--allow-untagged-name` only for a deliberate third-person reference. `--dry-run` previews the final content without sending. `send-file` and `send-embed` take the same flags.

```text
python3 ~/workspace/custom-connectors/custom.discord/bin/discord.py send <channel_id> --to user,partner <text...>
```

## Download attachments

- Downloads a message's attachments from the Discord CDN so images can be inspected locally . Defaults to `~/workspace/discord-attachments/`; prints local path, filename and size. Safety: filename sanitized against path traversal, 25MB cap, extension allowlist (executables/code such as `.py` refused), only `cdn.discordapp.com` / `media.discordcdn.net` over HTTPS, and no bot credential is sent to the CDN.

```text
python3 ~/workspace/custom-connectors/custom.discord/bin/discord.py download <channel_id> <message_id> [--out <dir>]
python3 ~/workspace/custom-connectors/custom.discord/bin/discord.py download --channel <id> --message <message_id> [--out <dir>]
```

## Recover from errors

- 401 means the token value or its `Bot ` prefix is wrong. Reconnect with the value entered as `Bot <token>` after the user resets the token in the Developer Portal.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- REST polling only. There is no gateway websocket connection, so new messages are found by polling, planned every 15 minutes.

- The bot can only see servers it has been invited to and channels its role can view.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
