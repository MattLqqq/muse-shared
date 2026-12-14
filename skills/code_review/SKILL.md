# Code Review

對固定點以來的變更做雙軸審查。改寫自 mattpocock/skills `code-review`（MIT，commit 7dd7987），適配 使用者的情境：預設單次審查控制 token 成本，spec 來源以 issue tracker／使用者提供的文件為主。

## 共同原則（Karpathy）

- 先講假設，不藏困惑；有多種解讀就攤開，不默默選一個。
- 最小解法，不做沒被要求的抽象與功能。
- 只動必須動的；審查時也一樣，不順手要求無關重構。
- 把任務變成可驗證的目標。小 diff 用判斷，不跑完整流程。

## 兩條軸

- **Standards**：code 是否符合這個 repo 明文的 coding standards？
- **Spec**：code 是否忠實實作了原始需求／spec？

一條軸過、另一條軸不過是常態：符合所有規範但做錯東西，或做對東西但違反專案慣例。兩軸分開報告，避免一軸掩蓋另一軸，**不合併、不重排**兩軸的 findings。

## 流程

### 1. 釘住固定點

使用者說的固定點就是固定點（commit SHA、branch、tag、`main`、`HEAD~5`）。沒說就問。Diff 是 `git diff --merge-base <fixed-point>` 加未追蹤檔案（`git ls-files --others --exclude-standard`），commit 清單用 `git log <fixed-point>..HEAD --oneline`。先確認固定點可解析（`git rev-parse <fixed-point>`）且 diff 非空，壞 ref 或空 diff 在這裡就失敗，不要拖到審查中途。

### 2. 找 spec 來源

依序找：

1. Commit 訊息裡的需求引用（issue 編號、issue 連結），用對應 connector 讀取
2. 使用者傳入的路徑
3. Repo 內 `docs/`、`specs/` 下與 branch／功能對應的 spec 檔
4. 都找不到就問 使用者；他說沒有 spec，Spec 軸跳過並在報告註明「no spec available」

### 3. 找 standards 來源

搜 repo 裡所有記錄「code 該怎麼寫」的檔案，`CODING_STANDARDS.md`、`CONTRIBUTING.md`、`AGENTS.md` 存在就必須在清單上。

在 repo 明文規範之上，Standards 軸永遠帶著下面的 **smell baseline**（Fowler《Refactoring》ch.3 的固定清單），兩條規則綁住它：

- **Repo 規範優先**：明文規範背書的寫法，抑制對應 smell。
- **永遠是 judgement call**：每個 smell 是標籤化的啟發（「possible Feature Envy」），不是硬違規；工具已強制檢查的項目跳過。

Smell 清單（是什麼 → 怎麼修），對照 diff 檢查：

- **Mysterious Name**：名字看不出做什麼／裝什麼 → 改名；想不出誠實的名字，代表設計本身模糊
- **Duplicated Code**：同一邏輯形狀在變更中出現多次 → 抽出共用形狀，兩邊都呼叫它
- **Feature Envy**：方法伸手拿別人的資料比用自己的還多 → 把方法搬到它羨慕的資料旁邊
- **Data Clumps**：同幾欄位／參數總是一起旅行 → 綁成一個型別，傳那個型別
- **Primitive Obsession**：用 primitive／string 代表值得有自己型別的領域概念 → 給概念一個小型別
- **Repeated Switches**：對同一型別的 switch／if 串在變更中反覆出現 → 改 polymorphism，或共用一張 map
- **Shotgun Surgery**：一個邏輯變更逼出散落多檔的編輯 → 把一起變的東西收進一個模組
- **Divergent Change**：一個檔案／模組因多個無關理由被改 → 拆開，一個模組只為一個理由變
- **Speculative Generality**：為 spec 沒有的需求加的抽象、參數、hook → 刪掉，inline 回真實需求出現為止
- **Message Chains**：呼叫者不該依賴的 `a.b().c().d()` 長串導航 → 藏到第一個物件的一個方法後面
- **Middle Man**：幾乎只做轉發的 class／function → 砍掉，直接呼叫真正的目標
- **Refused Bequest**：繼承者忽略或覆寫了繼承來的大部分東西 → 放棄繼承，改 composition

### 4. 執行審查

**預設單次審查**：同一個 agent 依序跑完兩軸，報告分開呈現。Diff 大（跨多模組、數百行以上）或 使用者要求時，才拆成兩個平行 subagent 避免 context 互相污染；拆的時候每個 subagent 用全新 context，brief 包含 diff 指令、commit 清單、standards 檔案清單加完整 smell baseline（或 spec 內容），並要求：

- Standards：逐檔／逐 hunk 報告 (a) 違反明文規範處，引用規範（檔案＋規則）；(b) baseline smell，點名並引 hunk。區分硬違規與 judgement call，跳過工具已強制項目，400 字內
- Spec：報告 (a) spec 要求但缺失／部分實作；(b) diff 裡沒被要求的行為（scope creep）；(c) 看似實作但實作有誤的要求。每項引用 spec 原文，400 字內

沒有 spec 時跳過 Spec 軸並在最終報告註明。

### 5. 彙整

兩軸報告放在 `## Standards` 與 `## Spec` 標題下，原文或輕微整理。**不合併、不重排** findings。結尾一行摘要：每軸 findings 總數，以及**各軸內**最嚴重的問題（若有）。不跨軸選單一贏家。
