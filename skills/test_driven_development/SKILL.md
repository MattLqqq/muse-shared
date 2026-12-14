# Test-Driven Development

TDD 是 red → green 迴圈。改寫自 mattpocock/skills `tdd`（MIT，commit 7dd7987，含 tests.md／mocking.md 精華），加入既有 script 的 characterization test 路徑。

## 共同原則（Karpathy）

- 先講假設，不藏困惑；有多種解讀就攤開，不默默選一個。
- 最小解法：只寫剛好讓測試通過的 code，不預期未來的測試、不加投機功能。
- 只動必須動的；重構屬於 review 階段，不在 red → green 迴圈裡。
- 目標可驗證：「加驗證」變成「先寫 invalid input 的測試，再讓它通過」。

探索 codebase 時讀 `GLOSSARY.md`（若存在），讓測試名稱與 interface 詞彙跟專案領域語言一致，並尊重觸及區域的 ADR。

## 什麼是好測試

測試透過 public interface 驗證行為，不驗證實作細節。Code 可以整個換掉，測試不該跟著壞。好測試讀起來像規格：「使用者能用有效購物車結帳」說清了什麼能力存在，且因為不在乎內部結構，重構後仍成立。

- 測呼叫者在乎的行為，用 public API
- 描述 WHAT，不是 HOW；一個測試一個邏輯 assert
- 期望值來自獨立的真相來源：已知正確的 literal、worked example、spec

## Seams：測試放哪

**Seam** 是你測試的 public 邊界：不伸手進內部就能觀察行為的 interface。測試住在 seam 上，永遠不對著內部寫。

**只在事先同意的 seam 上測。** 寫任何測試前，先寫下要測的 seam 並跟 使用者確認，沒有確認的 seam 不寫測試。問：「public interface 是什麼、該測哪些 seam？」每個提議的 seam 附一行：它抓得到什麼、漏掉什麼。Interface 形狀本身有疑問時（模組多深、seam 放哪、interface 暴露什麼），參考 `codebase_design` skill 的詞彙。

## 既有 script 路徑（適配）

既有 PowerShell／Python script 多半沒有測試框架。改這類 code 時不硬套全 TDD：

1. 先寫 **characterization test** 鎖住現有行為（輸入 fixture → 現有輸出 snapshot），確認它在改版前通過
2. 再用 red-green 迴圈做新行為，每次一個 vertical slice
3. PowerShell 用 Pester、Python 用 pytest；沒有框架的專案先問 使用者要不要引入，不要默默加依賴

## 反模式

- **Implementation-coupled**：mock 內部協作者、測 private method、透過 side channel 驗證（查 DB 而不是用 interface）。徵兆：行為沒變、重構就讓測試壞掉
- **Tautological**：assert 用跟 code 相同的方式重算期望值（`expect(add(a,b)).toBe(a+b)`、手算的 snapshot、常數等於自己），構造上必過、永遠無法跟 code 意見不同
- **Mock drift**：邊界 mock 回傳／拋出／寫入真實依賴永遠不會有的東西，測試對著不存在的行為通過。Mock 行為也要來自獨立真相：錄下的 response、依賴文件或型別、contract test
- **Horizontal slicing**：先寫完所有測試再寫所有實作。批量測試驗證的是想像的行為。改用 **vertical slices**：一個測試 → 一個實作 → 重複，每個測試是回應上一輪所學的 tracer bullet

## Mock 紀律

只在**系統邊界** mock：外部 API（第三方服務等）、時間／隨機、必要時 filesystem 與 DB（優先 test DB 或 fixture 檔）。不 mock 自己的模組、內部協作者、任何自己控制的東西。

邊界 interface 設計成好 mock 的形狀：依賴用傳入不用內部建立（dependency injection）；每個外部操作一個專屬 function，不用一個帶條件邏輯的 generic fetcher。

## 迴圈規則

- **Red before green**：先寫 failing test，再寫剛好通過的 code
- **一次一個 slice**：一個 seam、一個測試、一個最小實作
- **重構不在迴圈裡**：屬於 `code_review` 階段
