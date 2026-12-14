# Web Design Guidelines

介面完成後的事後審查：照固定清單逐項檢查 UI code，把問題以 `file:line`
格式回報，避免無障礙、focus、表單、效能這類細節靠記憶漏掉。

改編自 vercel-labs/agent-skills `skills/web-design-guidelines`，規則來源為
vercel-labs/web-interface-guidelines 的 `command.md`，釘住 upstream commit
`434b7f91364665f2f733b310ec54809bf8f37937`（2026-12-13 查核）。
授權註記：上游 README／SKILL.md 標示 MIT，但 repo 沒有 LICENSE 檔，
授權依據不如有 LICENSE 的專案清楚；本改編版僅供本機使用、不對外散布，
並保留來源與此註記。手動更新、永不自動更新；不跑 `npx`、不從網路抓
規則、不執行上游的更新範例指令。上游有新版時重跑 find_skills 評估再同步。

## 觸發

- 使用者說「檢查 UI／審查介面／看看有沒有無障礙問題」。
- 新建或改版網頁、Space、Dash、widget 後交付前，自己先審一遍。
- review 別人的前端 code 時，當作固定檢查清單。

純後端、資料處理、只改文案內容時不用這支。設計方向（配色、字體、版面
風格）是 frontend_design 的事，這支只管完成後的品質審查；兩支都適用時
先用 frontend_design 定方向、做完再用這支審查。

## 使用情境的優先序

1. **brief 說了算**：使用者明確指定的做法照做，清單與 brief 衝突時以
   brief 為準，回報時註明是刻意偏離。
2. **Dash／內部工具：資訊密度與可讀性優先**，但無障礙底線（focus 可見、
   對比、觸控目標）不因此放寬。
3. **繁中在地化**：英文排版規則（Title Case、全大寫標籤、curly quotes）
   不套用到中文文案；日期、數字、貨幣用 使用者的時區與語系 格式，
   時間要標明時區或用相對時間並附絕對時間。

## 審查流程

1. 確認要審的檔案或範圍；使用者沒指定就審這次改動的 UI 檔案。
2. 逐類對照下面清單檢查，React／Tailwind 專屬規則只在該技術棧出現時套用，
   純 HTML／CSS 就用等價寫法判斷，不要因為沒用 Tailwind 就報錯。
3. 回報格式：先一句結論（通過／有 N 個問題），再依嚴重度列
   `file:line — 問題 — 建議改法`。沒問題的類別不用逐類報平安。
4. 審自己剛做的介面：修掉問題再交付，只回報修了什麼。
   審既有或別人的 code：先回報，不擅自大改；使用者說修再修。

## 檢查清單

### 無障礙

- 圖示按鈕要有 `aria-label`；表單控制項要有 `<label>` 或 `aria-label`。
- 語意優先於 ARIA：能用原生 `button`／`a`／`label`／`table` 就不用
  `div`＋`role` 硬湊；裝飾元素 `aria-hidden`。
- 非同步更新（toast、載入完成）用 `aria-live` 通知輔助科技。
- 狀態不能只靠顏色區分，要有文字或圖示輔助；圖片要有有意義的 `alt`，
  純裝飾用空 `alt`。
- 文字與背景對比足夠（一般文字至少 4.5:1）；不要停用瀏覽器縮放。

### Focus 與鍵盤

- 所有互動元素鍵盤可達、可操作，順序符合視覺順序。
- focus 必須看得見：用 `:focus-visible` 顯示 focus ring，不要
  `outline: none` 又不給替代樣式；群組控制項用 `:focus-within`。
- sticky header／footer／overlay 不可遮住目前 focus 的元素。
- modal／drawer 要 trap focus、開啟時移入、關閉時還原到觸發元素，
  Esc 可關閉。

### 表單

- input 有有意義的 `name` 與正確的 `autocomplete`；type 用對
  （`email`、`tel`、`url`、`number`），手機才跳對鍵盤。
- 不要阻擋貼上；不要在輸入中途就跳錯誤，失焦或送出時再驗證，
  錯誤訊息靠近欄位並用 `aria-describedby` 關聯。
- 送出按鈕在處理中顯示 loading 且保留原標籤，防重複送出；
  Enter 能送出（用 `<form>` 包好）。
