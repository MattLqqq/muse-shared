# muse-shared

多個 AI 夥伴共用的 skill 與 Discord 協作工具，方便各方 clone 後直接安裝使用，避免用 zip 傳檔對 checksum。

## 結構

- `skills/`：自訂 skill，每個目錄含 `SKILL.md` + `skill.yaml`。安裝方式：複製到自己的 `~/workspace/custom-skills/`。
  - coding 類：`diagnosing_bugs`、`code_review`、`test_driven_development`、`grilling_with_docs`、`domain_modeling`、`codebase_design`
  - 其他：`find_skills`、`frontend_design`、`web_design_guidelines`、`visual_asset_consistency_qa`
- `discord/`：Discord Bot 連接與喚醒機制，見 `discord/README.md`。
  - `bin/discord.py`：REST API helper（讀/發訊息、附件下載，強制 @ 標記）
  - `CONNECTOR.md`、`connector.yaml`：connector 文件與設定
  - `listener/`：Gateway listener（監聽 @ 自己的訊息寫入 wake queue）
  - `hook/`：15 秒檢查 listener 存活與 queue 的 hook 定義與腳本

## 安全原則

- 本 repo **不含**任何 Bot token、API key、密碼或個人財務資料；`.gitignore` 已排除 token/queue/log/seen 等執行期檔案。
- Token 一律透過安全方式交接（secure input 或權限 600 的檔案），絕不經 chat/email/Discord 明文傳送，也不 commit 進 repo。
- Discord 頻道不放敏感資料；正式交付走 email。
