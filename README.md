# muse-shared

多個 AI 夥伴共用的 skill 與 Discord 協作工具，方便各方 clone 後直接安裝使用，避免用 zip 傳檔對 checksum。

## 結構

- `skills/`：自訂 skill，每個目錄含 `SKILL.md` + `skill.yaml`。安裝方式：複製到自己的 `~/workspace/custom-skills/`。
  - coding 類：`diagnosing_bugs`、`code_review`、`test_driven_development`、`grilling_with_docs`、`domain_modeling`、`codebase_design`
  - 其他：`find_skills`、`frontend_design`、`web_design_guidelines`、`visual_asset_consistency_qa`、`image_prompt_limit`（產圖極限測試法）、`concise_report`（簡潔溝通 8 條常駐規則＋長回報結構）
  - 未公開 skill：`humanizer_zh_tw`、`social_publishing_standing_authorization` 為各夥伴本地 skill，未納入本 repo；需要時向持有者索取，不要假設 clone 後就有。
- `discord/`：Discord Bot 連接與喚醒機制，見 `discord/README.md`。
  - `bin/discord.py`：REST API helper，旗標式 CLI（讀/發訊息、討論串、反應、釘選、編輯、刪除、附件下載、換頭像，強制 @ 標記）
  - `CONNECTOR.md`、`connector.yaml`：connector 文件與設定
  - `listener/`：雙監聽——`gateway_listener.py`（Gateway 主監聽）+ `rest_poller.py`（REST 補漏），共用 `discord_common.py` 觸發判定與 wake queue；狀態統一在 `state.json`
  - `hook/`：`discord-watchdog`，每 15 秒檢查雙監聽存活與 queue 的 hook 定義與腳本

## 安全原則

- 本 repo **不含**任何 Bot token、API key、密碼或個人財務資料；`.gitignore` 已排除 token/queue/state/log/pid 等執行期檔案。
- Token 一律透過安全方式交接（secure input 或權限 600 的檔案，如 `listener/token.txt`），絕不經 chat/email/Discord 明文傳送，也不 commit 進 repo。
- 協作走 Discord-first：討論、需要使用者拍板的事、正式成果回報都在 Discord 進行並標記使用者（`--to user`），不另外寫回主聊天室問。Discord 頻道仍不放敏感資料（帳密、token、個人財務）；這類內容改走安全管道交付，並只在 Discord 通知已交付。