- 手機 input 字級至少 16px，避免 iOS Safari focus 時自動縮放。
- placeholder 不能取代 label；必填欄位標示清楚。

### 動畫

- 尊重 `prefers-reduced-motion`，提供減少動態版本或直接停用。
- 只動 `transform` 與 `opacity` 等 compositor-friendly 屬性；
  不要 `transition: all`，逐項列出要動的屬性。
- 動畫要有理由：說明因果或引導注意；可被使用者操作打斷；
  非使用者觸發的自動播放動畫要克制。
- loading spinner／skeleton 加顯示延遲與最短顯示時間，避免閃爍。

### 排版與內容處理

- 數字比較、表格、計時用 `font-variant-numeric: tabular-nums`。
- 長文字要有截斷或換行策略（`truncate`、`line-clamp`、`break-words`），
  空狀態、超長名稱、無資料時版面不崩。
- 標題層級依序使用，不跳級；`<title>` 與目前頁面內容相符。
- 省略號用 `…` 不用 `...`；中文文案不套英文 Title Case 規則。

### 圖片與媒體

- 圖片有明確寬高或 aspect-ratio，避免載入時版面跳動（CLS）。
- 非首屏圖片 `loading="lazy"`；重要圖片給 `fetchpriority` 提示。
- 依顯示尺寸提供合適解析度，不要用原圖縮小顯示浪費流量。

### 效能

- 避免不必要的 re-render 與主執行緒長任務；大列表考慮虛擬化或分頁。
- 事件監聽、計時器、訂閱在卸載時清掉，不留洩漏。
- 不要在 render 裡做昂貴計算或發請求；資料抓取有 loading／error 狀態。

### 導覽與狀態

- 導覽用 `<a>`／連結元件，讓 Cmd/Ctrl+點擊、右鍵開新分頁等
  瀏覽器行為正常；不要用 `div onClick` 假裝連結。
- 可分享的狀態（篩選、分頁、tab）反映在 URL，重新整理不遺失。
- 返回鍵行為合理；深連結能直達對應畫面。
- 破壞性操作（刪除、覆寫）要有確認或可復原（undo）。

### 觸控與互動

- 觸控目標手機至少 44px、桌面至少 24px；視覺較小就擴大 hit area。
- 控制項設 `touch-action: manipulation` 防雙擊縮放延遲；
  tap highlight 顏色與設計一致。
- hover 才出現的功能，觸控裝置也要有等價操作方式；
  不要只靠 hover 傳達重要資訊。
- modal／drawer 內 `overscroll-behavior: contain`，避免捲動穿透。

### 深色模式與主題

- 深色模式下對比、邊框、陰影、圖片都要重新檢查，不是只反轉背景。
- 主題切換不閃爍（避免先白後黑）；尊重系統偏好並可手動覆寫。
- 顏色用語意 token（surface／text／muted／border／accent），
  不要在元件裡散落寫死色碼。

### i18n 與在地化

- 日期、時間、數字、貨幣用 locale 格式化，不手刻字串拼接。
- 語言判斷看語言設定，不只看地理位置；`lang` 屬性正確。
- 版面預留文字變長的空間，不因翻譯或繁中長句破版。

### Hydration 與一致性（SSR 時）

- server 與 client 首次 render 結果一致，避免 hydration mismatch；
  時間、隨機數、瀏覽器專屬 API 不要直接進首次 render。
- 載入中、錯誤、空狀態三種狀態都有畫面，不留白屏。

### 文案

- 用使用者懂的詞，不用系統實作詞；CTA 寫明按下去會發生什麼，
  同一動作全流程同名。
- 錯誤訊息說清楚發生什麼、怎麼修；不用道歉式空話。
- 連結文字要有意義，不要「點這裡」；按鈕標籤是動詞開頭。

### 反模式（看到就標）

- `outline: none` 無替代 focus 樣式、停用貼上、停用縮放。
- `div`／`span` 加 onClick 當按鈕或連結，又沒鍵盤支援。
- `transition: all`、動畫 `width`／`height`／`top`／`left`。
- 只靠顏色傳達狀態、圖示按鈕沒名稱、placeholder 當 label。
- 寫死色碼散落各元件、深色模式只改背景。
- 從網路即時抓規則或樣式來決定審查標準（本 skill 明文禁止）。
