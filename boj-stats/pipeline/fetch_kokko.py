#!/usr/bin/env python3
"""国庫の状況（政府のお金の出入りと政府預金）を data/kokko.json に蓄積する。ページは kokko.html。

取得元は2つ。
1. 財務省「国庫の状況報告書」（財政法第46条第2項による四半期の報告）
   https://www.mof.go.jp/policy/exchequer/reference/exchequer_report/data.htm の各期の別表 Excel（rYYQ.xlsx、
   令和5年度第1・四半期〜）。毎回この一覧だけを見て、まだ取り込んでいない期の Excel があれば取る。
   読むのは 別表1 財政資金対民間収支実績表（区分ごとの月の収入・支出・差引き）、別表5 政府預金増減及び現在高表（月末）、
   参考 政府短期証券増減及び現在高表（月末）。各月の値はその月を含む報告の公表値（後の報告での改定は無い前提）。
2. 日本銀行 時系列統計データ検索サイトの「財政資金収支」（DB "PF01"、月次、1983年4月〜）
   同じ国庫収支（対民間収支・対日銀収支・政府預金）を毎月（翌月10日ごろ）公表している。四半期の報告書より早く、
   報告書の無い2023年3月以前を約40年さかのぼれるので、長期のグラフと最新月はこちらを使う。
   毎回、直近2年分を取り直して改定に追随する（JSON に無ければ全期間）。

結果は last_fetch.json の errors に「KOKKO: …」で残る（fetch.py の後に実行する前提）。標準ライブラリのみ。
"""
import datetime as dt, json, os, re, time, unicodedata, urllib.request

import xlsx
from fetch import ROOT, RAW, api, load_summary, save_summary, guarded

OUT = os.path.join(ROOT, "data", "kokko.json")
MOF = "https://www.mof.go.jp/policy/exchequer/reference/exchequer_report/"
UA = {"User-Agent": "boj-stats-collector/1.0"}
BOJ_FROM = "198304"

# 日銀 PF01 の系列（キー → 系列コード）。名前はページ側で付ける
BOJ_CODES = {
    "net": "PFRP2T03@",          # 財政資金対民間収支尻（＋は受取超過＝民間から国へ）
    "net_general": "PFRP2T13@",  # うち一般財政収支尻
    "net_fx": "PFRP@05",         # うち外国為替資金収支尻
    "in": "PFRP2T01", "out": "PFRP2T02",
    "gen_in": "PFRP21TL1", "gen_out": "PFRP21TL2",   # 一般会計
    "tax": "PFRP2113@",          # 租税（受入）
    "nontax": "PFRP2191",        # 租税外（受入）
    "social": "PFRP2123",        # 社会保障関係費（払出）
    "defense": "PFRP@01",        # 防衛関係費（払出）
    "public_works": "PFRP2143",  # 公共事業費（払出）
    "grants": "PFRP2153",        # 交付金（払出。地方交付税交付金など）
    "education": "PFRP@02",      # 義務教育費国庫負担金（払出）
    "gen_other": "PFRP2192",     # その他（払出）
    "sp_in": "PFRP22TL1", "sp_out": "PFRP22TL2",     # 特別会計等
    "filp_in": "PFRP22111", "filp_out": "PFRP22112",  # 財政投融資
    "ins_in": "PFRP22301", "ins_out": "PFRP22302",    # 保険（年金など）
    "jgb_in": "PFRP2311", "jgb_out": "PFRP2312",      # 公債（発行・償還）
    "tb_in": "PFRP2321", "tb_out": "PFRP2322",        # 国庫短期証券（1999年4月〜）
    "adj_in": "PFRP25TL1", "adj_out": "PFRP25TL2",    # 調整
    "boj_net": "PFRP4TL3",       # 対日銀収支尻
    "deposit": "PFRP580",        # 政府預金（月末残高）
}


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def clean(s):
    return re.sub(r"\s", "", unicodedata.normalize("NFKC", str(s or "")))


def num(s):
    s = clean(s).replace(",", "").replace("△", "-").replace("▲", "-")
    if s in ("", "-", "―", "…"):
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return int(round(v)) if abs(v - round(v)) < 1e-6 else round(v, 1)


# ---- 財務省 国庫の状況報告書 ----

def report_links(html):
    """一覧ページ → {"2026-2": URL}（年度-四半期）"""
    out = {}
    for path, fy, q in re.findall(r'href="(\./(?:fy(\d{4})_(\d)\w{2}_quarter)/r\d+\.xlsx)"', html):
        out[f"{fy}-{q}"] = MOF + path[2:]
    for url, fy, q in re.findall(r'href="(https://www\.mof\.go\.jp/[^"]*/fy(\d{4})_(\d)\w{2}_quarter/r\d+\.xlsx)"', html):
        out[f"{fy}-{q}"] = url
    return out


