"""SBI証券のスクリーナーで書き出した CSV を、ポータルの全アプリで使える JSON に変換する。

使い方:
  python sbi-screener/scripts/build.py                 # inbox/ に置かれた CSV をすべて処理して inbox から消す
  python sbi-screener/scripts/build.py 取り込むCSV [--date 2026-12-14] [--keep]

出力(sbi-screener/data/):
  latest.json            いちばん新しい日のデータ(アプリはふつうこれを読む)
                         その日に入れなかった項目は、7日以内の前の日の値で補う(field_as_of に項目ごとの日付)
  latest.csv             latest.json の全項目を1つにまとめた CSV(UTF-8。Excel でそのまま開ける)
  history/YYYY-MM-DD.json  日ごとのデータ
  index.json             history にある日付の一覧

項目の違う CSV(株価指標・信用残・時価総額など)を何種類入れても、銘柄コードで1つの表にまとまる。
同じ日に同じ項目を2回入れたら、後から入れたほうの値になる(空欄では上書きしない)。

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
    "price": "現在値(円)", "chg": "前日比(円)", "chg_pct": "騰落率(%)",
    "per": "PER(倍)", "pbr": "PBR(倍)", "bps": "BPS(円)", "eps": "EPS(円)",
    "value": "日中売買代金(千円)", "value_avg": "平均売買代金(千円)",
    "margin_buy": "信用買い残(株)", "margin_sell": "信用売り残(株)",
    "margin_ratio": "信用倍率", "fy_month": "決算月",
    "roe": "ROE(%)",
    "earn_yield": "益利回り(%)",
    "mcap": "時価総額(百万円)", "div_yield": "配当利回り(%)", "volume": "出来高(株)",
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
    head_i = next((i for i, r in enumerate(rows) if r and r[0].strip().strip('"') in ("コード", FIELDS_JA["code"])), None)
    if head_i is None:
        raise SystemExit("見出し行(「コード」で始まる行)が見つかりません")
    header = [h.strip() for h in rows[head_i]]
    mapping: list[tuple[str, str] | None] = []
    used = set()
    # latest.csv(このスクリプトが書き出したもの)の見出しも読めるようにする
    kinds = {k: ("str" if kind == "str" else "num") for _, k, kind in COLUMNS}
    by_label = {v: k for k, v in FIELDS_JA.items()}
    for h in header:
        hit = None
        if h in by_label and by_label[h] not in used:
            hit = (by_label[h], kinds.get(by_label[h], "num"))
            used.add(hit[0])
        elif not h.startswith(SKIP):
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


DERIVED = ("roe", "earn_yield", "margin_ratio")
CARRY_DAYS = 7  # その日の CSV に無い項目は、この日数さかのぼって前の日の値で埋める
DAILY = ("price", "chg", "chg_pct", "value")  # その日だけの値なので前の日から補わない


def derive(d: dict, given: set):
    """計算で出せる項目を足す。CSV に同じ列があればそちらを使う"""
    eps, bps, price = d.get("eps"), d.get("bps"), d.get("price")
    if "roe" not in given:
        d["roe"] = round(eps / bps * 100, 2) if eps is not None and bps else None
    if "earn_yield" not in given:
        d["earn_yield"] = round(eps / price * 100, 2) if eps is not None and price else None
    if "margin_ratio" not in given:
        mb, ms = d.get("margin_buy"), d.get("margin_sell")
        d["margin_ratio"] = round(mb / ms, 2) if mb is not None and ms else None


def load_doc(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def doc_rows(doc: dict) -> dict[str, dict]:
    cols = doc["cols"]
    return {str(r[0]): dict(zip(cols, r)) for r in doc["rows"]}


def doc_given(doc: dict) -> set:
    """その日の CSV に実際にあった列(計算で足した列は除く)"""
    if "sources" in doc:
        return {c for s in doc["sources"] for c in s["cols"]}
    return set(doc["cols"]) - set(DERIVED)  # 最初の形式(sources が無い)


def order_cols(keys) -> list[str]:
    known = [k for _, k, _ in COLUMNS]
    pos = {k: i for i, k in enumerate(known[:5] + ["chg_pct"] + known[5:] + list(DERIVED))}
    return sorted(keys, key=lambda k: (pos.get(k, 999), k))


def make_doc(date: str, rows: dict[str, dict], sources: list, extra_meta: dict | None = None) -> dict:
    keys = set()
    for r in rows.values():
        keys.update(r)
    cols = order_cols(keys - {"extra"}) + (["extra"] if "extra" in keys else [])
    doc = {
        "as_of": date,
        "uploaded_at": max((s["uploaded_at"] for s in sources), default=""),
        "source": "SBI証券 スクリーナー(手動で書き出したCSV)",
        "count": len(rows),
        "sources": sources,
        "fields": {k: FIELDS_JA.get(k, k) for k in cols},
        # 容量を減らすため列ごとの配列にしている。cols[i] が rows[n][i] の名前。
        # 読むときは sbi-screener.js の SbiScreener.load() を使うと {code:…, name:…} の形に戻る
        "cols": cols,
        "rows": [[rows[c].get(k) for k in cols] for c in sorted(rows)],
    }
    if extra_meta:
        doc.update(extra_meta)
    return doc


def dump(path: Path, doc: dict):
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def resolve_date(path: Path, date: str | None, t: dt.datetime) -> str:
    if date:
        return date
    date = date_from_name(path.name)
    if date:
        return date
    d = t.date()
    if t.hour < 9:  # 寄り付き前に入れたものは前の平日の終値とみなす
        d = prev_weekday(d)
    while d.weekday() >= 5:  # 土日に入れたものは金曜のデータ
        d -= dt.timedelta(days=1)
    return d.isoformat()


def build(path: Path, date: str | None, label: str | None = None, at: str | None = None) -> str:
    """CSV 1つを、その日のデータに重ねる。項目の違う CSV を何種類入れても、銘柄コードで1つにまとまる"""
    text = read_text(path)
    new_rows, unknown = convert(text)
    t = dt.datetime.fromisoformat(at).replace(tzinfo=JST) if at else commit_time(path)
    date = resolve_date(path, date, t)
    name = label or path.name
    # この CSV に実際にあった列(計算で足す roe などは、CSV に同じ列があったときだけ含まれる)
    src_given = set()
    for r in new_rows:
        src_given.update(r)
    src_given.discard("extra")

    HIST.mkdir(parents=True, exist_ok=True)
    hp = HIST / f"{date}.json"
    old = load_doc(hp)
    rows: dict[str, dict] = doc_rows(old) if old else {}
    sources = list(old.get("sources", [])) if old else []
    if old and "sources" not in old:  # 最初の形式から移す
        sources = [{"file": old.get("source_file", "?"), "uploaded_at": old.get("uploaded_at", ""),
                    "count": old.get("count", 0), "cols": sorted(doc_given(old))}]
    for r in new_rows:
        cur = rows.setdefault(str(r["code"]), {})
        for k, v in r.items():
            if k == "extra":
                cur.setdefault("extra", {}).update(v)
            elif v is not None or k not in cur:  # 後から入れた CSV が優先。空欄で上書きはしない
                cur[k] = v
    sources = [s for s in sources if s["file"] != name or set(s["cols"]) != src_given]
    sources.append({"file": name, "uploaded_at": t.strftime("%Y-%m-%d %H:%M"),
                    "count": len(new_rows), "cols": order_cols(src_given)})
    given = {c for s in sources for c in s["cols"]}
    for r in rows.values():
        derive(r, given)
    doc = make_doc(date, rows, sources)
    if unknown:
        doc["extra_columns"] = sorted(set(old.get("extra_columns", []) if old else []) | set(unknown))
    dump(hp, doc)
    print(f"{name}: {len(new_rows)} 銘柄・{len(src_given)} 項目 → {date}(この日は {len(rows)} 銘柄・{len(doc['cols'])} 項目)"
          + (f"(未登録の列: {', '.join(unknown)})" if unknown else ""))
    return date


def write_latest():
    """いちばん新しい日のデータに、その日に入れなかった項目を前の日から補って latest.json にする"""
    dates = sorted(p.stem for p in HIST.glob("*.json"))
    if not dates:
        return
    latest = dates[-1]
    doc = load_doc(HIST / f"{latest}.json")
    rows = doc_rows(doc)
    given = doc_given(doc)
    field_as_of = {c: latest for c in given}
    limit = (dt.date.fromisoformat(latest) - dt.timedelta(days=CARRY_DAYS)).isoformat()
    for d in reversed(dates[:-1]):
        if d < limit:
            break
        prev = load_doc(HIST / f"{d}.json")
        missing = doc_given(prev) - set(field_as_of) - set(DERIVED) - set(DAILY)  # 計算で出す項目は補わずに計算し直す
        if not missing:
            continue
        prow = doc_rows(prev)
        for code, r in rows.items():
            p = prow.get(code)
            if p:
                for k in missing:
                    r[k] = p.get(k)
        for k in missing:
            field_as_of[k] = d
    given = set(field_as_of)
    for r in rows.values():
        derive(r, given)
    out = make_doc(latest, rows, doc["sources"], {"field_as_of": dict(sorted(field_as_of.items()))})
    dump(DATA / "latest.json", out)
    # 全項目をまとめた CSV(Excel でそのまま開ける)
    cols = [c for c in out["cols"] if c != "extra"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([FIELDS_JA.get(c, c) for c in cols])
    for row in out["rows"]:
        w.writerow(["" if v is None else v for v in row[:len(cols)]])
    (DATA / "latest.csv").write_text(buf.getvalue(), encoding="utf-8-sig")
    (DATA / "index.json").write_text(json.dumps(
        {"latest": latest, "dates": dates}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", nargs="*", type=Path)
    ap.add_argument("--date")
    ap.add_argument("--name", help="記録する元ファイル名")
    ap.add_argument("--at", help="アップロード時刻として記録する日本時間(例 2026-12-14T13:05)")
    ap.add_argument("--keep", action="store_true", help="inbox のファイルを消さない")
    a = ap.parse_args()
    files = a.csv or sorted(p for p in INBOX.iterdir() if p.suffix.lower() in (".csv", ".txt"))
    if not files:
        print("取り込む CSV がありません")
        return
    done = []
    for f in files:
        done.append(build(f, a.date, a.name, a.at))
        if not a.keep and f.parent.resolve() == INBOX.resolve():
            f.unlink()
    write_latest()
    Path("summary.txt").write_text(", ".join(sorted(set(done))), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
