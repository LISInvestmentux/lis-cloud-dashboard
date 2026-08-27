# LIS Streamlit Cloud 雲端部署指南

## 為什麼要雲端
- 電腦壞了 LIS 也能看 ✅
- 手機隨時看 dashboard ✅
- 排程仍在本機跑（推 LINE），雲端只負責「儀表板可看」

## 資料怎麼從本機到雲端

```
本機 D:\LIS股票投資系統\        Secret Gist              Streamlit Cloud
  API\portfolio.json     ──┐                       ┌── API\portfolio.json
  API\watchlist.json       │  sync_to_gist.py      │   API\watchlist.json
  數據\positional_state    ├──────────────────────►├── 數據\positional_state
  數據\win_rate_db.json    │  （推）        （拉） │   數據\win_rate_db.json
  數據\sylvie_*.json     ──┘   streamlit_app.py    └── 數據\sylvie_*.json
```

程式碼走 GitHub repo，**資料走 Secret Gist**（`.gitignore` 已經把持股類檔案
擋在 repo 外，不會不小心 commit 上去）。要同步哪些檔定義在
`modules/sync_registry.py`，推、拉兩端共用同一份清單 —— 之後要多加一個檔，
只改那一個檔案。

看目前同步了哪些：`python sync_to_gist.py --help`

| 群組 | 內容 | 什麼時候推 |
|---|---|---|
| 核心 | portfolio、watchlist、positional_state、sylvie_portfolio | 每次 LINE 推播後自動推，或手動 `python sync_to_gist.py` |
| 延伸 | win_rate_db、fg_history、peak_tracker、market_universe… | `python sync_to_gist.py --all` |

## 部署步驟（30 分鐘）

### Step 1: 建立資料 Gist（5 分鐘）
1. 去 https://github.com/settings/tokens 開一個 PAT，scope **只勾 `gist`**
2. 填進 `D:\LIS股票投資系統\API\.env`：
   ```
   GITHUB_TOKEN=ghp_xxx
   ```
3. 跑一次：
   ```powershell
   cd D:\LIS股票投資系統\程式碼
   python sync_to_gist.py --init
   ```
   它會建一個 **Secret Gist**、把現有資料檔全塞進去，然後印出：
   ```
   ① 填進 API/.env：
      LIS_DATA_GIST_ID=abc123...
   ② 填進 Streamlit Cloud → Settings → Secrets：
      LIS_DATA_GIST_ID = "abc123..."
   ```
4. 照著把 `LIS_DATA_GIST_ID` 填回 `.env`

> ⚠️ Secret Gist 不是真的「秘密」，URL 拿到的人都能看。
> 但因為 URL 是隨機 hash，比 public repo 安全。
> 若要更安全，未來改用 AWS S3 + signed URL。

### Step 2: 推 LIS code 到 GitHub（10 分鐘）
1. 在 https://github.com/new 建 repo 名 `lis-cloud-dashboard`，選 Private
2. 在本機跑：
   ```powershell
   cd D:\LIS股票投資系統\程式碼
   git init
   git add .
   git commit -m "LIS 雲端部署版"
   git remote add origin https://github.com/LISInvestmentux/lis-cloud-dashboard.git
   git push -u origin main
   ```
3. `.gitignore` 已經把 `portfolio.json` / `.env` 排除，不會上傳敏感資料 ✅

### Step 3: 連結 Streamlit Cloud（10 分鐘）
1. 去 https://share.streamlit.io
2. 用 GitHub 登入
3. 點「New app」
4. 選 repo `LISInvestmentux/lis-cloud-dashboard`
5. Main file path 填：`streamlit_app.py`
6. App URL 取名：`lis-portfolio`（之後變 `https://lis-portfolio.streamlit.app`）

### Step 4: 設定 Secrets（10 分鐘）
1. 進 Streamlit app 後台 → Settings → Secrets
2. 貼 `.streamlit/secrets.toml.example` 內容
3. 把每行的 `"你的_xxx"` 換成實際值：
   - `LINE_CHANNEL_ACCESS_TOKEN` ← 從 `D:\LIS股票投資系統\API\.env` 找
   - `LINE_USER_ID` ← 同上
   - `GEMINI_API_KEY` ← 同上
   - `FUGLE_API_TOKEN` ← 同上（如有）
   - `LIS_DATA_GIST_ID` ← Step 1 印出來的那串
4. 按「Save」會自動 redeploy

