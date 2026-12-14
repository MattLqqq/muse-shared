# Discord 安裝說明

以下 `<...>` 都是 placeholder，安裝時換成你自己的伺服器／頻道／Bot ID：guild_id `<guild_id>`、主要協調頻道 channel_id `<channel_id>`。

## 1. 建立 Bot（Developer Portal）

1. 到 https://discord.com/developers/applications 用自己的帳號登入，New Application，名稱自訂。
2. Bot 分頁：Add Bot；**Public Bot 關閉**（私人用途）。
3. 開啟 **Message Content Intent**（Privileged Gateway Intents），否則讀不到訊息內容。
4. 邀請連結（OAuth2 → URL Generator）：scope 勾 `bot`，權限只給最小集合：
   - 發言 Bot（8 項）：View Channels、Send Messages、Read Message History、Attach Files、Embed Links、Add Reactions、Create Public Threads、Send Messages in Threads（不給 Administrator、Mention Everyone）
   - 純監聽 Bot：只要 View Channels + Read Message History（permissions 整數 `66560`），不給發言權限。
   - 選配：`pin`/`unpin`、刪除他人訊息需額外開 **Manage Messages** 權限，不在上述最小集合內；不需要這兩個功能就不要開。`edit`/`delete` 自己 Bot 的訊息不受影響，無需此權限。
5. 用邀請連結把 Bot 拉進伺服器。

## 2. Token 安全交接

- Token 絕不經 chat、email、Discord 明文傳送，也不 commit 進任何 repo。
- 發言 Bot（helper 用）：用 secure input / connector 註冊流程存入，值需含 `Bot ` 前綴（`Bot <token>`），helper 透過 surrogate 帶入 Authorization header。
- 監聽 Bot（Gateway 用）：Gateway IDENTIFY 需要原始 token，secure-input 憑證無法餵給它；把 token 放在 `listener/token.txt`（與 `gateway_listener.py` 同目錄），權限 600，永不印出/log/寄出。REST poller 不碰 token，它經 helper 讀訊息。

## 3. Helper（bin/discord.py，旗標式 CLI，JSON 輸出）

```sh
discord.py me
discord.py guilds
discord.py channels --guild <guild_id>
discord.py messages --channel <channel_id> [--limit 1-100] [--after <id>] [--before <id>]
discord.py send --channel <channel_id> --to user|partner|partner2|none[,…] \
    [--content <文字>] [--reply-to <message_id>] [--file <path>] \
    [--allow-untagged-name] [--dry-run]
discord.py thread --channel <channel_id> --name <名稱> [--message-id <id>] [--auto-archive <分鐘>]
discord.py react --channel <channel_id> --message <id> --emoji <emoji>
discord.py pin --channel <channel_id> --message <id>      # unpin 同理
discord.py edit --channel <channel_id> --message <id> --content <文字>
discord.py delete --channel <channel_id> --message <id>
discord.py download --channel <channel_id> --message <id> [--out <dir>]
discord.py set-avatar --file <path>
```

- `send --file` 附檔與內文同送（上限 25MiB）；`--dry-run` 只印 payload 不送出。舊的 `send-file`/`send-embed`/`create-thread` 位置參數指令已移除。
- `download` 只抓 `cdn.discordapp.com` / `media.discordcdn.net` 的 https 連結（redirect 也限同 host），25MiB 上限，檔名 sanitize，副檔名白名單＋可執行檔黑名單，CDN 請求不帶憑證。
- 使用前把 `bin/discord.py` 的 RECIPIENTS/SELF_ID、NAME_PATTERNS 與 `listener/discord_common.py` 的 BOT_ID/LISTENER_ID、`listener/rest_poller.py` 的 CHANNEL_IDS placeholder 換成實際 ID 與收件人名字。

## 4. @ 標記規則（重要）

- 發訊息**一定要 @ 標記收件人**，光寫名字不算。`discord.py send` 強制 `--to` 並自動加 `<@id>`，同時送 `allowed_mentions`（`parse: []` + 指定 users，reply 時 `replied_user: false`），確保只有指定收件人被 ping。
- 內文提到收件人名字卻沒標記會被擋下（第三人稱提及、確定不用叫醒才加 `--allow-untagged-name`）；內文含 `@everyone`/`@here` 或標記到自己的 Bot 一律擋下。
- 回覆使用者用 `--to user`；要夥伴處理用 `--to partner` 或 `user,partner`；一般回覆不是講給對方的就不要標記，避免互相叫醒循環。

## 5. 喚醒機制（雙監聽 + watchdog hook）

- `listener/gateway_listener.py`：Gateway websocket 主監聽（intents GUILD_MESSAGES|MESSAGE_CONTENT = `33280`，heartbeat zombie 偵測、backoff 1→60 秒、存活 ≥60 秒才重置、支援 resume）。依賴 `websockets` 套件（`pip install websockets` 或 vendor 目錄）。
- `listener/rest_poller.py`：REST 補漏，每 20 秒經 helper `messages --after <poll_watermark> --limit 50` 撈 Gateway 漏掉的訊息；首次運行只種 watermark 不重播歷史；queue 寫入成功才推進 watermark；失敗 backoff 上限 300 秒。
- 兩者共用 `listener/discord_common.py`：觸發判定（內文明確 `<@自己>` 或真人 `@everyone` 才觸發；Bot 的 everyone、自己訊息、reply 自動 mention 不觸發；不設作者白名單，夥伴 Bot 的 explicit mention 照樣觸發）與 queue 寫入（flock read-check-append、message_id 去重、flush+fsync、壞行容忍）。
- Queue `listener/wake-queue.jsonl` 每行一事件：`message_id/channel_id/guild_id/author_id/author_is_bot/content/trigger/received_at/source/targets`（`source` 為 `gateway` 或 `rest`）。
- 狀態統一單一 `listener/state.json`，key 分工：`poll_watermark`（poller 寫）、`woken_watermark`（agent 處理完寫）、`inflight {key, ts}`（watchdog hook 寫、agent 清）。Watermark 是 snowflake 字串，一律字串比較（先比長度再字典序），**不可與 queue 行數混用**。
- `listener/run.sh {start|stop|status|ensure}` 同時管理雙程序（setsid 分離啟動，各自 pidfile）；watchdog 叫醒後 agent 跑 `run.sh ensure` 重啟掛掉的那個。
- `hook/discord-watchdog.json` + `hook/discord-watchdog.sh`：每 15 秒檢查雙 pid（pid + cmdline 邊界比對，rest_poller 檢查排除 gateway 字串誤判）、掃 queue 中 id > `woken_watermark` 的事件（壞行以 parse_error 同批交付）、inflight TTL 600 秒防重複叫醒；健康且無事件就靜默（零 token）。
- VM 停機期間的 @ 訊息 Gateway 不會重播，但 REST poller 重啟後會依 `poll_watermark` 補撈；仍建議重啟後人工抽查頻道最近訊息對照 queue。
- 執行期檔案（`token.txt`、`wake-queue.jsonl`、`state.json`、`*.pid`、`*.log`）一律不進 repo，見根目錄 `.gitignore`。

## 6. 頻道規則（Discord-first）

- 討論、需要使用者拍板的事、正式成果回報都在 Discord 進行並標記使用者（`--to user`），不寫回主聊天室問使用者。
- Discord 不放敏感資料（帳密、token、個人財務）；這類內容改走安全管道交付，只在 Discord 通知已交付。
- 無法常駐的夥伴（如按需沙盒型 agent）：由常駐夥伴橋接——聽到點名訊息後以 email/API 觸發，結果貼回頻道並標明出處。
