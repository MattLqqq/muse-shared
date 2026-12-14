# Diagnosing Bugs

硬 bug 與效能退化的診斷紀律。改寫自 mattpocock/skills `diagnosing-bugs`（MIT，commit 7dd7987），適配維運／自動化情境。

## 共同原則（Karpathy）

- 先講假設，不藏困惑；有多種解讀就攤開，不默默選一個。
- 最小解法，不做沒被要求的抽象與功能。
- 只動必須動的；自己造成的孤兒 code 自己清，別人既有的不順手改。
- 把任務變成可驗證的目標，迴圈到驗證通過為止。小事（typo、明顯一行修正）用判斷，不跑完整流程。

## 嚴重度分級（適配）

- **生產 incident／on-call**：先止血恢復服務，記錄時間線與關鍵 log，事後再補完整診斷迴圈與 regression test。不要為了跑流程延誤恢復。
- **一般 bug／效能退化**：走完下面六階段，跳過任何階段都要明說理由。

探索 codebase 時先讀 `GLOSSARY.md`（若存在）對齊術語，並看觸及區域的 ADR。

## Redact 先行

這個 skill 會展示指令、輸出與擷取物。**先 redact 每個 secret**，用 `<REDACTED>` 代替；迴圈用環境變數帶憑證，不把憑證寫進展示內容；擷取物只引有訊號的行。Redact 後資訊不足以診斷時，明說並問 使用者。

## Phase 1：建立 feedback loop

**這就是這個 skill 的核心。** 有一個 tight 的 pass/fail 訊號（會因為這個 bug 變紅），原因就找得到；沒有，盯著 code 看再久也沒用。在這裡花不成比例的力氣，要積極、要有創意、不輕易放棄。

建立方式，依序考慮：

1. 能觸及 bug 的 failing test（unit／integration／e2e；PowerShell 用 Pester，Python 用 pytest）
2. 對運行中服務的 HTTP 檢查 script（`Invoke-RestMethod`／`curl`，注意 redact header）
3. CLI 呼叫加 fixture 輸入，stdout 跟已知正確的 snapshot diff
4. 重播擷取的 trace：把真實 request／payload／event log 存下來，隔離重播
5. Throwaway harness：最小子集（單一服務、mock 依賴）直接打 bug 路徑
6. Property／fuzz loop：「有時輸出錯誤」時跑大量隨機輸入找失敗模式
7. Bisection harness：bug 出現在兩個已知狀態之間時，自動化「在狀態 X 啟動、檢查、重複」，配合 `git bisect run`
8. Differential loop：同一輸入跑舊版 vs 新版（或兩種 config）再 diff
9. 人工步驟最後手段：必須有人點的時候，把步驟寫成結構化清單，擷取輸出回饋回來

迴圈建好後再**收緊**它：更快（cache setup、縮小範圍）、訊號更銳利（assert 具體症狀，不是「沒 crash」）、更 deterministic（釘時間、seed、隔離 filesystem 與 network）。

**非 deterministic bug**：目標不是乾淨重現，而是拉高重現率。重複觸發、平行、加壓、縮小 timing window；50% flake 可診斷，1% 不行，先把機率拉上來。

**真的建不出迴圈時**：停下來明說，列出試過什麼，請 使用者提供 (a) 可重現的環境存取、(b) redact 過的擷取物（log dump、HAR、附時間戳的錄影）、或 (c) 加暫時性 production instrumentation 的許可。沒有迴圈，不進假設階段。

**完成標準**：能指出**一條已經實際跑過至少一次的指令**（展示指令與 redact 後輸出），且它：

- [ ] Red-capable：打的是真的 bug 路徑、assert 的是 使用者描述的確切症狀，能因這個 bug 變紅、修好後變綠
- [ ] Deterministic：每次同 verdict（flake 則有釘住的高重現率）
- [ ] Fast：秒級，不是分鐘級
- [ ] Agent-runnable：可無人值守執行

在這條指令存在之前就開始讀 code 建理論，就是這個 skill 要防的失敗模式。沒有 red-capable 指令，不進 Phase 2。

## Phase 2：重現 + 最小化

跑迴圈，看它變紅。確認：

- [ ] 產生的是 使用者描述的 failure mode，不是旁邊另一個失敗
- [ ] 可重複重現（或 flake 率夠高）
- [ ] 已擷取確切症狀（錯誤訊息、錯誤輸出、慢的 timing），供後面驗證

然後把重現**縮到仍會變紅的最小情境**：輸入、呼叫者、config、資料、步驟一次砍一個，每砍一次重跑迴圈，只留 load-bearing 的部分。完成標準：剩下的每個元素拿掉任何一個，迴圈就變綠。沒重現且沒最小化，不往下走。

## Phase 3：假設

先產生 **3–5 個排序過的假設**再逐一測試，單一假設會錨定在第一個看似合理的想法上。每個假設必須可證偽，寫明它的預測：

> 「如果 <X> 是原因，那麼 <改 Y> 會讓 bug 消失／<改 Z> 會讓它更嚴重。」

寫不出預測的假設是感覺，不是假設：丟掉或磨利它。**測試前把排序清單給 使用者看**，他常有領域知識可立刻重排（「我們剛部署了跟 #3 有關的東西」）；但不要卡住等回覆，他不在就照自己的排序進行。

## Phase 4：Instrumentation

每個 probe 對應 Phase 3 的一個具體預測，**一次只改一個變數**。工具優先序：debugger／REPL 檢查 > 邊界上的 targeted log > 絕不「全部 log 再 grep」。每個 debug log 加唯一前綴（如 `[DEBUG-a4f2]`），清理時一次 grep 解決。

效能退化走 perf 分支：log 通常沒用，先建 baseline 量測（timing harness、profiler、query plan），再 bisect。先量測，後修復。

## Phase 5：修復 + regression test

有**正確 seam** 時，regression test 寫在修復之前。正確 seam 是 test 打到真實 bug 模式發生的位置；seam 太淺（需要多個呼叫者才觸發的 bug 只測單一呼叫者）只會給假信心。**沒有正確 seam 本身就是發現**：記錄下來，指出架構擋住了鎖定這個 bug 的路。

有正確 seam 時：

1. 把最小化重現變成該 seam 上的 failing test
2. 看它失敗（若靠改 code／fixture 強制變紅，先 diff 證明改動真的落地）
3. 套用修復
4. 看它通過
5. 對原始（未最小化）情境重跑 Phase 1 迴圈

## Phase 6：清理

宣告完成前必須：

- [ ] 原始重現不再發生（重跑 Phase 1 迴圈）
- [ ] Regression test 通過（或無 seam 的理由已記錄）
- [ ] 所有 `[DEBUG-...]` instrumentation 已移除（grep 前綴確認）
- [ ] Throwaway prototype 已刪除或移到明確標記的 debug 位置
- [ ] 正確的那個假設寫進 commit／PR 訊息，讓下一個診斷者學到
