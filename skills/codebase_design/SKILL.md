# Codebase Design

設計**深模組**：小 interface 後面藏大量行為，放在乾淨的 seam 上，透過該 interface 可測。改寫自 mattpocock/skills `codebase-design`（MIT，commit 7dd7987）。

## 共同原則（Karpathy）

- 最小解法：一個 adapter 是假想的 seam，兩個 adapter 才是真的；沒有東西在 seam 兩側變化，就不要引入 seam。
- 不為沒被要求的需求加抽象、參數與彈性。

目標是呼叫者的 leverage、維護者的 locality、所有人的 testability。設計或重構 code 時用這套語言與原則。

## 詞彙（用這些詞，不要換同義詞）

一致的語言就是重點，不要用「component」「service」「API」「boundary」替代。

- **Module**：任何有 interface 與 implementation 的東西，故意不分尺度：function、class、package、跨層 slice 都算。避免用 unit、component、service。
- **Interface**：呼叫者要正確使用模組必須知道的一切：型別簽名，加上 invariants、順序限制、錯誤模式、必要 config、效能特性。避免用 API、signature（太窄，只指型別層）。
- **Implementation**：模組內部的 code 本體。跟 **Adapter** 不同：東西可以是小 adapter 大 implementation（Postgres repo），或大 adapter 小 implementation（in-memory fake）。話題是 seam 時用 adapter，否則用 implementation。
- **Depth**：interface 處的 leverage。呼叫者（或測試）每學一單位 interface 能行使多少行為。大量行為在小 interface 後面是**深**，interface 跟 implementation 差不多複雜是**淺**。
- **Seam**（Michael Feathers）：可以不編輯該處就改變行為的位置；模組 interface 所在之處。Seam 放哪是獨立的設計決策，跟 seam 後面放什麼分開。避免用 boundary（跟 DDD bounded context 撞義）。
- **Adapter**：在 seam 上滿足 interface 的具體東西。描述的是角色（填哪個槽），不是材質（裡面是什麼）。
- **Leverage**：呼叫者從 depth 得到的好處。每學一單位 interface 換到的能力；一個 implementation 在 N 個呼叫點與 M 個測試上回收。
- **Locality**：維護者從 depth 得到的好處。變更、bug、知識、驗證集中在一處，不散到呼叫者。修一次，處處修好。

## 深 vs 淺

深模組 = 小 interface + 大量 implementation；淺模組 = 大 interface + 少量 implementation（避免）。設計 interface 時問：方法能再少嗎？參數能再簡嗎？能把更多複雜度藏進去嗎？

## 原則

- **Depth 是 interface 的性質，不是 implementation 的。** 深模組內部可以由小而可 mock、可替換的零件組成，只要它們不在 interface 上。模組可以有 internal seams（私有、供自己測試）與 external seam（在 interface 上）。
- **Deletion test**：想像刪掉這個模組。複雜度消失，代表它只是 pass-through；複雜度在 N 個呼叫者身上重現，代表它有在賺自己的位置。
- **Interface 就是測試面。** 呼叫者與測試跨同一個 seam。想測 interface **後面**的東西，代表模組形狀大概錯了。
- **一個 adapter 是假想 seam，兩個才是真 seam。** 沒有東西真的在 seam 兩側變化，就不引入 seam。

## 為 testability 設計

1. **接受依賴，不建立依賴**：`processOrder(order, paymentGateway)` 可測；內部 `new StripeGateway()` 不可測。PowerShell／Python 同理：把外部呼叫（第三方 API、檔案路徑）當參數傳入。
2. **回傳結果，不製造 side effect**：`calculateDiscount(cart)` 回傳值可測；直接改 `cart.total` 的版本難測。
3. **小表面積**：方法越少，測試越少；參數越少，測試 setup 越簡單。

## 關係

- Module 恰有一個 Interface（呈現給呼叫者與測試的面）
- Depth 是 Module 的性質，以其 Interface 量測
- Seam 是 Module 的 Interface 所在之處
- Adapter 坐在 Seam 上，滿足 Interface
- Depth 產生 Leverage（給呼叫者）與 Locality（給維護者）

## 不採用的框架

- **Depth as ratio**（implementation 行數／interface 行數）：獎勵灌水 implementation。這裡用 depth-as-leverage。
- **「Interface」指 TypeScript `interface` 關鍵字或 class 的 public methods**：太窄，這裡的 interface 包含呼叫者必須知道的每個事實。
- **「Boundary」**：跟 DDD bounded context 撞義。說 seam 或 interface。