def quarter_months(key):
    """"2026-2"（令和8年度第2・四半期）→ ["2026-07", "2026-08", "2026-09"]"""
    fy, q = int(key[:4]), int(key[5:])
    m0 = 4 + (q - 1) * 3
    out = []
    for k in range(3):
        y, m = fy, m0 + k
        if m > 12:
            y, m = y + 1, m - 12
        out.append(f"{y}-{m:02d}")
    return out


def month_of(label, months):
    """「７月収入」「７月末」などの見出しの月 → "YYYY-MM"（その期の3か月から）"""
    m = re.match(r"(\d{1,2})月", clean(label))
    if not m:
        return None
    return next((x for x in months if int(x[5:]) == int(m.group(1))), None)


def find_header(rows, test):
    for i, r in enumerate(rows):
        if test([clean(c) for c in r]):
            return i
    raise ValueError("見出し行が見つからない")


def parse_t1(rows, months):
    """別表1 財政資金対民間収支実績表 → [{"label", "group", "values": {月: [収入, 支出, 差引き]}}]（表の順）"""
    h = find_header(rows, lambda c: c and c[0] == "区分" and any(x.endswith("月収入") for x in c))
    head = [clean(c) for c in rows[h]]
    cols = {}
    for j, c in enumerate(head):
        mo = month_of(c, months)
        if mo and c.endswith(("収入", "支出", "差引き")):
            k = 0 if c.endswith("収入") else 1 if c.endswith("支出") else 2
            cols.setdefault(mo, [None, None, None])[k] = j
    if len(cols) != 3 or any(None in v for v in cols.values()):
        raise ValueError(f"別表1の月の列が読めない: {head}")
    out, group, seen = [], "", {}
    for r in rows[h + 1:]:
        lab = clean(r[0]) if r else ""
        if not lab:
            continue
        m = re.match(r"\((\d)\)(.+)", lab)
        if m:
            lab = m.group(2)
        # 小計・合計の書き方が期によって違う（「小計 (1)+(2)」「小計((1)+(2))」）のでそろえる
        t = re.match(r"(小計|合計|総計)\(*(\d)\)*\+\(*(\d)\)*$", lab)
        if t:
            lab = f"{t.group(1)}({t.group(2)})+({t.group(3)})"
            group = ""
        elif m:
            group = lab
        vals = {}
        for mo, (a, b, c) in cols.items():
            g = lambda j: num(r[j]) if j < len(r) else None
            vals[mo] = [g(a), g(b), g(c)]
        if all(v[2] is None for v in vals.values()):
            continue
        key = f"{group}/{lab}" if group and not m and not t else lab
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            key = f"{key}#{seen[key]}"
        out.append({"key": key, "label": lab, "top": bool(m), "values": vals})
    if not any(x["label"].startswith("総計") for x in out):
        raise ValueError("別表1の総計が読めない（形式が変わった可能性）")
    return out


def parse_balance(rows, months):
    """別表5・参考の「◯月末」残高の表 → {区分: {月: 値}}（前期末の列も入れる）"""
    h = find_header(rows, lambda c: c and c[0] == "区分" and any(x.endswith("月末") for x in c))
    head = [clean(c) for c in rows[h]]
    first = months[0]
    y, m = int(first[:4]), int(first[5:]) - 1
    if m == 0:
        y, m = y - 1, 12
    prev = f"{y}-{m:02d}"
    cols = {}
    for j, c in enumerate(head):
        if not c.endswith("月末"):
            continue
        mo = month_of(c, months)
        if mo:
            cols[mo] = j
        elif int(re.match(r"(\d+)", c).group(1)) == m:
            cols[prev] = j
    out = {}
    for r in rows[h + 1:]:
        lab = clean(r[0]) if r else ""
        if not lab or lab.startswith("("):
            continue
        vals = {mo: num(r[j]) for mo, j in cols.items() if j < len(r) and num(r[j]) is not None}
        if vals:
            out[lab] = vals
    if "合計" not in out:
        raise ValueError("残高の表の合計が読めない")
    return out


def parse_report(book, key):
    names = [clean(n) for n in xlsx.sheet_names(book)]
    idx = lambda name: next(i for i, n in enumerate(names) if n.startswith(name))
    months = quarter_months(key)
    t1 = parse_t1(xlsx.read_sheet(book, idx("別表1")), months)
    dep = parse_balance(xlsx.read_sheet(book, idx("別表5")), months)
    fb = parse_balance(xlsx.read_sheet(book, idx("参考")), months)
    return months, t1, dep, fb


