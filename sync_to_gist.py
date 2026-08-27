# -*- coding: utf-8 -*-
"""
LIS 本機 → Secret Gist 資料同步（Phase 33.2 → 雲端連通版）

本機排程算完的東西（持股、波段分數、勝率庫、F&G 歷史…）推到一個 Secret Gist，
Streamlit Cloud 的 streamlit_app.py 再從同一個 Gist 抓下來。
要同步哪些檔案定義在 modules/sync_registry.py，兩端共用同一份清單。

使用：
  python sync_to_gist.py                    # 同步「核心」（買賣後最常用）
  python sync_to_gist.py --all              # 核心 + 延伸，全部同步
  python sync_to_gist.py --only portfolio,win_rate
  python sync_to_gist.py --status           # 只看本機 vs 雲端差異，不推
  python sync_to_gist.py --all --dry-run    # 印出會推什麼，不真的推
  python sync_to_gist.py --init             # 第一次：建立資料 Gist
  python sync_to_gist.py --sylvie           # 舊指令，仍可用

設定（API/.env）：
  GITHUB_TOKEN=ghp_xxx        Personal Access Token，scope 只需要 gist
  LIS_DATA_GIST_ID=abc123     所有資料檔共用的 Secret Gist（--init 會幫你建）

  # 舊版「一個檔一個 Gist」仍相容，只在沒設 LIS_DATA_GIST_ID 時才用：
  GIST_ID_PORTFOLIO=...
  GIST_ID_SYLVIE=...
"""
import os
import sys
import json
import platform
import time
from datetime import datetime
from pathlib import Path

