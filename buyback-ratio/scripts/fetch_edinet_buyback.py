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
VERSION = 1  # 読み方の版。上げると全部読み直す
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

def html_to_text(html):
    """表は1行を「セル | セル」の1行にし、それ以外は段落ごとに改行したテキストにする"""
    html = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?i)</t[dh]\s*>", " | ", html)
    html = re.sub(r"(?i)<br\s*/?>", " ", html)
    html = re.sub(r"(?i)</(tr|p|div|h\d|li|table)\s*>", "\n", html)
    text = unescape(re.sub(r"<[^>]+>", " ", html))
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[ \t\u3000\xa0]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)
    text = re.sub(r"( \| )+\n", "\n", text)
    return text.strip()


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


def main():
    key = os.environ.get("EDINET_API_KEY")
    if not key:
        sys.exit("EDINET_API_KEY がありません")
    year = int(os.environ.get("YEAR") or datetime.now(JST).year)
    cache = scan_documents(key, year)
    if os.environ.get("PROBE"):
        probe(key, cache["docs"], int(os.environ["PROBE"]))
        return


if __name__ == "__main__":
    main()
