# -*- coding: utf-8 -*-
"""
LIS 本機 ↔ 雲端資料同步清單（單一事實來源）

推送端：sync_to_gist.py      本機 D:\\LIS股票投資系統\\ → Secret Gist
拉取端：streamlit_app.py     Secret Gist → Streamlit Cloud

兩端都 import 這份清單，所以要讓一個新資料檔上雲，只要在下面 `清單` 加一列。

為什麼用 Gist 而不是 repo：
  這些檔案是持股／損益／訊號歷史，.gitignore 已經把它們擋在 repo 外，
  Secret Gist 有隨機 hash URL，是「不進版控但雲端讀得到」最省事的中繼站。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, NamedTuple

# Gist 內用來記「這批資料是什麼時候、從哪台機器推的」
MANIFEST檔名 = "_lis_manifest.json"

# GitHub Gist API 單檔超過 1 MB 會被截斷（truncated），留 buffer 提早擋下
單檔上限 = 900_000


class 同步項目(NamedTuple):
    key: str              # CLI 用的短名（--only portfolio,positional）
    相對路徑: tuple        # 相對「專案根」的路徑片段
    gist檔名: str          # Gist 沒有目錄，一律攤平成單一檔名
    群組: str              # 核心 = 每次推播後自動同步；延伸 = --all 才同步
    說明: str
    雲端預設: Any = None   # 雲端抓不到時寫入的 placeholder；None = 不建（模組自己容錯）
    舊環境變數: str = ""   # 相容舊版「一個檔一個 Gist」的 GIST_ID_xxx


清單: list[同步項目] = [
    # ─── 核心：dashboard 沒有就等於空白，每次推播都跟著同步 ───
    同步項目(
        "portfolio", ("API", "portfolio.json"), "portfolio.json", "核心",
        "持股／現金水位／待成交單",
        雲端預設=None,               # 缺這個 dashboard 本來就沒東西可看，不假造
        舊環境變數="GIST_ID_PORTFOLIO",
    ),
    同步項目(
        "watchlist", ("API", "watchlist.json"), "watchlist.json", "核心",
        "觀察清單（分區）",
        雲端預設={"regions": [], "_說明": "雲端 placeholder — 本機尚未同步"},
    ),
    同步項目(
        "positional", ("數據", "positional_state.json"), "positional_state.json", "核心",
        "波段訊號分數／細節（本機排程每天算）",
        雲端預設={"scores": {}, "details": {}, "_說明": "雲端 placeholder — 本機尚未同步"},
    ),
    同步項目(
        "sylvie", ("數據", "sylvie_portfolio.json"), "sylvie_portfolio.json", "核心",
        "Sylvie 對帳持股",
        雲端預設={"持股": [], "已實現": [], "_說明": "雲端 placeholder — 本機尚未同步"},
        舊環境變數="GIST_ID_SYLVIE",
    ),

    # ─── 延伸：有更好，缺了模組會自己 fallback ───
    同步項目(
        "sylvie_snapshot", ("數據", "sylvie_snapshot.json"), "sylvie_snapshot.json", "延伸",
        "Sylvie 快照（對帳前一版）",
        雲端預設={"持股": [], "已實現": []},
    ),
    同步項目(
        "win_rate", ("數據", "win_rate_db.json"), "win_rate_db.json", "延伸",
        "各標的歷史勝率庫",
        雲端預設={"標的": {}, "_說明": "雲端 placeholder — 本機尚未同步"},
    ),
    同步項目(
        "fg_history", ("數據", "cache", "fg_history.json"), "fg_history.json", "延伸",
        "恐慌貪婪指數歷史",
        雲端預設=[],
    ),
    同步項目(
        "peak_tracker", ("數據", "peak_tracker.json"), "peak_tracker.json", "延伸",
        "各標的日／週高點追蹤（移動停利用）",
    ),
    同步項目(
        "signal_entry_dates", ("數據", "signal_entry_dates.json"), "signal_entry_dates.json", "延伸",
        "訊號最初進入價值區的日期",
    ),
    同步項目(
        "external_signal", ("數據", "external_signal_history.json"), "external_signal_history.json", "延伸",
        "外部訊號來源準確度累積",
    ),
    同步項目(
        "market_universe", ("API", "market_universe.json"), "market_universe.json", "延伸",
        "掃描候選池（約 200 檔）",
    ),
]

_依key = {項.key: 項 for 項 in 清單}
_依gist檔名 = {項.gist檔名: 項 for 項 in 清單}


def 取項目(key: str) -> 同步項目 | None:
    return _依key.get(key)


def 依gist檔名(檔名: str) -> 同步項目 | None:
    return _依gist檔名.get(檔名)


def 核心項目() -> list[同步項目]:
    return [項 for 項 in 清單 if 項.群組 == "核心"]


def 解析keys(keys: str) -> tuple[list[同步項目], list[str]]:
    """把 "portfolio,positional" 解析成項目清單；回傳 (項目, 不認識的 key)"""
    要的, 不認識 = [], []
    for raw in keys.split(","):
        k = raw.strip()
        if not k:
            continue
        項 = _依key.get(k)
        (要的.append(項) if 項 else 不認識.append(k))
    return 要的, 不認識


def 本機路徑(項: 同步項目, 專案根: Path) -> Path:
    return 專案根.joinpath(*項.相對路徑)


def 內容雜湊(content: str) -> str:
    """比對「有沒有真的變」用，避免每次推播都在 Gist 生一版沒差別的 revision"""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


def 正規化json(content: str) -> str:
    """
    解析後再 dump，讓雜湊不受縮排／key 順序／換行影響。
    解析不了就原樣回傳（呼叫端會另外報錯）。
    """
    try:
        return json.dumps(json.loads(content), ensure_ascii=False,
                          sort_keys=True, separators=(",", ":"))
    except (json.JSONDecodeError, ValueError):
        return content
