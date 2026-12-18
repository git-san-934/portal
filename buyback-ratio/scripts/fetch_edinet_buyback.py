"""EDINET の「自己株券買付状況報告書」から、今年決議された自社株買いの枠と取得の進み具合を集める。

自社株買いの決議をした会社は、取得期間中は毎月この報告書(書類種別 220、訂正は 230)を出す義務がある。
中身は決議日・取得期間・上限の株数と総額、報告月末までの累計取得株数と金額、進捗率。

1. 書類一覧(documents.json)を今年の1月1日から1日ずつ見て、220/230 を data/edinet_docs.json に控える
2. まだ読んでいない報告書を取り出し(type=1 の zip の本文 HTML)、決議ごとの数字を
   data/edinet_buyback.json に書く。一度読んだ報告書は読み直さない
3. build_buyback.py がこれを使って「今期枠÷時価総額」を作る

GitHub Actions(.github/workflows/update-buyback-edinet.yml)から実行される。EDINET_API_KEY(環境変数)が必要。
TIME_LIMIT(秒)で打ち切り、途中までの結果を保存して次回に続きを取る。
PROBE=件数 を付けると、その件数だけ本文のテキストをログに出して終わる(読み方の確認用)。
PROBE_IDS="書類ID ..." を付けると、その報告書の本文と読んだ結果をログに出して終わる。
"""

import io
import json
import os
import re
import sys
import time
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from html import unescape
from pathlib import Path

import requests

EDINET_API = "https://api.edinet-fsa.go.jp/api/v2"
JST = timezone(timedelta(hours=9))
TIME_LIMIT = int(os.environ.get("TIME_LIMIT", 40 * 60))
WORKERS = 3
HEADERS = {"User-Agent": "portal-buyback-edinet"}
DATA = Path(__file__).resolve().parent.parent / "data"
DOCS_PATH = DATA / "edinet_docs.json"
OUT_PATH = DATA / "edinet_buyback.json"
REPORTS_PATH = DATA / "edinet_reports.json"  # 読んだ報告書ごとの結果(読み直さないための控え)
VERSION = 2  # 読み方の版。上げると全部読み直す
DOC_TYPES = ("220", "230")
START = time.monotonic()


def log(*a):
    print(*a, flush=True)


def out_of_time():
    return time.monotonic() - START > TIME_LIMIT


def get(url, params, want_zip=False):
    """EDINET は混み合うと HTTP 200 のまま zip ではなくエラーの JSON を返すことがある"""
    last = None
    for attempt in range(1, (6 if want_zip else 3) + 1):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=90)
            if r.status_code == 200:
                if not want_zip or r.content[:2] == b"PK":
                    return r
                last = f"zip ではない応答: {r.content[:150]!r}"
            else:
                last = f"HTTP {r.status_code}"
                if r.status_code in (400, 401, 403, 404):
                    break
        except requests.RequestException as e:
            last = e
        time.sleep((10 if want_zip else 3) * attempt)
    raise RuntimeError(f"{url}: {last}")


def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n", encoding="utf-8")


# ---------- 1. 書類一覧 ----------

def scan_documents(key, year):
    cache = load(DOCS_PATH, {"year": year, "scanned": [], "docs": {}})
    if cache.get("year") != year:
        cache = {"year": year, "scanned": [], "docs": {}}
    scanned = set(cache["scanned"])
    today = datetime.now(JST).date()
    first = date(year, 1, 1)
    days = [first + timedelta(days=i) for i in range((today - first).days + 1)]
    # 直近3日は出し直し・追加があるので毎回見る
    recent = {(today - timedelta(days=i)).isoformat() for i in range(3)}
    todo = sorted((d for d in days if d.weekday() < 5 and (d.isoformat() not in scanned or d.isoformat() in recent)), reverse=True)
    log(f"書類一覧: {len(todo)} 日分を確認します")

    def work(d):
        if out_of_time():
            return d, None
        try:
            return d, get(f"{EDINET_API}/documents.json", {"date": d.isoformat(), "type": 2, "Subscription-Key": key}).json()
        except Exception as e:  # noqa: BLE001
            log(f"  {d}: {e}")
            return d, None

    n_new = 0
    with ThreadPoolExecutor(WORKERS) as ex:
        for d, res in ex.map(work, todo):
            if res is None:
                continue
            if "results" not in res:
                log(f"  {d}: 一覧が空でした {str(res)[:150]}")
                continue
            for doc in res.get("results") or []:
                sec = (doc.get("secCode") or "").strip()
                if len(sec) != 5 or doc.get("docTypeCode") not in DOC_TYPES:
                    continue
                if doc.get("withdrawalStatus") not in (None, "0"):
                    continue
                entry = {
                    "id": doc["docID"], "t": doc["docTypeCode"], "sub": (doc.get("submitDateTime") or "")[:10],
                    "parent": doc.get("parentDocID"), "name": doc.get("filerName") or "",
                    "ps": doc.get("periodStart"), "pe": doc.get("periodEnd"), "xbrl": doc.get("xbrlFlag") == "1",
                }
                lst = cache["docs"].setdefault(sec[:4].upper(), [])
                if entry["id"] not in {x["id"] for x in lst}:
                    lst.append(entry)
                    n_new += 1
            scanned.add(d.isoformat())
    cache["scanned"] = sorted(scanned)
    for lst in cache["docs"].values():
        lst.sort(key=lambda x: (x["sub"], x["id"]))
    save(DOCS_PATH, cache)
    n_docs = sum(len(v) for v in cache["docs"].values())
    log(f"自己株券買付状況報告書: {len(cache['docs'])}社 {n_docs}件 (今回 {n_new}件 追加)")
    return cache


