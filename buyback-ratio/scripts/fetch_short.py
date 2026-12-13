"""49社チャート(growth.html)用に、東証の「空売り残高報告」(機関などが発行済株式の0.5%以上を空売りしているときの報告)を
銘柄ごとに集計し、../data/growth_short.json に書き出す。

取得元: https://www.jpx.co.jp/markets/public/short-selling/index.html(毎営業日17時ごろ、YYYYMMDD_Short_Positions.xls)
1つのファイルにはその日に出た報告だけが載る(残高割合が0.5%以上になったとき・0.1%以上動いたとき・0.5%未満に下がったとき)。
そこで報告を日付順に積み上げ、銘柄×空売りした機関(+委託者・ファンド)ごとに最新の報告を残す。
最新の割合が0.5%未満の機関は「解消」とみなして合計から外す。
ページには直近の数日分しか載らないので、取得を始める前から持ち続けている(動きのない)ポジションは載らない。

`--check` を付けると取得と集計だけ行い、ファイルは書き換えない。
"""

import io
import json
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import xlrd

BASE = Path(__file__).resolve().parent.parent / "data"
CODES_PATH = BASE / "growth_charts.json"
OUT_PATH = BASE / "growth_short.json"
JPX = "https://www.jpx.co.jp"
INDEX_URL = f"{JPX}/markets/public/short-selling/index.html"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; portal-buyback/1.0; +https://git-san-934.github.io/portal/)"}
JST = timezone(timedelta(hours=9))
CHECK = "--check" in sys.argv


def log(*a):
    print(*a, flush=True)


def get(url):
    last = None
    for attempt in range(1, 4):
        try:
            r = requests.get(url, headers=HEADERS, timeout=90)
            if r.status_code == 200:
                return r
            last = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            last = e
        time.sleep(3 * attempt)
    raise RuntimeError(f"{url}: {last}")


def norm(v):
    return unicodedata.normalize("NFKC", str(v)).replace(" ", "").replace("\n", "").strip()


def to_date(v, book):
    if isinstance(v, float) and v > 30000:
        y, m, d, *_ = xlrd.xldate_as_tuple(v, book.datemode)
        return f"{y:04d}-{m:02d}-{d:02d}"
    m = re.search(r"(\d{4})[/.\-年](\d{1,2})[/.\-月](\d{1,2})", norm(v))
    return f"{int(m[1]):04d}-{int(m[2]):02d}-{int(m[3]):02d}" if m else None


def to_num(v):
    if isinstance(v, (int, float)):
        return float(v)
    s = norm(v).replace(",", "").replace("%", "")
    try:
        return float(s)
    except ValueError:
        return None


def find_col(header, *keys, exclude=()):
    for i, h in enumerate(header):
        if all(k in h for k in keys) and not any(x in h for x in exclude):
            return i
    return None


