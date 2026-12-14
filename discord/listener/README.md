# Discord Gateway 監聽（監聽 Bot）

自己的 Discord 監聽，取代 email 叫醒信。

## 架構

- 監聽 Bot（Application ID `<listener_bot_id>`，安裝時填入，權限 66560：View Channels + Read Message History，無發言權限）以 Gateway WebSocket 長連線監聽伺服器訊息。
- 偵測到 @bot（ID <bot_user_id>）的訊息時，把指標事件（channel_id、message_id、author、timestamp，不含指令）寫入 `wake-queue.jsonl`，message ID 去重（`seen.json`）。叫醒規則（無作者白名單）：內文明確 @bot（`<@<bot_user_id>>`）就叫醒，不限作者，唯自己的 Bot 與監聽 Bot 發的不觸發；回覆自動帶的 mention（只在 mentions 清單、內文沒有）不算數，避免回覆鏈誤醒。@everyone 只認人類發的（`mention_everyone=true` 且作者非 Bot）；Bot 訊息不算（Bot 在說明文字裡寫到 @everyone 字樣也會帶 `mention_everyone`，不能因此互相叫醒）。底線：Public Bot 關閉、不隨便加不認識的 Bot。
- 叫醒層：hook `discord-listener`（`~/hooks/definitions/discord-listener.json`）每 15 秒跑 `~/hooks/scripts/discord-listener.sh`，先看監聽 pid 是否活著，再看 `wake-queue.jsonl` 有沒有新事件（watermark 在 `~/hooks/state/discord-listener.count`）；空佇列且監聽活著就 silent 結束，零 token；有事件或監聽掛了才 wake agent。被叫醒的 agent 讀 Discord 原訊息、用自己 Bot 的 REST helper（`../custom.discord/bin/discord.py`）回覆（不 @ 夥伴 Bot，避免叫醒循環）、監聽掛了用 `./run.sh ensure` 重啟。預期延遲約 15 秒檢查加 agent 處理時間。
- - 程式處理 HELLO/IDENTIFY（intents：GUILDS、GUILD_MESSAGES、MESSAGE_CONTENT）、heartbeat、RESUME、重連退避（1→60 秒）。

## 啟停

```sh
./run.sh start    # 啟動（setsid nohup，PID 寫入 listener.pid）
./run.sh stop     # 停止
./run.sh status   # 查狀態
./run.sh ensure   # 沒在跑才啟動（watchdog 用）
tail -f listener.log
```

systemd user service 在這台 VM 上不可用（無 user bus），所以用背景程序 + hook 常駐檢查。VM 重啟/更換後，workspace 檔案與 hook 會保留，hook 每 15 秒檢查會發現監聽掛了並 wake agent 重啟；但 VM 停機期間的 @ 訊息不會被監聽到（Gateway 不補送離線期間訊息，RESUME 只涵蓋短暫斷線）。

## Token

- 位置：同目錄 `token.txt`，權限 600。程式啟動時讀取，絕不印出、寫 log、寄 email 或貼聊天。
- 換 token：覆寫該檔案後 `./run.sh stop && ./run.sh start`。

## 測試

```sh
python3 -m unittest test_listener -v   # stdlib only，無新依賴
```

Code review 修復批次（Spec 1–5）（dead 分支寫 inflight＋fall through 交付 pending 事件、壞行非物件／id 非字串歸 parse_error 且正常事件照常交付、alive 邊界比對＋pid 數字＋本人 uid、backoff 穩定滿 60 秒才重置、INVALID SESSION 連 resume_url 一起清且無 session 不用 resume URL）＋ dead code／過期 docstring 清理＋過濾邏輯抽純函數 `trigger_for`，characterization tests 鎖行為，不做大重構。inflight 檔格式為 `<total> <epoch> <reason>`（reason 如 `dead`／`events`／`dead+events+parse_error`），舊格式（無 reason）仍可讀。

## 依賴

- Python 3.12，`websockets` 套件 vendored 在 `vendor/`（pip --target 安裝），不需系統套件。