### Step 5: 驗證（5 分鐘）
1. 開 `https://lis-portfolio.streamlit.app`
2. 應該看到 LIS dashboard（持股/水位/F&G 等）
3. 卡住的話 → Manage app → Logs，找 `[streamlit_app]` 開頭那幾行：
   - `✅ 資料 Gist 載入 N 個檔` → 正常
   - `無 LIS_DATA_GIST_ID / PORTFOLIO_GIST_URL` → Secrets 沒設或打錯字
   - `GitHub API 404` → Gist ID 錯了
   - `GitHub API 403` → 撞到 rate limit，Secrets 補一行 `GITHUB_TOKEN`

## 更新流程

### 改程式碼
```powershell
cd D:\LIS股票投資系統\程式碼
git add .
git commit -m "改了 X"
git push
```
Streamlit Cloud 會自動偵測 push 並重新部署（30 秒）

### 改資料（買賣後）
1. 本機改 `D:\LIS股票投資系統\API\portfolio.json`
2. 推上去：雙擊 `同步雲端.bat`，或
   ```powershell
   python sync_to_gist.py          # 核心
   python sync_to_gist.py --all    # 連勝率庫、F&G 歷史一起
   ```
3. Streamlit app 重新整理（雲端每 5 分鐘才會重抓一次 Gist，急的話按 Rerun）

多數情況不用手動 —— `push_今日行動.py`、`push_5cards.py`、`add_pending_order.py`
這些推播腳本跑完會自己呼叫 `自動同步()` 把核心那組推上去。

### 不確定雲端資料新不新
```powershell
python sync_to_gist.py --status
```
逐檔列出本機時間 vs 雲端狀態（✅ 同步 / ⚠️ 落後 / — 還沒推上去），
最下面會顯示整包資料最後同步時間跟來源主機。本機排程死掉的時候，
這是第一個該跑的指令。

### 常用指令
| 指令 | 做什麼 |
|---|---|
| `python sync_to_gist.py` | 推核心那組 |
| `python sync_to_gist.py --all` | 全部推 |
| `python sync_to_gist.py --only portfolio,win_rate` | 只推指定的 |
| `python sync_to_gist.py --status` | 只看差異，不推 |
| `python sync_to_gist.py --all --dry-run` | 印出會推什麼，不真的推 |
| `python test_cloud_sync.py` | 離線端到端測試（不碰真的 GitHub） |

同一份內容不會重複推 —— 比對過雜湊才 PATCH，所以 Gist 不會被灌一堆
沒差別的 revision，推播腳本每天呼叫幾十次也不會有事。

## 限制
- Streamlit Cloud 免費版：1 GB RAM / 不能跑背景排程
- 推播 LINE / 抓 yfinance / Gemini 仍在本機排程跑
- 雲端只是「看 dashboard」+「測新功能」
- **雲端是唯讀的**：資料單向從本機流向雲端，在雲端改動不會回寫本機
- 本機沒推過的檔，雲端會用空 placeholder 頂著（dashboard 不會炸，但那格是空的）
- Gist 單檔上限約 1 MB，超過的 `sync_to_gist.py` 會擋下並提示
- 若本機壞了 → 看得到最後一次同步的資料（`--status` 會告訴你那是什麼時候）

## 後續可做
- [ ] 資料量再長大就換掉 Gist（S3 + signed URL，或 Supabase）
- [ ] Phase 33.3 LIFF 整合（手機 LINE 內打開）
- [ ] 雲端排程：用 GitHub Actions cron（每小時拉 yfinance 寫 Gist）
- [ ] 多帳號：Ryan + Sylvie 兩套 dashboard

## 待 Ryan 自己做的事
1. ✅ 建 GitHub PAT（scope 只要 gist）+ 跑 `sync_to_gist.py --init`
2. ✅ 建 GitHub repo（Private）
3. ✅ 在 Streamlit Cloud 連結 + 設 Secrets
4. ✅ 第一次部署驗證能跑

Claude 已準備好的檔案（不用動）：
- `requirements.txt`
- `.streamlit/config.toml`
- `.streamlit/secrets.toml.example`
- `.gitignore`
- `streamlit_app.py`（雲端入口，開機拉 Gist）
- `web_dashboard.py`（既有的 dashboard）
- `sync_to_gist.py`（本機推 Gist）
- `modules/sync_registry.py`（要同步哪些檔，推拉兩端共用）
- `同步雲端.bat`（不想打指令就雙擊這個）
- `test_cloud_sync.py`（離線端到端測試）
