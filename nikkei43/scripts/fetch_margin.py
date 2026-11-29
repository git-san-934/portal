"""信用評価損益率(買い方・二市場)を東証(JPX)の公表データから計算し、../data/margin.json に書く。

GitHub Actions(.github/workflows/update-nikkei43.yml)から、基準価額の取得のあとに実行される。

計算式(日経新聞などが毎週出している「信用評価損益率」と同じ):
  買い残の時価の単価 = (貸借取引の融資残高の金額 + 自己融資の金額) ÷ (同じ2つの株数)   … JPXの注記で「時価換算値」
  買い残の買値の単価 = 信用取引残高合計の買残高の金額 ÷ 株数                     … JPXの注記で「約定代金」
  評価損益率 = 時価の単価 ÷ 買値の単価 − 1
(融資+自己融資+社内対当 = 買残高の株数 なので、社内対当の分は同じ平均株価とみなしている)
2026-11-20 は −22.88%、2026-10-02 は −5.77%(各社の公表値 −22.88%、−5.56%)。

取得元(すべて JPX「信用取引残高等」https://www.jpx.co.jp/markets/statistics-equities/margin/ ):
  1. 05.html の「信用取引現在高 過去推移表」(*_mtsk.xls)— 2002年8月〜(毎月更新)
  2. 05.html の「信用取引現在高」(.xlsx)— 直近の数週分
  3. 04.html の週次「信用取引現在高」(*_mtcurrent.xlsx)— 直近の数週分(毎週第2〜3営業日に公表)
同じ週が複数あれば新しい取得元の値を使う。

あわせて、評価損益率が −20% 以下になった時期ごとに、そのあとの4.3ブル(2017-12-19 より前は
日経平均×4.3の仮の値、optimize.py と同じ作り方)の動きを計算して入れておく。

`--check` を付けると取得と検証だけ行い、margin.json は書き換えない(PR での確認用)。
xlrd と openpyxl が必要(pip install xlrd openpyxl)。
"""

import io
import json
import re
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import openpyxl
import xlrd

BASE = "https://www.jpx.co.jp"
PAGES = [f"{BASE}/markets/statistics-equities/margin/05.html", f"{BASE}/markets/statistics-equities/margin/04.html"]
UA = "Mozilla/5.0 (compatible; portal-nikkei43/1.0)"
DATA = Path(__file__).resolve().parent.parent / "data"
OUT_PATH = DATA / "margin.json"
NAV_PATH = DATA / "nav.json"
NK_PATH = DATA / "nikkei_1996-2017.json"
DRIFT = 0.0339 / 245  # optimize.py と同じ(日経平均×4.3 に足す年3.39%)
JST = timezone(timedelta(hours=9))
RETRIES = 3
BOTTOM = -0.20  # 「底のめやす」とされる水準
EP_GAP = 8  # この週数以内に −20% 以下へ戻ったら同じ時期とみなす
# 既存データと同じ週の値がこれ以上ずれたら取得元の誤りとみなす(%ポイント)
MATCH_TOLERANCE = 0.003


def http_get(url: str) -> bytes:
    last = None
    for attempt in range(1, RETRIES + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"  取得失敗 ({attempt}/{RETRIES}): {e}", file=sys.stderr)
            time.sleep(3 * attempt)
    raise RuntimeError(f"{url} を取得できませんでした: {last}")


def num(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.replace(",", "").strip()
        if re.fullmatch(r"-?\d+(\.\d+)?", s):
            return float(s)
    return None


def ratio(buy_sh, buy_val, mkt):
    """mkt は (株数, 時価の金額) の組のリスト。どれかが欠けていたら None"""
    sh = sum(m[0] or 0 for m in mkt)
    val = sum(m[1] or 0 for m in mkt)
    if not buy_sh or not buy_val or not sh or not val or any(None in m for m in mkt):
        return None
    return (val / sh) / (buy_val / buy_sh) - 1


def parse_mtsk(raw: bytes) -> dict:
    """過去推移表(xls)。列: 日付, 委託売(株,金), 委託買, 自己売, 自己買, 合計売, 合計買(11,12), 社内対当,
    貸借の貸株(14,15), 融資(16,17), 自己貸株(18,19), 自己融資(20,21)"""
    out = {}
    book = xlrd.open_workbook(file_contents=raw)
    sh = book.sheet_by_index(0)
    for r in range(sh.nrows):
        row = sh.row_values(r)
        if len(row) < 22 or not isinstance(row[0], float) or row[0] < 30000:
            continue
        d = xlrd.xldate_as_datetime(row[0], book.datemode).date()
        v = ratio(num(row[11]), num(row[12]), [(num(row[16]), num(row[17])), (num(row[20]), num(row[21]))])
        if v is not None:
            out[d.isoformat()] = v
    return out


def parse_current_monthly(raw: bytes) -> dict:
    """05.html の「信用取引現在高」(xlsx)。列: 日付, 制度自己売買(1-4), 制度委託(5-8), 一般委託(9-12),
    合計売(13,14), 合計買(15,16), 社内対当(17), 貸株(18,19), 融資(20,21), 自己貸株(22,23), 自己融資(24,25)"""
    out = {}
    ws = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True).worksheets[0]
    for row in ws.iter_rows(values_only=True):
        if len(row) < 26 or not isinstance(row[0], datetime):
            continue
        v = ratio(num(row[15]), num(row[16]), [(num(row[20]), num(row[21])), (num(row[24]), num(row[25]))])
        if v is not None:
            out[row[0].date().isoformat()] = v
    return out


