# -*- coding: utf-8 -*-
"""
Streamlit Cloud 部署入口（Phase 33.2 v3 — 全資料連通版）

本機 sync_to_gist.py 把資料推上一個 Secret Gist，這支開機時整包抓下來，
攤回本機那套 專案根/API/、專案根/數據/ 的目錄結構，web_dashboard.py 就照常讀。
要同步哪些檔案定義在 modules/sync_registry.py（推、拉兩端共用）。

關鍵限制：set_page_config 之前不能呼叫任何 st.xxx 函式（會 raise
StreamlitAPIException）。讀 st.secrets 不算，其餘一律用 print 到 stderr。

雲端紀錄看：Streamlit Cloud → Manage app → Logs
"""
import os
import sys
import json
import time
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# 雲端把 repo 當成本機的「程式碼」資料夾，所以 專案根 = repo 的上一層，
# 跟 modules/*.py 裡 parent.parent.parent 算出來的一致。
# LIS_ROOT 可覆寫（測試、或本機裝在別的路徑時用）。
專案根 = Path(os.getenv("LIS_ROOT") or HERE.parent)

from modules import sync_registry as 清單模組

# Streamlit 每次互動都會重跑整支腳本。沒有這層節流的話，
# 每按一個按鈕就打一次 GitHub API（未帶 token 每小時只有 60 次）。
快取有效秒 = 300
_快取戳記 = Path(tempfile.gettempdir()) / "lis_cloud_sync.stamp"

API_BASE = "https://api.github.com"


def _讀secret(key: str):
    try:
        import streamlit as st
        return st.secrets.get(key, None) if hasattr(st, "secrets") else None
    except Exception:
        return None


def _設定值(key: str):
    """Streamlit Secrets 優先，其次環境變數（本機／測試跑得起來）"""
    return _讀secret(key) or os.getenv(key) or None


def _灌環境變數() -> int:
    keys = [
        "LINE_CHANNEL_ACCESS_TOKEN", "LINE_USER_ID",
        "GEMINI_API_KEY", "FUGLE_MARKETDATA_API_KEY", "FUGLE_API_TOKEN",
        "ALPHA_VANTAGE_API_KEY", "NEWS_API_KEY",
        "LIS_DATA_GIST_ID", "GITHUB_TOKEN",
    ]
    n = 0
    for k in keys:
        v = _讀secret(k)
        if v:
            os.environ[k] = str(v)
            n += 1
    return n


def _寫檔(項, 內容: str) -> bool:
    """
    攤回本機目錄結構。portfolio 另外吃 LIS_PORTFOLIO_PATH，
    所以真的寫不進 repo 旁邊時還有 /tmp 這條退路。
    """
    候選 = [清單模組.本機路徑(項, 專案根)]
    if 項.key == "portfolio":
        候選.append(Path(tempfile.gettempdir()) / "lis_portfolio.json")

    for 路徑 in 候選:
        try:
            路徑.parent.mkdir(parents=True, exist_ok=True)
            路徑.write_text(內容, encoding="utf-8")
            if 項.key == "portfolio":
                os.environ["LIS_PORTFOLIO_PATH"] = str(路徑)
            return True
        except (PermissionError, OSError) as e:
            print(f"[streamlit_app] ⚠️ {項.key} 寫入 {路徑} 失敗: {e}",
                  file=sys.stderr)
    return False


