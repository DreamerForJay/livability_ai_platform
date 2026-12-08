# 文件目錄

開始工作前先讀這份目錄，再讀 `01_改善計畫.md` 的狀態總覽與 `02_交接紀錄.md` 最前面一段。文件維護規則見根目錄 `AGENTS.md`。

## docs/

| 文件 | 用途 |
|---|---|
| `docs/README.md` | 本檔。所有說明文件的目錄。 |
| `docs/01_改善計畫.md` | 所有改善項目的狀態、做法與驗收標準。項目進度以這份為準。 |
| `docs/02_交接紀錄.md` | 每一輪工作做了什麼、卡在哪、下一步怎麼做。最新的放最前面。 |
| `docs/03_成果說明.md` | 競賽交件用的成果說明與截圖。截圖在 `docs/images/`。 |

## 根目錄的其他文件

這些文件目前放在專案根目錄，尚未移入 `docs/`（是否搬移見 `01_改善計畫.md` 的 `D-03`）。

| 文件 | 用途 |
|---|---|
| `AGENTS.md` | 開發注意事項與文件維護規則。 |
| `README.md` | 專案介紹、啟動方式、API 清單、資料接入指引。競賽對外說明用。 |
| `SPEC-KIT.md` | 專案規格書：需求、架構、評分邏輯、開發里程碑、交件注意事項。 |
| `TESTING.md` | 測試範圍、本地執行方式、GitHub Actions 流程。 |

## 常用指令

```bash
# 前端（Streamlit）
python -m streamlit run app.py

# 後端（FastAPI），文件在 http://127.0.0.1:8000/docs
python -m uvicorn src.api.app:app --reload

# 重新產生 docs/images/ 的截圖（Streamlit 需先啟動；需要 playwright、httpx 與本機 Google Chrome）
pip install playwright httpx
python scripts/capture_screenshots.py

# 測試（pytest 不在 requirements.txt，需另外安裝，見 D-03）
pip install -r requirements.txt pytest
python -m pytest tests -q
```