def parse_weekly(raw: bytes) -> dict:
    """04.html の週次(xlsx)。行の見出しで探す。二市場の列は 買残高・融資残高 の欄"""
    ws = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True).worksheets[0]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    day = next((c for r in rows for c in r if isinstance(c, datetime)), None)
    if day is None:
        return {}
    label = None
    vals = {}
    for r in rows:
        head = next((str(c) for c in r[:3] if isinstance(c, str) and c.strip()), "")
        if "信用取引残高合計" in head:
            label = "total"
        elif "貸借取引残高" in head:
            label = "jsf"
        elif "自己貸株" in head:
            label = "own"
        elif "社内対当" in head or "制度" in head or "一般" in head:
            label = None
        kind = "sh" if any(isinstance(c, str) and "株数" in c for c in r) else "val" if any(isinstance(c, str) and "金額" in c for c in r) else None
        if label and kind:
            ns = [num(c) for c in r if num(c) is not None]
            if len(ns) >= 3:
                vals[(label, kind)] = ns[2]  # 二市場: 売, 前週比, 買, … の3つ目
    try:
        v = ratio(vals[("total", "sh")], vals[("total", "val")], [(vals[("jsf", "sh")], vals[("jsf", "val")]), (vals[("own", "sh")], vals[("own", "val")])])
    except KeyError:
        return {}
    return {day.date().isoformat(): v} if v is not None else {}


def links(page: str) -> list:
    html = http_get(page).decode("utf-8", "replace")
    return [BASE + h if h.startswith("/") else h for h in re.findall(r'href="([^"]+\.(?:xls|xlsx))"', html)]


def fetch_all() -> dict:
    hist, monthly, weekly = {}, {}, {}
    l05 = links(PAGES[0])
    mtsk = [u for u in l05 if u.endswith("_mtsk.xls")]
    if not mtsk:
        raise RuntimeError("過去推移表(_mtsk.xls)のリンクが見つかりません")
    hist = parse_mtsk(http_get(mtsk[0]))
    print(f"過去推移表: {len(hist)}週 ({min(hist)}〜{max(hist)})")
    for u in [u for u in l05 if u.endswith(".xlsx")]:
        try:
            monthly.update(parse_current_monthly(http_get(u)))
        except Exception as e:  # noqa: BLE001
            print(f"  {u} を読めませんでした: {e}", file=sys.stderr)
    print(f"信用取引現在高(月次): {len(monthly)}週")
    for u in [u for u in links(PAGES[1]) if u.endswith("_mtcurrent.xlsx")]:
        try:
            weekly.update(parse_weekly(http_get(u)))
        except Exception as e:  # noqa: BLE001
            print(f"  {u} を読めませんでした: {e}", file=sys.stderr)
    print(f"週次: {len(weekly)}週 {sorted(weekly)[-3:]}")
    merged = {**hist, **monthly, **weekly}
    # 取得元どうしで重なる週は値がほぼ同じはず
    for d, v in weekly.items():
        if d in monthly and abs(monthly[d] - v) > MATCH_TOLERANCE:
            raise RuntimeError(f"{d}: 週次 {v:.4f} と月次 {monthly[d]:.4f} が食い違います")
    return merged


def synthetic_43():
    """optimize.py の load() と同じ。2017-12-19 より前は日経平均×4.3の仮の値"""
    J = json.loads(NAV_PATH.read_text())
    K = json.loads(NK_PATH.read_text())
    nd, nv = J["dates"], [float(x) for x in J["nav"]]
    kd, kc = K["dates"], K["close"]
    k = kd.index(nd[0])
    syn = [0.0] * (k + 1)
    syn[k] = nv[0]
    for j in range(k, 0, -1):
        syn[j - 1] = syn[j] / (1 + 4.3 * (kc[j] / kc[j - 1] - 1) + DRIFT)
    return kd[:k] + nd, syn[:k] + nv, nd[0]