import requests

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# LIS_ROOT 可覆寫（測試、或本機裝在別的路徑時用）
專案根 = Path(os.getenv("LIS_ROOT") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dotenv import load_dotenv
load_dotenv(專案根 / "API" / ".env")

from modules import sync_registry as 清單模組

GH_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
DATA_GIST = os.getenv("LIS_DATA_GIST_ID", "").strip()

API_BASE = "https://api.github.com"
逾時 = 20


# ══════════════════════════════════════════════════
# HTTP
# ══════════════════════════════════════════════════

def _headers() -> dict:
    return {
        "Authorization": f"token {GH_TOKEN}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "LIS-sync",
    }


def _請求(method: str, url: str, 重試: int = 4, **kw):
    """
    網路／5xx／429 才重試（2s→4s→8s→16s）。
    401/403/404 是設定錯，重試只是浪費時間，直接回。
    """
    延遲 = 2
    最後 = None
    for 第幾次 in range(重試 + 1):
        try:
            r = requests.request(method, url, timeout=逾時, **kw)
            if r.status_code < 500 and r.status_code != 429:
                return r
            最後 = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            最後 = str(e)
        if 第幾次 < 重試:
            time.sleep(延遲)
            延遲 *= 2
    print(f"⚠️ {method} {url} 重試 {重試} 次仍失敗：{最後}")
    return None


def 抓Gist(gist_id: str) -> dict:
    """回傳 {gist檔名: 內容字串}；抓不到回 {}"""
    if not gist_id:
        return {}
    r = _請求("GET", f"{API_BASE}/gists/{gist_id}", headers=_headers())
    if r is None or r.status_code != 200:
        碼 = r.status_code if r is not None else "無回應"
        print(f"⚠️ 讀取 Gist {gist_id} 失敗（{碼}）→ 當成全新，全部推")
        return {}
    出 = {}
    for 檔名, 資訊 in (r.json().get("files") or {}).items():
        if 資訊.get("truncated"):
            # content 被截斷，內容比不得，標成 None 逼它重推
            出[檔名] = None
            continue
        出[檔名] = 資訊.get("content", "")
    return 出


# ══════════════════════════════════════════════════
# 收集本機檔案
# ══════════════════════════════════════════════════

def 讀取本機(項) -> tuple[str | None, str]:
    """回傳 (內容, 狀態)；內容為 None 代表不能推"""
    路徑 = 清單模組.本機路徑(項, 專案根)
    if not 路徑.exists():
        return None, "本機沒有"

    try:
        原始 = 路徑.read_text(encoding="utf-8")
    except OSError as e:
        return None, f"讀不到（{e}）"

    if len(原始.encode("utf-8")) > 清單模組.單檔上限:
        return None, f"太大（{len(原始) // 1024} KB，Gist 單檔上限 ~1 MB）"

    # 推壞掉的 JSON 上雲端 = 雲端 dashboard 直接掛，寧可擋在這裡
    try:
        json.loads(原始)
    except (json.JSONDecodeError, ValueError) as e:
        return None, f"JSON 壞掉（{e}）"

    return 原始, "ok"


def 目標Gist(項) -> str:
    """
    統一資料 Gist 優先；舊版「一個檔一個 Gist」只在還沒設 LIS_DATA_GIST_ID 時當退路。

    升級時 .env 裡兩種都有是常態（舊的 GIST_ID_PORTFOLIO 還在，--init 又加了
    LIS_DATA_GIST_ID）。這時若還推舊 Gist，雲端讀的卻是統一 Gist，portfolio
    就會永遠停在 --init 當下那份快照，而 --status 還會說「✅ 同步」。
    """
    if DATA_GIST:
        return DATA_GIST
    if 項.舊環境變數:
        return os.getenv(項.舊環境變數, "").strip()
    return ""


# ══════════════════════════════════════════════════
# 主流程
# ══════════════════════════════════════════════════

def 同步(項目清單, dry_run: bool = False, 靜音: bool = False) -> dict:
    """
    把指定項目推上 Gist。同一個 Gist 的檔案合併成一次 PATCH。

    回傳 {"推送": [...], "略過": [...], "缺檔": [...], "失敗": [(key, 原因), ...]}
    「缺檔」跟「失敗」分開：本機還沒產生那個檔（例如還沒跑過週掃描）不是錯誤，
    不該讓推播流程的 自動同步() 回 False。
    """
    結果 = {"推送": [], "略過": [], "缺檔": [], "失敗": []}

    def 說(*a):
        if not 靜音:
            print(*a)

    if not GH_TOKEN:
        結果["失敗"] = [(項.key, "未設 GITHUB_TOKEN") for 項 in 項目清單]
        說("❌ 未設 GITHUB_TOKEN（API/.env，scope 需要 gist）")
        return 結果

    # 1. 依目標 Gist 分組
    分組: dict[str, list] = {}
    for 項 in 項目清單:
        gid = 目標Gist(項)
        if not gid:
            結果["失敗"].append((項.key, "未設 LIS_DATA_GIST_ID（先跑 --init）"))
            continue
        分組.setdefault(gid, []).append(項)

    if not 分組:
        說("❌ 沒有可用的 Gist ID — 先跑：python sync_to_gist.py --init")
        return 結果

    # 2. 每個 Gist：抓一次現況 → 只推有變的
    for gid, 項目們 in 分組.items():
        遠端 = 抓Gist(gid)
        本次: dict[str, dict] = {}

        for 項 in 項目們:
            內容, 狀態 = 讀取本機(項)
            if 內容 is None:
                if 狀態 == "本機沒有":
                    結果["缺檔"].append(項.key)
                else:
                    結果["失敗"].append((項.key, 狀態))
                說(f"  ⚠️ {項.key:<19} {狀態}")
                continue

            舊 = 遠端.get(項.gist檔名)
            if 舊 is not None and \
                    清單模組.正規化json(舊) == 清單模組.正規化json(內容):
                結果["略過"].append(項.key)
                說(f"  ─ {項.key:<19} 沒變，略過")
                continue

            本次[項.gist檔名] = {"content": 內容}
            結果["推送"].append(項.key)
            說(f"  ↑ {項.key:<19} {len(內容) // 1024 or 1} KB")

        if not 本次:
            continue

        # 3. manifest：雲端才知道這批資料多新、是誰推的。
        #    這次只推部分檔案時要沿用舊 manifest，不然沒推到的檔就從紀錄裡消失了。
        檔案雜湊 = {}
        舊manifest = 遠端.get(清單模組.MANIFEST檔名)
        if 舊manifest:
            try:
                檔案雜湊 = dict(json.loads(舊manifest).get("檔案") or {})
            except (json.JSONDecodeError, ValueError, TypeError):
                pass
        for 檔名, v in 本次.items():
            檔案雜湊[檔名] = 清單模組.內容雜湊(清單模組.正規化json(v["content"]))

        本次[清單模組.MANIFEST檔名] = {"content": json.dumps({
            "同步時間": datetime.now().astimezone().isoformat(timespec="seconds"),
            "來源主機": platform.node() or "未知",
            "檔案": 檔案雜湊,
        }, ensure_ascii=False, indent=2)}

        if dry_run:
            說(f"  [dry-run] 不會真的 PATCH Gist {gid}（{len(本次) - 1} 個檔）")
            continue

        r = _請求("PATCH", f"{API_BASE}/gists/{gid}",
                  headers=_headers(), json={"files": 本次})
        if r is None or r.status_code != 200:
            碼 = r.status_code if r is not None else "無回應"
            內文 = r.text[:200] if r is not None else ""
            說(f"❌ Gist {gid} 更新失敗（{碼}）：{內文}")
            推過的 = [項.key for 項 in 項目們 if 項.key in 結果["推送"]]
            for k in 推過的:
                結果["推送"].remove(k)
                結果["失敗"].append((k, f"PATCH 失敗 {碼}"))
        else:
            說(f"  ✅ Gist {gid} 已更新 → {r.json().get('html_url', '')}")

    return 結果


# ══════════════════════════════════════════════════
# 狀態檢視
# ══════════════════════════════════════════════════

def 看狀態(項目清單) -> None:
    """本機 vs 雲端逐檔比對 — 排程死掉的時候第一個要跑的指令"""
    print("📊 LIS 本機 ↔ 雲端 資料狀態\n")
    print(f"  {'項目':<19} {'群組':<5} {'本機':<22} 雲端")
    print("  " + "─" * 74)

    快取: dict[str, dict] = {}
    for 項 in 項目清單:
        gid = 目標Gist(項)
        if gid and gid not in 快取:
            快取[gid] = 抓Gist(gid) if GH_TOKEN else {}

        路徑 = 清單模組.本機路徑(項, 專案根)
        if 路徑.exists():
            改動 = datetime.fromtimestamp(路徑.stat().st_mtime)
            本機 = f"{改動:%m-%d %H:%M} ({路徑.stat().st_size // 1024 or 1}KB)"
            本機內容 = 路徑.read_text(encoding="utf-8", errors="replace")
        else:
            本機, 本機內容 = "— 沒有", None

        遠端內容 = 快取.get(gid, {}).get(項.gist檔名)
        if not gid:
            雲端 = "— 未設 Gist ID"
        elif 遠端內容 is None and 項.gist檔名 not in 快取.get(gid, {}):
            雲端 = "— 還沒推上去"
        elif 本機內容 is None:
            雲端 = "有（本機沒有）"
        elif 清單模組.正規化json(遠端內容 or "") == 清單模組.正規化json(本機內容):
            雲端 = "✅ 同步"
        else:
            雲端 = "⚠️ 落後，需要推"

        print(f"  {項.key:<19} {項.群組:<5} {本機:<22} {雲端}")

    # manifest：整批資料的新鮮度
    for gid, 檔案們 in 快取.items():
        raw = 檔案們.get(清單模組.MANIFEST檔名)
        if not raw:
            continue
        try:
            m = json.loads(raw)
            print(f"\n  Gist {gid} 最後同步：{m.get('同步時間')}（{m.get('來源主機')}）")
        except (json.JSONDecodeError, ValueError):
            pass
    print()


# ══════════════════════════════════════════════════
# 建立 Gist（第一次）
# ══════════════════════════════════════════════════

def 建立新Gist(filename: str, content: str, public: bool = False) -> str:
    """建立單檔 Gist，回傳 ID（舊介面，保留給既有腳本呼叫）"""
    return 建立資料Gist({filename: content}, public=public,
                        描述=f"LIS {filename}（自動同步）")


def 建立資料Gist(檔案: dict, public: bool = False, 描述: str = "") -> str:
    if not GH_TOKEN:
        print("❌ 未設 GITHUB_TOKEN")
        return ""
    payload = {
        "description": 描述 or "LIS 投資系統資料（本機排程自動同步，請勿手動編輯）",
        "public": public,
        "files": {k: {"content": v} for k, v in 檔案.items()},
    }
    r = _請求("POST", f"{API_BASE}/gists", headers=_headers(), json=payload)
    if r is not None and r.status_code == 201:
        return r.json()["id"]
    碼 = r.status_code if r is not None else "無回應"
    內文 = r.text[:200] if r is not None else ""
    print(f"❌ 建立失敗（{碼}）：{內文}")
    return ""


def 初始化() -> int:
    """建一個 Secret Gist 放全部資料檔，印出要填進 .env / Streamlit Secrets 的值"""
    if DATA_GIST:
        print(f"ℹ️ LIS_DATA_GIST_ID 已經有值（{DATA_GIST}），不重複建立。")
        print("   要重建的話，先把 .env 裡那行刪掉再跑一次 --init。")
        return 0

    檔案 = {}
    for 項 in 清單模組.清單:
        內容, 狀態 = 讀取本機(項)
        if 內容 is None:
            print(f"  ─ {項.key:<19} 跳過（{狀態}）")
            continue
        檔案[項.gist檔名] = 內容
        print(f"  ✓ {項.key:<19} 放進去")

    if not 檔案:
        print("❌ 一個本機資料檔都找不到 — 確認是在 D:\\LIS股票投資系統\\程式碼\\ 底下跑")
        return 1

    # Gist 需要至少一個檔；順便把 manifest 一起建起來
    檔案[清單模組.MANIFEST檔名] = json.dumps(
        {"同步時間": datetime.now().astimezone().isoformat(timespec="seconds"),
         "來源主機": platform.node() or "未知",
         "檔案": {}},
        ensure_ascii=False, indent=2)

    gid = 建立資料Gist(檔案)
    if not gid:
        return 1

    print(f"\n✅ Secret Gist 建好了：https://gist.github.com/{gid}\n")
    print("① 填進 API/.env：")
    print(f"   LIS_DATA_GIST_ID={gid}\n")
    print("② 填進 Streamlit Cloud → Settings → Secrets：")
    print(f'   LIS_DATA_GIST_ID = "{gid}"\n')
    print("③ 之後每次買賣完：python sync_to_gist.py")
    return 0


# ══════════════════════════════════════════════════
# 舊介面（既有腳本還在用，維持行為）
# ══════════════════════════════════════════════════

def 更新Gist(gist_id: str, filename: str, content: str) -> bool:
    """PATCH 一個 Gist 的某個檔案（舊介面）"""
    if not GH_TOKEN:
        print("❌ 未設 GITHUB_TOKEN")
        return False
    if not gist_id:
        print(f"❌ 未設 Gist ID（{filename}）")
        return False
    r = _請求("PATCH", f"{API_BASE}/gists/{gist_id}", headers=_headers(),
              json={"files": {filename: {"content": content}}})
    if r is not None and r.status_code == 200:
        g = r.json()
        print(f"✅ 已更新 Gist {gist_id}/{filename}")
        print(f"   URL: {g['html_url']}")
        檔 = (g.get("files") or {}).get(filename) or {}
        if 檔.get("raw_url"):
            print(f"   Raw: {檔['raw_url']}")
        return True
    碼 = r.status_code if r is not None else "無回應"
    內文 = r.text[:200] if r is not None else ""
    print(f"❌ Gist 更新失敗（{碼}）：{內文}")
    return False


def _單項(key: str, 靜音: bool = False) -> bool:
    項 = 清單模組.取項目(key)
    結果 = 同步([項], 靜音=靜音)
    return not (結果["失敗"] or 結果["缺檔"])


def 同步portfolio() -> bool:
    return _單項("portfolio")


def 同步sylvie() -> bool:
    return _單項("sylvie")


def 自動同步(silent: bool = True) -> bool:
    """
    給推播流程呼叫的 helper — 同步「核心」那組，失敗也絕不能把推播流程打斷。
    """
    try:
        結果 = 同步(清單模組.核心項目(), 靜音=silent)
        if 結果["失敗"] and not silent:
            for k, 原因 in 結果["失敗"]:
                print(f"⚠️ {k}: {原因}")
        return not 結果["失敗"]   # 缺檔不算失敗
    except Exception as e:
        if not silent:
            print(f"⚠️ auto sync 失敗（不影響推播）：{e}")
        return False


# ══════════════════════════════════════════════════
# CLI
# ══════════════════════════════════════════════════

def _選項目(args: list[str]):
    """回傳 (項目, 有沒有明講, 錯誤訊息)"""
    if "--all" in args:
        return 清單模組.清單, True, None

    for i, a in enumerate(args):
        if a != "--only" and not a.startswith("--only="):
            continue
        值 = a.split("=", 1)[1] if "=" in a else (
            args[i + 1] if i + 1 < len(args) else "")
        項目, 壞的 = 清單模組.解析keys(值)
        if 壞的:
            return None, True, f"不認識的項目：{', '.join(壞的)}"
        if not 項目:
            return None, True, "--only 後面要接項目名，例如 --only portfolio,win_rate"
        return 項目, True, None

    if "--sylvie" in args:   # 舊指令
        return [清單模組.取項目("sylvie")], True, None

    return 清單模組.核心項目(), False, None


def main(args: list[str]) -> int:
    if "--help" in args or "-h" in args:
        print(__doc__)
        print("可同步的項目：")
        for 項 in 清單模組.清單:
            print(f"  {項.key:<19} [{項.群組}] {項.說明}")
        return 0

    if "--init" in args:
        return 初始化()

    項目, 有明講, 錯 = _選項目(args)
    if 錯:
        print(f"❌ {錯}\n   看有哪些項目：python sync_to_gist.py --help")
        return 2

    if "--status" in args:
        # 沒指定就全部列 —— 看狀態的時候你想看到的是整體，不是預設那組
        看狀態(項目 if 有明講 else 清單模組.清單)
        return 0

    dry = "--dry-run" in args
    print(f"☁️ 同步 {len(項目)} 個項目{'（dry-run）' if dry else ''}：")
    結果 = 同步(項目, dry_run=dry)

    print(f"\n📊 推送 {len(結果['推送'])} ／ 沒變 {len(結果['略過'])} "
          f"／ 本機沒有 {len(結果['缺檔'])} ／ 失敗 {len(結果['失敗'])}")
    if 結果["缺檔"]:
        print(f"   ─ 本機還沒有：{', '.join(結果['缺檔'])}")
    for k, 原因 in 結果["失敗"]:
        print(f"   ❌ {k}: {原因}")

    # 有明講要推哪些（--all / --only）卻缺檔，才當成問題回非零
    return 0 if not (結果["失敗"] or (有明講 and 結果["缺檔"])) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
