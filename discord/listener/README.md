# Discord 雙監聽（Gateway 主監聽 + REST 補漏）

自己的 Discord 監聽，取代 email 叫醒信。兩個程序共用同一套觸發判定與 queue，任一條路徑看到 @ 訊息都寫入同一條 wake queue，message_id 去重保證不重複叫醒。

## 架構

- `gateway_listener.py`（主監聽）：監聽 Bot（Application ID `<listener_bot_id>`，安裝時填入 `discord_common.py`，權限 66560：View Channels + Read Message History，無發言權限）以 Gateway WebSocket 長連線監聽。Intents 只開 GUILD_MESSAGES|MESSAGE_CONTENT = `33280`；處理 HELLO/IDENTIFY、heartbeat（ACK 未回的 zombie 連線主動斷開重連）、RESUME、重連退避（1→60 秒，連線存活 ≥60 秒才重置退避）。
- `rest_poller.py`（補漏）：每 20 秒經 helper `discord.py messages --channel <id> --after <poll_watermark> --limit 50` 撈漏。首次運行只種 watermark 不重播歷史；queue 寫入成功才推進 watermark；失敗 backoff 倍增、上限 300 秒。監聽頻道在檔案開頭 `CHANNEL_IDS` 設定（或 `DISCORD_CHANNEL_IDS` 環境變數）；helper 路徑可用 `DISCORD_HELPER` 指定。它不碰 token。
- `discord_common.py`（共用）：觸發判定 `trigger_for`、queue 寫入 `enqueue`、狀態 `load_state`/`update_state`。觸發規則（無作者白名單）：內文明確 `<@<bot_user_id>>` 就叫醒，不限作者（夥伴 Bot 的 explicit mention 照樣觸發），唯自己的 Bot 與監聽 Bot 發的不觸發；reply 自動帶的 mention（只在 mentions 清單、內文沒有）不算數；`@everyone` 只認人類發的（`mention_everyone=true` 且作者非 Bot），Bot 在說明文字寫到 @everyone 字樣也會帶 `mention_everyone`，不能因此互相叫醒。底線：Public Bot 關閉、不隨便加不認識的 Bot。
- Queue `wake-queue.jsonl`：每行一事件，欄位 `message_id/channel_id/guild_id/author_id/author_is_bot/content/trigger/received_at/source/targets`（`source` = `gateway` 或 `rest`）。寫入走 flock read-check-append + message_id 去重 + flush/fsync；queue 裡既有壞行容忍跳過（留給 watchdog 以 parse_error 交付）。
- 狀態 `state.json`（單一檔案，key 分工）：`poll_watermark` 由 poller 寫、`woken_watermark` 由 agent 處理完寫、`inflight {key, ts}` 由 watchdog hook 寫/agent 清。更新走 flock merge，不互相覆蓋。Watermark 是 snowflake 字串，比較一律字串比（先長度後字典序），**不可與 queue 行數混用**。
- 叫醒層：hook `discord-watchdog`（`../hook/discord-watchdog.json` + `.sh`）每 15 秒檢查雙 pid 存活（pid + cmdline 邊界比對，rest_poller 檢查排除 gateway 字串誤判）並掃 queue 中 id > `woken_watermark` 的事件；健康且無事件 silent（零 token），有事件/壞行（parse_error 同批）/任一監聽死亡才 wake agent，inflight TTL 600 秒防重複叫醒。被叫醒的 agent 用 helper 讀原訊息並在 Discord 回覆（決策管道 Discord-first：需要使用者拍板就在 Discord 標記使用者，正式成果回報組長/使用者），監聽掛了用 `./run.sh ensure` 重啟。預期延遲約 15 秒檢查加 agent 處理時間。

## 啟停

```sh
./run.sh start    # 雙程序都啟動（setsid 分離，各自 pidfile）
./run.sh stop     # 雙程序都停止
./run.sh status   # 雙程序狀態（任一沒跑 exit 非 0）
./run.sh ensure   # 只拉起沒在跑的（watchdog 用）
tail -f gateway_listener.log rest_poller.log
```

systemd user service 在這類 VM 上通常不可用（無 user bus），所以用背景程序 + hook 常駐檢查。VM 重啟後 hook 每 15 秒檢查會發現監聽掛了並 wake agent 重啟；停機期間的 @ 訊息 Gateway 不補送，但 REST poller 會依 `poll_watermark` 補撈，所以不會漏（前提是 `state.json` 還在）。

## Token

- 位置：本目錄 `listener/token.txt`（與 `gateway_listener.py` 同目錄），權限 600。Gateway 程式啟動時讀取（權限太寬會自動收緊到 600），絕不印出、寫 log、寄 email 或貼聊天。
- 換 token：覆寫該檔案後 `./run.sh stop && ./run.sh start`。

## 測試

```sh
python3 -m unittest test_listener -v        # 本目錄，stdlib only
python3 -m unittest test_discord -v         # ../bin，helper 測試
```

測試涵蓋觸發規則、queue 去重/壞行、state.json key 合併、snowflake 字串比較、gateway 退避/session、poller 種子與 watermark 紀律，以及用暫存目錄實跑 watchdog hook（雙 pid、parse_error、inflight TTL）。

## 依賴

- Python 3.12；gateway 需要 `websockets` 套件（`pip install websockets` 或 vendored 在 `vendor/`，pip --target 安裝）。poller 與共用模組只用 stdlib。
