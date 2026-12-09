# 文件目錄

開始工作前先讀這份目錄，再讀 `01_改善計畫.md` 的狀態總覽與 `02_交接紀錄.md` 最前面一段。文件維護規則見根目錄 `AGENTS.md`。

## docs/

| 文件 | 用途 |
|---|---|
| `docs/README.md` | 本檔。所有說明文件的目錄。 |
| `docs/01_改善計畫.md` | 所有改善項目的狀態、做法與驗收標準。項目進度以這份為準。 |
| `docs/02_交接紀錄.md` | 每一輪工作做了什麼、卡在哪、下一步怎麼做。最新的放最前面。 |
| `docs/03_成果說明.md` | 競賽交件用的成果說明與截圖。截圖在 `docs/images/`。 |
| `docs/04_規格書.md` | 專案規格書：需求、架構、評分邏輯、開發里程碑、交件注意事項。 |
| `docs/05_測試說明.md` | 測試範圍、本地執行方式、GitHub Actions 流程。 |
| `docs/06_資料來源與計算方式.md` | 開放資料 pipeline 的來源、處理步驟與各指標計分方法。 |

## 根目錄的文件

只有這兩份留在根目錄，其他說明文件一律放在 `docs/`。

| 文件 | 用途 |
|---|---|
| `AGENTS.md` | 開發注意事項與文件維護規則。 |
| `README.md` | 專案介紹、啟動方式、API 清單、資料接入指引。競賽對外說明用。 |

## 常用指令

```bash
# 先載入根目錄 .env，再啟動後端（新視窗）與前端；也可在 VS Code「執行工作」選 Start API + Streamlit
# 只啟動其中一個：-Only api 或 -Only app
powershell -ExecutionPolicy Bypass -File scripts/start.ps1

# 前端（Streamlit）
python -m streamlit run app.py

# 後端（FastAPI），文件在 http://127.0.0.1:8000/docs
python -m uvicorn src.api.app:app --reload

# 重新產生 docs/images/ 的截圖（Streamlit 需先啟動；需要 playwright、httpx 與本機 Google Chrome）
pip install playwright httpx
python scripts/capture_screenshots.py

# 重新產生開放資料（F-01，見 docs/06_資料來源與計算方式.md）
pip install -r requirements-pipeline.txt
python -m src.data_pipeline.fetch
python -m src.data_pipeline.build

# 測試（requirements-dev.txt = requirements.txt + pytest）
pip install -r requirements-dev.txt
python -m pytest tests -q
```
