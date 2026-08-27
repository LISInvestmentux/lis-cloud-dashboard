# -*- coding: utf-8 -*-
"""
本機 ↔ 雲端 Gist 同步 端到端測試（離線，不會碰到真的 GitHub）

用假的 Gist server（記憶體 dict）跑完整條路：
  本機資料夾 → sync_to_gist.py 推 → 假 Gist → streamlit_app.py 拉 → 雲端資料夾

驗證：
  1. 第一次全推
  2. 沒改東西 → 全部略過（不會在 Gist 生一堆沒差別的 revision）
  3. 改一個檔 → 只推那一個
  4. 壞掉的 JSON 擋下來，不會污染雲端
  5. 雲端拉回來的內容跟本機一模一樣
  6. 缺的檔案補 placeholder，不會讓 dashboard 炸掉

跑法：python test_cloud_sync.py
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

程式碼 = Path(__file__).resolve().parent
sys.path.insert(0, str(程式碼))

import requests

from modules import sync_registry as 清單模組

假GIST_ID = "test1234567890"
通過, 失敗 = [], []


def 檢查(說明: str, 條件: bool, 補充: str = "") -> None:
    if 條件:
        通過.append(說明)
        print(f"  ✅ {說明}")
    else:
        失敗.append(說明)
        print(f"  ❌ {說明}{('  ← ' + 補充) if 補充 else ''}")


# ══════════════════════════════════════════════════
# 假的 GitHub Gist API
# ══════════════════════════════════════════════════

假Gist內容: dict[str, str] = {}
呼叫紀錄: list[tuple[str, str]] = []


class 假回應:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload, ensure_ascii=False)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


def _gist_payload() -> dict:
    return {
        "id": 假GIST_ID,
        "html_url": f"https://gist.github.com/{假GIST_ID}",
        "files": {
            名: {"content": c, "truncated": False,
                 "raw_url": f"https://gist.githubusercontent.com/{假GIST_ID}/raw/{名}"}
            for 名, c in 假Gist內容.items()
        },
    }


def 假request(method: str, url: str, **kw):
    呼叫紀錄.append((method.upper(), url))
    m = method.upper()
    if m == "GET" and f"/gists/{假GIST_ID}" in url:
        return 假回應(200, _gist_payload())
    if m == "PATCH" and f"/gists/{假GIST_ID}" in url:
        for 名, v in (kw.get("json") or {}).get("files", {}).items():
            假Gist內容[名] = v["content"]
        return 假回應(200, _gist_payload())
    if m == "POST" and url.endswith("/gists"):
        for 名, v in (kw.get("json") or {}).get("files", {}).items():
            假Gist內容[名] = v["content"]
        return 假回應(201, _gist_payload())
    return 假回應(404, {"message": "Not Found"})


def 假get(url: str, **kw):
    return 假request("GET", url, **kw)


requests.request = 假request
requests.get = 假get


# ══════════════════════════════════════════════════
# 假的本機資料夾
# ══════════════════════════════════════════════════

樣本 = {
    "portfolio": {"current_positions": [{"symbol": "NVDA", "shares": 10}],
                  "cash": 100000},
    "watchlist": {"regions": [{"id": "us", "symbols": ["AMD"]}]},
    "positional": {"scores": {"NVDA": 78}, "details": {"NVDA": {"ma": "多頭"}}},
    "sylvie": {"持股": [{"代號": "2330"}], "已實現": []},
    "win_rate": {"標的": {"NVDA": {"勝": 6, "敗": 2}}},
    "fg_history": [{"date": "2026-08-01", "value": 42}],
}


def 建本機(根: Path) -> None:
    for key, 資料 in 樣本.items():
        路徑 = 清單模組.本機路徑(清單模組.取項目(key), 根)
        路徑.parent.mkdir(parents=True, exist_ok=True)
        路徑.write_text(json.dumps(資料, ensure_ascii=False, indent=2),
                        encoding="utf-8")


本機根 = Path(tempfile.mkdtemp(prefix="lis_local_"))
雲端根 = Path(tempfile.mkdtemp(prefix="lis_cloud_"))
建本機(本機根)

os.environ["LIS_ROOT"] = str(本機根)
os.environ["GITHUB_TOKEN"] = "ghp_fake_for_test"
os.environ["LIS_DATA_GIST_ID"] = 假GIST_ID
os.environ.pop("GIST_ID_PORTFOLIO", None)
os.environ.pop("GIST_ID_SYLVIE", None)

import sync_to_gist   # noqa: E402  （要先設好 env 才能 import）


# ══════════════════════════════════════════════════
print("\n① 第一次全推")
r1 = sync_to_gist.同步(清單模組.清單, 靜音=True)
檢查("6 個有資料的檔都推上去", sorted(r1["推送"]) == sorted(樣本.keys()),
     f"實際 {sorted(r1['推送'])}")
檢查("沒有真正的失敗", not r1["失敗"], f"{r1['失敗']}")
檢查("本機還沒產生的檔歸「缺檔」不歸「失敗」",
     sorted(r1["缺檔"]) == sorted(項.key for 項 in 清單模組.清單
                                  if 項.key not in 樣本),
     f"{r1['缺檔']}")
檢查("manifest 一起寫進 Gist", 清單模組.MANIFEST檔名 in 假Gist內容)

print("\n② 沒改東西再推一次")
呼叫紀錄.clear()
r2 = sync_to_gist.同步(清單模組.清單, 靜音=True)
檢查("全部略過", not r2["推送"] and sorted(r2["略過"]) == sorted(樣本.keys()),
     f"推送 {r2['推送']}")
檢查("沒有發出 PATCH（不製造空 revision）",
     not any(m == "PATCH" for m, _ in 呼叫紀錄))

print("\n③ 只改 portfolio")
p = 清單模組.本機路徑(清單模組.取項目("portfolio"), 本機根)
p.write_text(json.dumps({"current_positions": [{"symbol": "NVDA", "shares": 25}],
                         "cash": 50000}, ensure_ascii=False), encoding="utf-8")
r3 = sync_to_gist.同步(清單模組.清單, 靜音=True)
檢查("只推 portfolio 一個", r3["推送"] == ["portfolio"], f"{r3['推送']}")
檢查("雲端拿到新的 shares",
     json.loads(假Gist內容["portfolio.json"])["current_positions"][0]["shares"] == 25)
manifest = json.loads(假Gist內容[清單模組.MANIFEST檔名])
檢查("只推一個檔時 manifest 仍記得其他檔",
     all(清單模組.取項目(k).gist檔名 in manifest["檔案"] for k in 樣本),
     f"{sorted(manifest['檔案'])}")

print("\n④ 換行／縮排不同但內容一樣 → 不該重推")
p.write_text(json.dumps({"cash": 50000,
                         "current_positions": [{"shares": 25, "symbol": "NVDA"}]},
                        ensure_ascii=False, indent=4), encoding="utf-8")
r4 = sync_to_gist.同步([清單模組.取項目("portfolio")], 靜音=True)
檢查("重排的同一份 JSON 被認出來", r4["略過"] == ["portfolio"], f"{r4}")

print("\n⑤ 壞掉的 JSON 要擋下來")
好內容 = 假Gist內容["win_rate_db.json"]
壞 = 清單模組.本機路徑(清單模組.取項目("win_rate"), 本機根)
壞.write_text('{"標的": {"NVDA": ', encoding="utf-8")
r5 = sync_to_gist.同步([清單模組.取項目("win_rate")], 靜音=True)
檢查("壞 JSON 進不了雲端", "win_rate" not in r5["推送"])
檢查("失敗原因說得清楚",
     any("JSON 壞掉" in 原因 for _, 原因 in r5["失敗"]), f"{r5['失敗']}")
檢查("雲端舊資料沒被蓋掉", 假Gist內容["win_rate_db.json"] == 好內容)
壞.write_text(json.dumps(樣本["win_rate"], ensure_ascii=False), encoding="utf-8")

print("\n⑤b 缺檔不該讓推播流程以為同步壞了")
檢查("自動同步() 在有缺檔時仍回 True", sync_to_gist.自動同步(silent=True) is True)

print("\n⑥ 雲端（Streamlit）拉回來")
sync_to_gist.同步(清單模組.清單, 靜音=True)
戳記 = Path(tempfile.gettempdir()) / "lis_cloud_sync.stamp"
戳記.unlink(missing_ok=True)
os.environ["LIS_ROOT"] = str(雲端根)
os.environ["LIS_SKIP_DASHBOARD"] = "1"
import streamlit_app   # noqa: E402  （import 時就會跑載入）

for key in 樣本:
    本機檔 = 清單模組.本機路徑(清單模組.取項目(key), 本機根)
    雲端檔 = 清單模組.本機路徑(清單模組.取項目(key), 雲端根)
    檢查(f"{key} 落到雲端且內容一致",
         雲端檔.exists() and
         json.loads(雲端檔.read_text(encoding="utf-8")) ==
         json.loads(本機檔.read_text(encoding="utf-8")))

檢查("雲端知道本機是什麼時候同步的",
     bool(os.getenv("LIS_CLOUD_SYNC_TIME")))
檢查("portfolio 路徑有指給模組用",
     os.getenv("LIS_PORTFOLIO_PATH", "").endswith("portfolio.json"))

print("\n⑦ Gist 沒有的檔 → 補 placeholder")
缺的 = [項 for 項 in 清單模組.清單
        if 項.雲端預設 is not None and 項.key not in 樣本]
for 項 in 缺的:
    路徑 = 清單模組.本機路徑(項, 雲端根)
    檢查(f"{項.key} 有 placeholder 不會 FileNotFoundError", 路徑.exists())
檢查("有 placeholder 的項目確實被測到", bool(缺的))

print("\n⑧ 升級情境：.env 同時留著舊的單檔 Gist ID")
# 兩種都設 → 一定要走統一 Gist，否則本機推舊的、雲端讀新的，
# portfolio 會永遠停在 --init 那份快照，--status 還會說「✅ 同步」
os.environ["GIST_ID_PORTFOLIO"] = "舊的_portfolio_gist"
os.environ["GIST_ID_SYLVIE"] = "舊的_sylvie_gist"
檢查("portfolio 走統一 Gist，不走舊的",
     sync_to_gist.目標Gist(清單模組.取項目("portfolio")) == 假GIST_ID,
     sync_to_gist.目標Gist(清單模組.取項目("portfolio")))
檢查("sylvie 走統一 Gist，不走舊的",
     sync_to_gist.目標Gist(清單模組.取項目("sylvie")) == 假GIST_ID)

# 還沒 --init 的舊使用者：沒有統一 Gist 才退回舊的
原本 = sync_to_gist.DATA_GIST
sync_to_gist.DATA_GIST = ""
檢查("沒設 LIS_DATA_GIST_ID 時退回舊的單檔 Gist",
     sync_to_gist.目標Gist(清單模組.取項目("portfolio")) == "舊的_portfolio_gist")
檢查("沒有舊環境變數的項目就沒有去處（會被列為失敗）",
     sync_to_gist.目標Gist(清單模組.取項目("positional")) == "")
sync_to_gist.DATA_GIST = 原本

# ══════════════════════════════════════════════════
shutil.rmtree(本機根, ignore_errors=True)
shutil.rmtree(雲端根, ignore_errors=True)
戳記.unlink(missing_ok=True)

print(f"\n{'─' * 60}")
print(f"📊 通過 {len(通過)} ／ 失敗 {len(失敗)}")
for f in 失敗:
    print(f"   ❌ {f}")
sys.exit(0 if not 失敗 else 1)