def _抓資料Gist(gist_id: str) -> dict:
    """一次 API 呼叫拿回整包檔案 → {gist檔名: 內容}"""
    import requests
    headers = {"Accept": "application/vnd.github.v3+json",
               "User-Agent": "LIS-cloud"}
    # Secret Gist 知道 ID 就讀得到，token 只是為了拉高 rate limit
    token = (os.getenv("GITHUB_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"token {token}"

    r = requests.get(f"{API_BASE}/gists/{gist_id}", headers=headers, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"GitHub API {r.status_code}: {r.text[:160]}")
    return {檔名: 資訊.get("content", "")
            for 檔名, 資訊 in (r.json().get("files") or {}).items()}


def 從Gist載入() -> bool:
    """回傳有沒有真的載到資料"""
    gist_id = str(_設定值("LIS_DATA_GIST_ID") or "").strip()
    if not gist_id:
        return False

    try:
        檔案 = _抓資料Gist(gist_id)
    except Exception as e:
        print(f"[streamlit_app] ❌ 資料 Gist 載入失敗: {e}", file=sys.stderr)
        return False

    寫入了 = []
    for 項 in 清單模組.清單:
        內容 = 檔案.get(項.gist檔名)
        if 內容 is None:
            continue
        try:
            json.loads(內容)
        except (json.JSONDecodeError, ValueError):
            print(f"[streamlit_app] ⚠️ {項.gist檔名} 不是合法 JSON，跳過",
                  file=sys.stderr)
            continue
        if _寫檔(項, 內容):
            寫入了.append(項.key)

    # manifest 讓 dashboard 有辦法顯示「資料多新」——本機排程死掉時看得出來
    manifest = 檔案.get(清單模組.MANIFEST檔名)
    if manifest:
        try:
            os.environ["LIS_CLOUD_SYNC_TIME"] = str(
                json.loads(manifest).get("同步時間", ""))
        except (json.JSONDecodeError, ValueError):
            pass

    print(f"[streamlit_app] ✅ 資料 Gist 載入 {len(寫入了)} 個檔："
          f"{', '.join(寫入了) or '無'}"
          f"（本機同步時間 {os.getenv('LIS_CLOUD_SYNC_TIME', '未知')}）",
          file=sys.stderr)
    return bool(寫入了)


def 從舊URL載入() -> bool:
    """相容舊設定：PORTFOLIO_GIST_URL / SYLVIE_GIST_URL 直接指到 raw 檔"""
    import requests
    對應 = [("PORTFOLIO_GIST_URL", "portfolio"), ("SYLVIE_GIST_URL", "sylvie")]
    好了 = False
    for secret_key, item_key in 對應:
        url = _設定值(secret_key)
        if not url:
            continue
        項 = 清單模組.取項目(item_key)
        try:
            r = requests.get(str(url), timeout=15)
            r.raise_for_status()
            內容 = json.dumps(r.json(), ensure_ascii=False)
        except Exception as e:
            print(f"[streamlit_app] ❌ {secret_key} 載入失敗: {e}",
                  file=sys.stderr)
            continue
        if _寫檔(項, 內容):
            好了 = True
            print(f"[streamlit_app] ✅ 舊式 {secret_key} → {項.key}",
                  file=sys.stderr)
    return 好了


def 建立雲端placeholder() -> None:
    """
    Gist 沒有的檔案補一個空殼，避免 web_dashboard 讀檔炸掉。
    這些在本機是排程每天產生的，雲端只能等下一次同步。
    """
    for 項 in 清單模組.清單:
        if 項.雲端預設 is None:
            continue                      # 模組自己會處理檔案不存在
        路徑 = 清單模組.本機路徑(項, 專案根)
        if 路徑.exists():
            continue
        try:
            路徑.parent.mkdir(parents=True, exist_ok=True)
            路徑.write_text(json.dumps(項.雲端預設, ensure_ascii=False),
                            encoding="utf-8")
            print(f"[streamlit_app] placeholder 建立: {項.gist檔名}",
                  file=sys.stderr)
        except (PermissionError, OSError) as e:
            print(f"[streamlit_app] placeholder 失敗 {項.gist檔名}: {e}",
                  file=sys.stderr)


def 載入雲端資料() -> None:
    n = _灌環境變數()
    print(f"[streamlit_app] 灌入 {n} 個環境變數", file=sys.stderr)

    if not (_設定值("LIS_DATA_GIST_ID") or _設定值("PORTFOLIO_GIST_URL")):
        print("[streamlit_app] 無 LIS_DATA_GIST_ID / PORTFOLIO_GIST_URL → 本機模式",
              file=sys.stderr)
        return

    # 節流：資料是本機排程推的，幾分鐘內重抓沒有意義
    if _快取戳記.exists() and (time.time() - _快取戳記.stat().st_mtime) < 快取有效秒:
        print(f"[streamlit_app] {快取有效秒}s 內已同步過，沿用現有檔案",
              file=sys.stderr)
        建立雲端placeholder()
        return

    好了 = 從Gist載入()
    if not 好了:
        好了 = 從舊URL載入()

    if 好了:
        try:
            _快取戳記.write_text(str(time.time()), encoding="utf-8")
        except OSError:
            pass

    建立雲端placeholder()


載入雲端資料()

# exec 實際 dashboard（它自己會跑 set_page_config）
# LIS_SKIP_DASHBOARD=1 讓 test_cloud_sync.py 能只測資料載入這段
if os.getenv("LIS_SKIP_DASHBOARD") != "1":
    dashboard_path = HERE / "web_dashboard.py"
    exec(open(dashboard_path, encoding="utf-8").read())