def parse(content, want):
    """xls から報告の行 [{code, date, holder, ratio, shares}] を返す"""
    book = xlrd.open_workbook(file_contents=content)
    sh = book.sheet_by_index(0)
    rows = [sh.row_values(r) for r in range(sh.nrows)]
    # 見出しは2段のことがあるので、上の段とつなげて読む
    hi = next((i for i, r in enumerate(rows) if any("銘柄コード" in norm(c) for c in r)), None)
    if hi is None:
        log("---- 先頭の行(形式確認用) ----")
        for r in rows[:12]:
            log(r)
        raise RuntimeError("見出し(銘柄コード)が見つかりません")
    top = [norm(c) for c in rows[hi]]
    sub = [norm(c) for c in rows[hi + 1]] if hi + 1 < len(rows) else [""] * len(top)
    # 結合セルの上段を右へ伸ばす
    filled, cur = [], ""
    for c in top:
        cur = c or cur
        filled.append(cur)
    header = [f"{a}{b}" for a, b in zip(filled, sub)]
    c_code = find_col(header, "銘柄コード")
    c_date = find_col(header, "計算年月日", exclude=("直近", "前回"))
    c_ratio = find_col(header, "割合", exclude=("直近", "前回"))
    c_qty = find_col(header, "数量", exclude=("直近", "前回", "単位"))
    c_name = find_col(header, "氏名")
    c_cons = find_col(header, "委託者", "氏名") or find_col(header, "投資一任", "氏名")
    c_fund = find_col(header, "投資信託")
    if None in (c_code, c_date, c_ratio, c_qty, c_name):
        log("見出し:", header)
        raise RuntimeError("必要な列が見つかりません")
    data_start = hi + (2 if any(sub) else 1)
    out = []
    for r in rows[data_start:]:
        code = norm(r[c_code])[:4] if r[c_code] not in ("", None) else ""
        if isinstance(r[c_code], float):
            code = str(int(r[c_code]))[:4]
        if code not in want:
            continue
        holder = "／".join(x for x in (norm(r[c_name]), norm(r[c_cons]) if c_cons is not None else "", norm(r[c_fund]) if c_fund is not None else "") if x and x not in ("-", "－"))
        ratio = to_num(r[c_ratio])
        if ratio is not None and ratio < 0.2:  # 0.0123 のような小数で入っている場合
            ratio *= 100
        out.append({"code": code, "date": to_date(r[c_date], book), "holder": holder, "name": norm(r[c_name]),
                    "ratio": ratio, "shares": to_num(r[c_qty])})
    log(f"  見出し行 {hi + 1}: 銘柄コード={c_code} 計算日={c_date} 割合={c_ratio} 数量={c_qty} 氏名={c_name} 委託者={c_cons} / 対象銘柄の報告 {len(out)} 件")
    return out


def main():
    want = [r["c"] for r in json.loads(CODES_PATH.read_text(encoding="utf-8"))["rows"]]
    try:
        prev = json.loads(OUT_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prev = {"files": [], "reports": []}
    seen = set(prev.get("files", []))
    reports = {(x["code"], x["holder"], x["date"]): x for x in prev.get("reports", [])}

    html = get(INDEX_URL).text
    links = sorted(set(re.findall(r'href="([^"]*?(\d{8})_Short_Positions\.xls)"', html)), key=lambda x: x[1])
    if not links:
        log("空売り残高報告のファイルへのリンクが見つかりません")
        return 1
    read = 0
    for href, ymd in links:
        if ymd in seen:
            continue
        url = href if href.startswith("http") else JPX + href
        log(f"{ymd}: {url}")
        for x in parse(get(url).content, set(want)):
            reports[(x["code"], x["holder"], x["date"])] = x
        seen.add(ymd)
        read += 1
    log(f"新しく読んだファイル {read} 件")

    # 銘柄×機関ごとに最新の報告だけを残し、0.5%未満(解消)は外す
    latest = {}
    for x in sorted(reports.values(), key=lambda x: x["date"] or ""):
        latest[(x["code"], x["holder"])] = x
    stocks = {}
    for (code, _), x in latest.items():
        if x["ratio"] is None or x["ratio"] < 0.5 or not x["shares"]:
            continue
        stocks.setdefault(code, []).append({"name": x["name"], "holder": x["holder"], "date": x["date"],
                                            "ratio": round(x["ratio"], 2), "shares": int(x["shares"])})
    summary = {}
    for code, lst in stocks.items():
        lst.sort(key=lambda e: -e["shares"])
        summary[code] = {"shares": sum(e["shares"] for e in lst), "ratio": round(sum(e["ratio"] for e in lst), 2),
                         "count": len(lst), "last": max(e["date"] or "" for e in lst), "holders": lst}
    for code in want:
        s = summary.get(code)
        log(f"{code}: " + (f"{s['count']}機関 {s['shares']:,}株 {s['ratio']}%" if s else "報告なし"))

    out = {
        "generated_at": datetime.now(JST).strftime("%Y-%m-%dT%H:%M+09:00"),
        "source": "日本取引所グループ「空売り残高情報」(残高割合0.5%以上の報告)",
        "since": min(seen) if seen else None,
        "files": sorted(seen),
        "stocks": summary,
        "reports": sorted(reports.values(), key=lambda x: (x["code"], x["date"] or "", x["holder"])),
    }
    if CHECK:
        log("--check のため書き出しません")
        return 0
    OUT_PATH.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