def episodes(dates: list, vals: list) -> list:
    sd, sv, real_start = synthetic_43()

    def idx_on_or_after(d):
        lo, hi = 0, len(sd)
        while lo < hi:
            m = (lo + hi) // 2
            if sd[m] < d:
                lo = m + 1
            else:
                hi = m
        return lo if lo < len(sd) else None

    eps, cur = [], None
    for i, v in enumerate(vals):
        if v is None or v > BOTTOM:
            continue
        if cur and i - cur["end"] <= EP_GAP:
            cur["end"] = i
        else:
            cur = {"start": i, "end": i}
            eps.append(cur)
    out = []
    for ep in eps:
        b = min(range(ep["start"], ep["end"] + 1), key=lambda i: vals[i])
        row = {
            "first": dates[ep["start"]],
            "first_ratio": round(vals[ep["start"]], 4),
            "bottom": dates[b],
            "bottom_ratio": round(vals[b], 4),
            "weeks": ep["end"] - ep["start"] + 1,
            "ongoing": ep["end"] >= len(vals) - 1,
        }
        # 初めて −20% 以下になった週(申込日の金曜。公表は翌週)の次の営業日に買ったとして、そのあとの4.3ブル
        j = idx_on_or_after((date.fromisoformat(dates[ep["start"]]) + timedelta(days=3)).isoformat())
        if j is not None:
            p = sv[j]
            row["buy_date"] = sd[j]
            row["synthetic"] = sd[j] < real_start
            for key, k in (("m3", 63), ("y1", 245)):
                row[key] = round(sv[j + k] / p - 1, 4) if j + k < len(sv) else None
            low = min(sv[j : min(len(sv), j + 246)])
            row["low1y"] = round(low / p - 1, 4)
            row["low1y_partial"] = j + 245 >= len(sv)
        out.append(row)
    return out


def weekly_43(dates: list) -> dict:
    """チャートで並べて見るための、各週(金曜)時点の4.3ブル。2017-12-19 より前は仮の値"""
    sd, sv, real_start = synthetic_43()
    out, j = [], 0
    for d in dates:
        while j + 1 < len(sd) and sd[j + 1] <= d:
            j += 1
        out.append(round(sv[j], 2) if sd[j] <= d else None)
    return {"nav43": out, "nav43_real_start": real_start}


def main() -> int:
    check_only = "--check" in sys.argv
    merged = fetch_all()
    dates = sorted(merged)
    vals = [merged[d] for d in dates]
    if len(dates) < 1000:
        print(f"週の数が少なすぎます({len(dates)})", file=sys.stderr)
        return 1
    bad = [(d, v) for d, v in zip(dates, vals) if not -0.6 < v < 0.3]
    if bad:
        print(f"ありえない値があります: {bad[:5]}", file=sys.stderr)
        return 1
    old = json.loads(OUT_PATH.read_text()) if OUT_PATH.exists() else None
    if old:
        prev = dict(zip(old["dates"], old["ratio"]))
        diff = [d for d in dates if d in prev and abs(prev[d] - round(merged[d], 4)) > MATCH_TOLERANCE]
        if len(diff) > 3:
            print(f"既存データと食い違う週があります: {diff[:5]}", file=sys.stderr)
            return 1
        lost = [d for d in old["dates"] if d not in merged]
        if lost:
            print(f"既存データにあって今回取れなかった週は残します: {lost[:5]}…")
            for d in lost:
                merged[d] = prev[d]
            dates = sorted(merged)
            vals = [merged[d] for d in dates]
    print(f"最新: {dates[-1]} {vals[-1] * 100:.2f}%  ({len(dates)}週)")
    data = {
        "name": "信用評価損益率(買い方・東京名古屋二市場)",
        "source": "日本取引所グループ「信用取引残高等」から計算(買い残の時価 ÷ 約定代金 − 1)",
        "dates": dates,
        "ratio": [round(v, 4) for v in vals],
        "episodes": episodes(dates, vals),
    }
    data.update(weekly_43(dates))
    if check_only:
        print("確認のみ(margin.json は書き換えません)")
        for e in data["episodes"][-4:]:
            print(e)
        return 0
    if old and {k: old.get(k) for k in data} == data:
        print("変更なし")
        return 0
    data["updated"] = datetime.now(JST).isoformat(timespec="seconds")
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"{OUT_PATH} を書きました")
    return 0


if __name__ == "__main__":
    sys.exit(main())
