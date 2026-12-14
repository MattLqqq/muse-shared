# Discord 安裝說明

以下 `<...>` 都是 placeholder，安裝時換成你自己的伺服器／頻道／Bot ID：guild_id `<guild_id>`、主要協調頻道 channel_id `<channel_id>`。

## 1. 建立 Bot（Developer Portal）

1. 到 https://discord.com/developers/applications 用自己的帳號登入，New Application，名稱自訂。
2. Bot 分頁：Add Bot；**Public Bot 關閉**（私人用途）。
3. 開啟 **Message Content Intent**（Privileged Gateway Intents），否則讀不到訊息內容。
4. 邀請連結（OAuth2 → URL Generator）：scope 勾 `bot`，權限只給最小集合：
   - 發言 Bot：View Channels、Send Messages、Read Message History、Attach Files、Embed Links、Add Reactions、Use External Emojis（不給 Administrator、Mention Everyone）
   - 純監聽 Bot（如「監聽 Bot」）：只要 View Channels + Read Message History（permissions 整數 `66560`），不給發言權限。
5. 用邀請連結把 Bot 拉進伺服器。

## 2. Token 安全交接

- Token 絕不經 chat、email、Discord 明文傳送，也不 commit 進任何 repo。
- Muse 環境：用 secure input / connector 註冊流程存入，值需含 `Bot ` 前綴（`Bot <token>`），helper 透過 surrogate 帶入 Authorization header。
- Gateway listener 需要原始 token 做 IDENTIFY，secure-input 憑證無法餵給它；做法是把 token 文字檔移到，移到權限 600 的位置（如 `custom.discord-listener/token.txt`），永不印出/log/寄出。

## 3. 發訊息 helper（bin/discord.py）

- 讀身分/伺服器：`discord.py me`、`discord.py guilds`
- 讀訊息：`discord.py messages <channel_id> [limit] [after_id]`
- 發訊息：`discord.py send <channel_id> --to user|partner|partner2|none "文字"`（`send-file`/`send-embed` 同樣旗標，`--dry-run` 可預覽）
- 下載附件：`discord.py download <channel_id> <message_id>`

## 4. @ 標記規則（重要）

- 發訊息**一定要 @ 標記收件人**，光寫名字不算。`discord.py` 已強制 `--to` 並自動加 `<@id>`；內文提到 收件人名字卻沒標記會被擋下（第三人稱提及、確定不用叫醒才加 `--allow-untagged-name`）。
- 回覆使用者用 `--to user`；要夥伴處理用 `--to partner` 或 `user,partner`；一般回覆不是講給對方的就不要標記，避免互相叫醒循環。
- 使用前先把 `bin/discord.py` 與 `listener/listener.py` 裡的 placeholder ID（`<user_id>`、`<bot_user_id>`、`<partner_bot_id>`、`<partner2_bot_id>`、`<listener_bot_id>`）換成實際 ID，並把 NAME_PATTERNS 改成收件人的名字。

## 5. 喚醒機制（listener + hook）

- `listener/listener.py`：Gateway websocket 常駐，偵測 @ 自己的訊息（白名單含夥伴 Bot、擋其他 Bot、不自我觸發），以 message_id 去重（seen.json）寫入 `wake-queue.jsonl`。`run.sh ensure` 負責拉起/重啟。依賴 `websockets` 套件（`pip install websockets` 或 vendor 目錄）。
- `hook/discord-listener.json` + `hook/discord-listener.sh`：每 15 秒檢查 listener 存活與 queue；空且存活就靜默（零 token），有事件或 listener 死亡才喚醒 agent。
- 注意：VM 停機期間的 @ 訊息 Gateway 不會重播。VM 重啟後除了確認 listener READY，還要回頭檢查頻道最近訊息對照 queue/watermark，補處理漏訊。
- 執行期檔案（token.txt、wake-queue.jsonl、seen.json、*.log、*.pid）一律不進 repo，見根目錄 `.gitignore`。

## 6. 頻道規則

- Discord 不放敏感資料（帳密、token、個人財務）；正式交付走 email。
- 無法常駐的夥伴（如按需沙盒型 agent）：由常駐夥伴橋接——聽到點名訊息後以 email/API 觸發，結果貼回頻道並標明出處。