# ---------- 2. 報告書の本文 ----------

def cell_text(html):
    t = unescape(re.sub(r"<[^>]+>", " ", html))
    t = unicodedata.normalize("NFKC", t)
    return re.sub(r"[\s\u3000\xa0]+", " ", t).strip()


def html_to_text(html):
    """表は1行を「セル | セル」の1行にし、それ以外は段落ごとに改行したテキストにする"""
    html = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)

    def row(m):
        cells = [cell_text(c) for c in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]\s*>", m.group(0))]
        return "\n" + " | ".join(cells) + "\n"

    html = re.sub(r"(?is)<tr[^>]*>.*?</tr\s*>", row, html)
    html = re.sub(r"(?i)<br\s*/?>", " ", html)
    html = re.sub(r"(?i)</(p|div|h\d|li|table)\s*>", "\n", html)
    text = unescape(re.sub(r"<[^>]+>", " ", html))
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[ \t\u3000\xa0]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)
    return text.strip()


# ---------- 3. 本文から数字を読む ----------

DATE_RE = re.compile(r"(令和|平成)?\s*(\d{1,4}|元)\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
NUM_RE = re.compile(r"(?<![\d.,])(" + NUM + r"|[-‐―－−—])(?![\d年月日])")
RESOLUTION_RE = re.compile(r"(取締役会|株主総会)\s*[(（][^|]{0,120}?での決議状況")
PERIOD_RE = re.compile(r"取得期間\s*[:：]?\s*([^)）]*?)\s*[)）]")


def to_date(m):
    era, y, mo, d = m.groups()
    y = 1 if y == "元" else int(y)
    if era == "令和":
        y += 2018
    elif era == "平成":
        y += 1988
    try:
        return date(y, int(mo), int(d)).isoformat()
    except ValueError:
        return None


def dates_in(s):
    return [d for d in (to_date(m) for m in DATE_RE.finditer(s)) if d]


def numbers(s, n):
    """s の中の数字の最後の n 個(「-」は0)。日付や注記番号はよける。
    行の前のほうに空の欄や「-」があることがあるので、後ろから取る"""
    s = DATE_RE.sub(" ", s)
    s = re.sub(r"\d{1,2}月\d{1,2}日", " ", s)
    s = re.sub(r"\(上限\)|\(注\)\s*\d+|\(注\d*\)|注\d+", " ", s)
    out = []
    for m in NUM_RE.finditer(s):
        v = m.group(1)
        out.append(0.0 if not v[0].isdigit() else float(v.replace(",", "")))
    return out[-n:]


def after(label_re, s, n, stop=None, no_pct=False):
    m = re.search(label_re, s)
    if not m:
        return None
    rest = s[m.end():]
    if stop:
        k = re.search(stop, rest)
        if k:
            rest = rest[:k.start()]
    if no_pct and "%" in rest:
        return None  # 累計の欄に率を書いている
    v = numbers(rest, n)
    return v if len(v) == n else None


def parse_report(text):
    """自己株券買付状況報告書の本文から、決議ごとの枠と累計を読む"""
    flat = re.sub(r"\s*\n\s*", " ", text)
    flat = re.sub(r"\s*\|\s*", " | ", flat)
    corrected = "訂正前" in flat
    if corrected:
        # 訂正報告書は、訂正前・訂正後の抜き書きのあとに全文が付く。全文だけを読む
        k = flat.rfind("【取得状況】")
        flat = flat[k:] if k >= 0 else ""
    asof = None
    m = re.search(r"取締役会決議による取得の状況\W*(?:(令和|平成)\s*)?(\d{1,4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})", flat)
    if m:
        asof = to_date(m)
    start = flat.find("取締役会決議による取得の状況")
    e = re.compile(r"\d*\s*【(処理|保有)状況】").search(flat, max(start, 0))
    sec = flat[start:e.start() if e else None] if start >= 0 else ""
    ms = list(RESOLUTION_RE.finditer(sec))
    res = {}
    for i, m in enumerate(ms):
        chunk = sec[m.start():ms[i + 1].start() if i + 1 < len(ms) else None]
        body = chunk[m.end() - m.start():]
        rd = dates_in(m.group(0))
        # 決議の行は「決議状況 (取得期間 …) | 株数 | 総額」。期間は最初の区切りまで
        bar = body.find(" | ")
        if 0 <= bar < 400:
            pd = dates_in(body[:bar])
            cap_part = body[bar:]
        else:
            pm = PERIOD_RE.search(body[:200])
            pd = dates_in(pm.group(1)) if pm else []
            cap_part = body[pm.end():] if pm else body
        cap = numbers(re.split(r"報告月における|報告月末現在", cap_part)[0], 2)
        cum = after(r"報告月末現在の累[計積]取得自己株式", chunk, 2, stop=r"進捗", no_pct=True)
        prog = after(r"進捗状況\s*\(%\)", chunk, 2, stop=r"\(注|注\)|\d*【|取締役会\s*[(（]")
        r = {
            "kind": m.group(1), "rd": rd, "p0": pd[0] if pd else None, "p1": pd[1] if len(pd) > 1 else None,
            "ms": cap[0] if len(cap) == 2 and cap[0] else None, "my": cap[1] if len(cap) == 2 and cap[1] else None,
            "cs": cum[0] if cum else None, "cy": cum[1] if cum else None,
            "ps": prog[0] if prog else None, "py": prog[1] if prog else None,
        }
        if r["p1"] is None and r["p0"]:
            r["p1"] = r["p0"]  # 1日だけの取得(ToSTNeT-3など)
        if r["my"] is not None and r["ms"] is not None and r["my"] < r["ms"]:
            r["my"] = r["ms"] = None  # 総額が株数より小さいのは読み違い
        # 欄が「-」や読めないときは、ほかの欄から戻す
        if not r["my"] and r["cy"] and r["py"]:
            r["my"], r["est"] = round(r["cy"] / (r["py"] / 100)), True
        if not r["ms"] and r["cs"] and r["ps"]:
            r["ms"] = round(r["cs"] / (r["ps"] / 100))
        if not r["cy"] and r["my"] and r["py"]:
            r["cy"], r["est"] = round(r["my"] * r["py"] / 100), True
        if not r["cs"] and r["ms"] and r["ps"]:
            r["cs"] = round(r["ms"] * r["ps"] / 100)
        if not r["py"] and r["my"] and r["cy"] is not None:
            r["py"] = round(r["cy"] / r["my"] * 100, 2)
        if not rd:
            continue
        res[(r["kind"], min(rd))] = r  # 同じ決議が2回出たら後ろ(訂正後)を使う
    res = list(res.values())
    if corrected and any(x["cy"] is None for x in res):
        res = []  # 抜き書きだけの訂正報告書は使わず、元の報告書の数字を残す
    return {"asof": asof, "res": res}


def read_doc_text(key, doc_id):
    r = get(f"{EDINET_API}/documents/{doc_id}", {"type": 1, "Subscription-Key": key}, want_zip=True)
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = sorted(n for n in z.namelist() if "PublicDoc" in n and re.search(r"\.x?html?$", n, re.I) and "header" not in n.lower())
    parts = []
    for n in names:
        raw = z.read(n)
        for enc in ("utf-8", "cp932"):
            try:
                parts.append(raw.decode(enc))
                break
            except UnicodeDecodeError:
                continue
    return html_to_text("\n".join(parts))


def probe(key, docs, n):
    items = [(c, d) for c, lst in docs.items() for d in lst if d["t"] == "220"]
    items.sort(key=lambda x: x[1]["sub"], reverse=True)
    # いろいろな会社を見たいので、間をあけて選ぶ
    step = max(1, len(items) // n)
    for c, d in items[::step][:n]:
        log(f"===== {c} {d['name']} {d['id']} 提出 {d['sub']} 期間 {d['ps']}〜{d['pe']} xbrl={d['xbrl']}")
        try:
            log(read_doc_text(key, d["id"])[:6000])
        except Exception as e:  # noqa: BLE001
            log(f"読めませんでした: {e}")


def month_end_before(day):
    d = date.fromisoformat(day).replace(day=1) - timedelta(days=1)
    return d.isoformat()


def read_reports(key, docs):
    """まだ読んでいない報告書を読む。新しい提出から順に、時間切れまで"""
    cache = load(REPORTS_PATH, {})
    cache = {k: v for k, v in cache.items() if v.get("v") == VERSION}
    todo = [d for lst in docs.values() for d in lst if d["id"] not in cache]
    todo.sort(key=lambda d: d["sub"], reverse=True)
    log(f"報告書: {len(todo)} 件をこれから読みます(読み済み {len(cache)} 件)")

    def work(d):
        if out_of_time():
            return d, None
        try:
            return d, parse_report(read_doc_text(key, d["id"]))
        except Exception as e:  # noqa: BLE001
            return d, {"err": str(e)[:200]}

    n = 0
    with ThreadPoolExecutor(WORKERS) as ex:
        for d, r in ex.map(work, todo):
            if r is None:
                continue
            if "err" in r:
                log(f"  {d['id']} {d['name']}: {r['err']}")
                continue  # 次回また読む
            r["v"] = VERSION
            if not r["res"]:
                log(f"  {d['id']} {d['name']}: 決議の欄が見つかりませんでした")
            cache[d["id"]] = r
            n += 1
            if n % 300 == 0:
                save(REPORTS_PATH, cache)
                log(f"  {n} 件まで読みました")
    if out_of_time():
        log("時間切れのため、残りは次回読みます")
    save(REPORTS_PATH, cache)
    return cache


def summarize(docs, reports, year):
    """決議ごとに一番新しい報告書の数字を残す"""
    out = {}
    for code, lst in docs.items():
        best = {}
        for d in lst:
            r = reports.get(d["id"])
            if not r:
                continue
            asof = r.get("asof") or month_end_before(d["sub"])
            for x in r["res"]:
                if not x["rd"]:
                    continue
                k = (x["kind"], min(x["rd"]))
                rank = (asof, d["sub"], d["id"])
                if k not in best or rank > best[k][0]:
                    best[k] = (rank, dict(x, asof=asof, id=d["id"], sub=d["sub"]))
        res = [v[1] for v in best.values()]
        res.sort(key=lambda x: min(x["rd"]))
        if res:
            out[code] = {"n": lst[-1]["name"], "res": res}
    n_docs = sum(len(v) for v in docs.values())
    n_read = sum(1 for lst in docs.values() for d in lst if d["id"] in reports)
    ys = [(c, x) for c, v in out.items() for x in v["res"] if min(x["rd"]).startswith(str(year))]
    this_year = len(ys)
    odd = [(c, x["id"]) for c, x in ys if not x.get("my") or x.get("cy") is None
           or (x.get("py") is not None and abs(x["cy"] / x["my"] * 100 - x["py"]) > 2)]
    log(f"確認が要りそうな決議: {len(odd)}件 {odd[:40]}")
    log(f"枠を進捗率から逆算した決議: {sum(1 for _, x in ys if x.get('est'))}件")
    save(OUT_PATH, {
        "updated": datetime.now(JST).strftime("%Y-%m-%d %H:%M"), "year": year,
        "docs": n_docs, "read": n_read, "companies": out,
    })
    log(f"まとめ: {len(out)}社、{year}年決議 {this_year}件 (報告書 {n_read}/{n_docs} 件読み済み)")


def main():
    key = os.environ.get("EDINET_API_KEY")
    if not key:
        sys.exit("EDINET_API_KEY がありません")
    if os.environ.get("PROBE_IDS"):
        for doc_id in os.environ["PROBE_IDS"].split():
            text = read_doc_text(key, doc_id)
            log(f"===== {doc_id}")
            log(text[:5000])
            log(json.dumps(parse_report(text), ensure_ascii=False))
        return
    year = int(os.environ.get("YEAR") or datetime.now(JST).year)
    cache = scan_documents(key, year)
    if os.environ.get("PROBE"):
        probe(key, cache["docs"], int(os.environ["PROBE"]))
        return
    reports = read_reports(key, cache["docs"])
    if cache["docs"] and not reports:
        sys.exit("報告書を1件も読めませんでした。前回のまとめを残して終わります")
    summarize(cache["docs"], reports, year)


if __name__ == "__main__":
    main()