def merge_report(data, key, url, months, t1, dep, fb):
    R = data.setdefault("report", {"quarters": {}, "t1": {}, "t1_order": [], "deposit": {}, "fb": {}})
    R["quarters"][key] = {"url": url, "months": months}
    order = R["t1_order"]
    for row in t1:
        ent = R["t1"].setdefault(row["key"], {"label": row["label"], "top": row["top"], "v": {}})
        ent["v"].update(row["values"])
        if row["key"] not in order:
            # 新しい区分（制度の新設など）は表の中の位置を保って入れる
            prev = t1[t1.index(row) - 1]["key"] if t1.index(row) else None
            order.insert(order.index(prev) + 1 if prev in order else len(order), row["key"])
    for dst, src in ((R["deposit"], dep), (R["fb"], fb)):
        for lab, vals in src.items():
            dst.setdefault(lab, {}).update(vals)


def fetch_reports(data, rawdir, summary):
    html = get(MOF + "data.htm").decode("utf-8", "replace")
    links = report_links(html)
    if not links:
        raise ValueError("一覧ページに Excel が無い（形式が変わった可能性）")
    have = (data.get("report") or {}).get("quarters", {})
    added = []
    for key in sorted(links):
        if key in have:
            continue
        body = get(links[key])
        os.makedirs(rawdir, exist_ok=True)
        with open(os.path.join(rawdir, os.path.basename(links[key])), "wb") as f:
            f.write(body)
        months, t1, dep, fb = parse_report(body, key)
        merge_report(data, key, links[key], months, t1, dep, fb)
        added.append(key)
        print(f"国庫の状況報告書 {key}: 別表1 {len(t1)}区分, 政府預金 {len(dep)}, 政府短期証券 {len(fb)}")
        time.sleep(1)
    return added


# ---- 日銀 PF01 ----

def fetch_boj(data, rawdir):
    B = data.setdefault("boj", {})
    full = not B.get("deposit")
    start = BOJ_FROM if full else f"{dt.date.today().year - 2}01"
    inv = {v: k for k, v in BOJ_CODES.items()}
    res = api("getDataCode", db="PF01", code=",".join(BOJ_CODES.values()), startDate=start)
    os.makedirs(rawdir, exist_ok=True)
    with open(os.path.join(rawdir, "PF01.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
    if str(res.get("STATUS")) != "200":
        raise ValueError(f"日銀API {res.get('MESSAGEID')} {res.get('MESSAGE')}")
    before = max(B.get("deposit", {}) or [""])
    n = 0
    for d in res.get("RESULTSET") or []:
        k = inv.get(d["SERIES_CODE"])
        if not k:
            continue
        v = d.get("VALUES") or {}
        dst = B.setdefault(k, {})
        for p, val in zip(v.get("SURVEY_DATES") or [], v.get("VALUES") or []):
            if val is None or val == "":
                continue
            dst[f"{str(p)[:4]}-{str(p)[4:6]}"] = num(val)
            n += 1
    if not B.get("deposit"):
        raise ValueError("政府預金が返らなかった")
    after = max(B["deposit"])
    print(f"財政資金収支（日銀 PF01）: {n}件, 最新 {after}")
    return after if after != before else None


def main():
    summary = load_summary()
    today = dt.date.today()
    try:
        with open(OUT, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    rawdir = os.path.join(RAW, today.isoformat(), "kokko")
    added, new_month, rc = [], None, 0
    try:
        added = fetch_reports(data, rawdir, summary)
    except Exception as e:
        summary["errors"].append(f"KOKKO: 国庫の状況報告書（財務省） {type(e).__name__}: {e}")
        rc = 1
    try:
        new_month = fetch_boj(data, rawdir)
    except Exception as e:
        summary["errors"].append(f"KOKKO: 財政資金収支（日銀API PF01） {type(e).__name__}: {e}")
        rc = 1
    if not data.get("boj") and not data.get("report"):
        save_summary(summary)
        return 1
    if added or new_month or not os.path.exists(OUT):
        data["updated"] = today.isoformat()
    data["latest"] = max((data.get("boj") or {}).get("deposit", {}) or [None])
    q = (data.get("report") or {}).get("quarters", {})
    data["report_latest"] = max(q) if q else None
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    os.replace(tmp, OUT)
    for key in added:
        summary["updated"].append({"db": "KOKKO", "code": f"report{key}", "new": 1, "revised": 0, "latest": key})
    if not added and not new_month:
        print(f"国庫の状況: 新しい公表なし（報告書 {data['report_latest']}, 月次 {data['latest']}）")
    save_summary(summary)
    return rc


if __name__ == "__main__":
    raise SystemExit(guarded("KOKKO", main))
