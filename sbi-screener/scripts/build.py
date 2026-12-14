"""SBI証券のスクリーナーで書き出した CSV を、ポータルの全アプリで使える JSON に変換する。

使い方:
  python sbi-screener/scripts/build.py                 # inbox/ に置かれた CSV をすべて処理して inbox から消す
  python sbi-screener/scripts/build.py 取り込むCSV [--date 2026-12-14] [--keep]

出力(sbi-screener/data/):
  latest.json            いちばん新しい日のデータ(アプリはふつうこれを読む)
  latest.csv             その元の CSV(UTF-8。Excel などでそのまま開ける)
  history/YYYY-MM-DD.json  日ごとのデータ(同じ日に2回入れたら後のほうで上書き)
  index.json             history にある日付の一覧

データの日付は次の順に決める:
  1. --date の指定
  2. ファイル名の中の日付(2026-12-14 / 20261214 など)
  3. ファイルがコミットされた時刻(日本時間)。9:00 より前なら前の平日(前日の終値のデータとみなす)
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "inbox"
DATA = ROOT / "data"
HIST = DATA / "history"
JST = dt.timezone(dt.timedelta(hours=9))

# CSV の見出し → JSON のキー。見出しは SBI 側で少し変わっても拾えるよう、先頭一致で探す。
# 新しい列を書き出すようにしたら、ここに1行足せば JSON にも入る(足していない列も extra に入る)。
COLUMNS = [
    ("コード", "code", "str"),
    ("銘柄名", "name", "str"),
    ("市場", "market", "str"),
    ("現在値", "price", "num"),
    ("前日比", "chg", "chg"),  # "+35.0(+0.76%)" → chg と chg_pct に分ける
    ("PER", "per", "num"),
    ("PBR", "pbr", "num"),
    ("BPS", "bps", "num"),
    ("EPS", "eps", "num"),
    ("日中売買代金", "value", "num"),  # 千円
    ("平均売買代金", "value_avg", "num"),  # 千円
    ("信用残(買)", "margin_buy", "num"),  # 株
    ("信用残(売)", "margin_sell", "num"),  # 株
    ("決算月", "fy_month", "num"),
    # よく使いそうな追加候補(SBI で列を足したらそのまま入る)
    ("時価総額", "mcap", "num"),
    ("配当利回り", "div_yield", "num"),
    ("ROE", "roe", "num"),
    ("出来高", "volume", "num"),
    ("自己資本比率", "equity_ratio", "num"),
    ("業種", "sector", "str"),
    ("信用倍率", "margin_ratio", "num"),
]
SKIP = ("株価(円)",)  # 現在値と同じ値なので捨てる

FIELDS_JA = {
    "code": "銘柄コード", "name": "銘柄名", "market": "市場(東P/東S/東G など)",
    "price": "現在値(円)", "chg": "前日比(円)", "chg_pct": "前日比(%)",
    "per": "PER(倍)", "pbr": "PBR(倍)", "bps": "BPS(円)", "eps": "EPS(円)",
    "value": "日中売買代金(千円)", "value_avg": "平均売買代金(千円)",
    "margin_buy": "信用買い残(株)", "margin_sell": "信用売り残(株)",
    "margin_ratio": "信用倍率(買い残÷売り残)", "fy_month": "決算月",
    "roe": "ROE(%)。列が無いときは EPS÷BPS で計算",
    "earn_yield": "益利回り(%)= EPS÷株価",
    "mcap": "時価総額", "div_yield": "配当利回り(%)", "volume": "出来高(株)",
    "equity_ratio": "自己資本比率(%)", "sector": "業種",
}

NUM_RE = re.compile(r"[+\-]?\d+(?:\.\d+)?")


def num(s: str):
    s = (s or "").replace(",", "").replace("%", "").replace("倍", "").strip()
    if s in ("", "-", "--", "－", "―", "N/A"):
        return None
    m = NUM_RE.fullmatch(s) or NUM_RE.search(s)
    if not m:
        return None
    v = float(m.group())
    return int(v) if v.is_integer() and "." not in m.group() else v


def parse_chg(s: str):
    m = re.match(r"\s*([+\-]?[\d,.]+)\s*\(\s*([+\-]?[\d,.]+)\s*%\s*\)", s or "")
    if not m:
        return None, None
    return num(m.group(1)), num(m.group(2))


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise SystemExit(f"{path.name}: 文字コードが読めません(UTF-8 か Shift_JIS で保存してください)")


def convert(text: str) -> tuple[list[dict], list[str]]:
    rows = list(csv.reader(io.StringIO(text)))
    head_i = next((i for i, r in enumerate(rows) if r and r[0].strip().strip('"') == "コード"), None)
    if head_i is None:
        raise SystemExit("見出し行(「コード」で始まる行)が見つかりません")
    header = [h.strip() for h in rows[head_i]]
    mapping: list[tuple[int, str, str] | None] = []
    used = set()
    for h in header:
        hit = None
        if not h.startswith(SKIP):
            for ja, key, kind in COLUMNS:
                if h.startswith(ja) and key not in used:
                    hit = (key, kind)
                    used.add(key)
                    break
        mapping.append(hit)
    if "code" not in used:
        raise SystemExit("コードの列がありません")
    out = []
    for r in rows[head_i + 1:]:
        if not r or not r[0].strip():
            continue
        d: dict = {}
        extra = {}
        for i, cell in enumerate(r):
            if i >= len(header):
                break
            m = mapping[i]
            if m is None:
                if not header[i].startswith(SKIP) and cell.strip():
                    extra[header[i]] = cell.strip()
                continue
            key, kind = m
            if kind == "str":
                d[key] = cell.strip().replace("　", " ")
            elif kind == "chg":
                d["chg"], d["chg_pct"] = parse_chg(cell)
            else:
                d[key] = num(cell)
        # 計算で出せるもの
        eps, bps, price = d.get("eps"), d.get("bps"), d.get("price")
        if d.get("roe") is None and eps is not None and bps:
            d["roe"] = round(eps / bps * 100, 2)
        if eps is not None and price:
            d["earn_yield"] = round(eps / price * 100, 2)
        if d.get("margin_ratio") is None and d.get("margin_buy") is not None and d.get("margin_sell"):
            d["margin_ratio"] = round(d["margin_buy"] / d["margin_sell"], 2)
        if extra:
            d["extra"] = extra
        out.append(d)
    unknown = [h for h, m in zip(header, mapping) if m is None and not h.startswith(SKIP)]
    return out, unknown


def date_from_name(name: str) -> str | None:
    m = re.search(r"(20\d\d)[-_.]?(\d\d)[-_.]?(\d\d)", name)
    if not m:
        return None
    try:
        return dt.date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError:
        return None


def commit_time(path: Path) -> dt.datetime:
    try:
        s = subprocess.run(["git", "log", "-1", "--format=%cI", "--", str(path)],
                           capture_output=True, text=True, check=True).stdout.strip()
        if s:
            return dt.datetime.fromisoformat(s).astimezone(JST)
    except Exception:
        pass
    return dt.datetime.now(JST)


def prev_weekday(d: dt.date) -> dt.date:
    d -= dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def build(path: Path, date: str | None, label: str | None = None) -> str:
    text = read_text(path)
    rows, unknown = convert(text)
    cols: list[str] = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    t = commit_time(path)
    if not date:
        date = date_from_name(path.name)
    if not date:
        d = t.date()
        if t.hour < 9:  # 寄り付き前に入れたものは前の平日の終値とみなす
            d = prev_weekday(d)
        while d.weekday() >= 5:  # 土日に入れたものは金曜のデータ
            d -= dt.timedelta(days=1)
        date = d.isoformat()
    doc = {
        "as_of": date,
        "uploaded_at": t.strftime("%Y-%m-%d %H:%M"),
        "source": "SBI証券 スクリーナー(手動で書き出したCSV)",
        "source_file": label or path.name,
        "count": len(rows),
        "fields": {k: FIELDS_JA.get(k, k) for k in cols},
        # 容量を減らすため列ごとの配列にしている。cols[i] が rows[n][i] の名前。
        # 読むときは sbi-screener.js の SbiScreener.load() を使うと {code:…, name:…} の形に戻る
        "cols": cols,
        "rows": [[r.get(k) for k in cols] for r in rows],
    }
    if unknown:
        doc["extra_columns"] = unknown
    HIST.mkdir(parents=True, exist_ok=True)
    body = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    (HIST / f"{date}.json").write_text(body + "\n", encoding="utf-8")
    dates = sorted(p.stem for p in HIST.glob("*.json"))
    if date == dates[-1]:  # 古い日付を後から入れたときは latest を書き換えない
        (DATA / "latest.json").write_text(body + "\n", encoding="utf-8")
        (DATA / "latest.csv").write_text(text.lstrip("﻿"), encoding="utf-8-sig")
    (DATA / "index.json").write_text(json.dumps(
        {"latest": dates[-1], "dates": dates}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{path.name}: {len(rows)} 銘柄 → {date}" + (f"(未登録の列: {', '.join(unknown)})" if unknown else ""))
    return date


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", nargs="*", type=Path)
    ap.add_argument("--date")
    ap.add_argument("--name", help="記録する元ファイル名")
    ap.add_argument("--keep", action="store_true", help="inbox のファイルを消さない")
    a = ap.parse_args()
    files = a.csv or sorted(p for p in INBOX.iterdir() if p.suffix.lower() in (".csv", ".txt"))
    if not files:
        print("取り込む CSV がありません")
        return
    done = []
    for f in files:
        done.append(build(f, a.date, a.name))
        if not a.keep and f.parent.resolve() == INBOX.resolve():
            f.unlink()
    Path("summary.txt").write_text(", ".join(sorted(set(done))), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
