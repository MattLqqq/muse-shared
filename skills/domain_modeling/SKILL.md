# Domain Modeling

主動建立並磨利專案的領域模型。改寫自 mattpocock/skills `domain-modeling`（MIT，commit 7dd7987）。

## 共同原則（Karpathy）

- 先講假設，不藏困惑；術語衝突時攤開，不默默選一個解讀。
- 最小文件：只寫確定下來的術語與決策，不預先建空架構。

這是**主動**紀律：挑戰術語、發明邊界情境、術語與決策一結晶就寫下來。單純讀 `GLOSSARY.md` 用詞彙不是這個 skill，那是任何 skill 都該有的一行習慣；這個 skill 用在**改變模型**的時候。

## 檔案結構

多數 repo 是單一 bounded context（DDD 意義）：

```
/
├── GLOSSARY.md
├── docs/
│   └── adr/
│       ├── 0001-event-sourced-orders.md
│       └── 0002-postgres-for-write-model.md
└── src/
```

根目錄有 `GLOSSARY-MAP.md` 代表多個 context，map 指向各自的位置，系統級 ADR 放根目錄 `docs/adr/`，context 專屬的放該 context 下。

檔案 lazy 建立：有東西寫才建。沒有 `GLOSSARY.md` 就在第一個術語確定時建；沒有 `docs/adr/` 就在第一個 ADR 需要時建。

## 過程中

### 對照術語表挑戰

使用者用的術語跟 `GLOSSARY.md` 既有語言衝突時，立刻指出：「術語表把『取消』定義成 X，你現在好像指 Y，哪個？」

### 磨利模糊語言

使用者用模糊或多義的詞時，提議精確的 canonical term：「你說的『帳戶』是指 Customer 還是 User？那是兩件事。」

### 用具體情境討論

討論領域關係時，用具體情境做壓力測試。發明能探測邊界的情境，逼概念之間的界線變精確。

### 跟 code 交叉核對

使用者陳述某件事如何運作時，檢查 code 是否同意。矛盾就攤開：「你的 code 把整個 Order 取消，但你剛說可以部分取消，哪個是對的？」

### 即時更新 GLOSSARY.md

術語一確定就當場更新，不批量累積。`GLOSSARY.md` 完全不放實作細節：它不是 spec、不是草稿紙、不是實作決策的存放處，它就是術語表，僅此而已。

格式：每個術語一節，定義一到兩句，必要時加「避免用：」列出不要用的同義詞。

### ADR sparingly

三個條件全成立才提議寫 ADR：

1. **難逆轉**：之後改主意的成本有意義
2. **無 context 會令人意外**：未來的讀者會問「為什麼這樣做？」
3. **真實 trade-off 的結果**：有過真正的替代方案，基於具體理由選了這個

缺任何一個就跳過 ADR。

格式：`docs/adr/NNNN-<slug>.md`，內容含標題、狀態、context、決策、後果；保持短，一頁內。
