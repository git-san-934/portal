#!/usr/bin/env python3
"""ポータルの「日銀統計の新着」ページ用データ ../data/feed.json を作る。

run_daily.sh（取得→status.py→analyze.py）の後に実行する。
- 公表: 月次・四半期の系列で、最新の観測期が前回と変わったもの（reports/releases_log.csv に記録）
- 変化検知: reports/signals_log.csv（analyze.py が書く）
- 日銀の新着: reports/boj_news.csv（fetch_boj_news.py が書く。日本銀行ホームページの新着情報）
- e-Stat の新着: reports/estat_news.csv（fetch_estat_news.py が書く。政府統計の総合窓口の新着情報）。
  取り込み済みの系列がある統計（ESTAT_LINKS）には、その系列の最新値・前回比・検知を添える。
  ほかの統計には日次チェックの分析（reports/estat_analysis.json）を添える
日次の系列（金利・為替など）は毎日値が入るので新着には載せず、「毎日の値」に最新値を出す。
標準ライブラリのみ。
"""
import csv, datetime as dt, glob, json, os, re

import analyze

ROOT = os.path.dirname(os.path.abspath(__file__))
REPORTS = os.path.join(ROOT, "reports")
OUT = os.path.join(os.path.dirname(ROOT), "data", "feed.json")
RELEASES = os.path.join(REPORTS, "releases_log.csv")
FEED_DAYS = 90  # 新着に載せる日数

BOJ = ("日本銀行 時系列統計データ検索サイト", "https://www.stat-search.boj.or.jp/")
SOURCES = {
    "MOF": ("財務省 国債金利情報", "https://www.mof.go.jp/jgbs/reference/interest_rate/index.htm"),
    "CPI": ("総務省統計局 消費者物価指数", "https://www.stat.go.jp/data/cpi/1.html"),
    "STAT": ("総務省統計局", "https://www.stat.go.jp/"),
    "ESTAT": ("政府統計の総合窓口 e-Stat", "https://www.e-stat.go.jp/"),
    "ACM": ("日本銀行 営業毎旬報告", "https://www.boj.or.jp/statistics/boj/other/acmai/index.htm"),
}
# (名前, URL) の組を並べたもの。系列ページの出典に順にリンクを出す
TRADE = ("財務省 貿易統計（税関の速報）", "https://www.customs.go.jp/toukei/info/index.htm",
         "政府統計の総合窓口 e-Stat（貿易概況・品別国別表）", "https://www.e-stat.go.jp/")

# e-Stat の新着（政府統計コード）→ 取り込み済みの系列。新着に最新値・前回比を添えて分析する
ESTAT_LINKS = {
    "00200573": ["CPI_CPI_ALL_YOY", "CPI_CPI_CORE_YOY", "CPI_CPI_CORECORE_YOY",  # 消費者物価指数
                 "STAT_CPI_TKY_ALL_YOY", "STAT_CPI_TKY_CORE_YOY", "STAT_CPI_TKY_CORECORE_YOY"],
    "00200571": ["ESTAT_KOURI_TKY_RICE", "ESTAT_KOURI_TKY_EGG", "ESTAT_KOURI_TKY_GASOLINE"],  # 小売物価統計調査
    "00200531": ["ESTAT_LFS_UNEMP_RATE", "ESTAT_LFS_EMPLOYED"],  # 労働力調査
    "00200561": ["ESTAT_KAKEI_CONS_REAL_YOY", "ESTAT_KAKEI_GOODS_REAL_YOY", "ESTAT_KAKEI_SVC_REAL_YOY",
                 "ESTAT_KAKEI_CONS_AMOUNT"],  # 家計調査
    "00200546": ["ESTAT_SVC_SALES_YOY", "ESTAT_SVC_ICT_YOY", "ESTAT_SVC_HOTEL_FOOD_YOY"],  # サービス産業動態統計調査
    "00200524": ["ESTAT_POP_TOTAL", "ESTAT_POP_NET_MIGRATION"],  # 人口推計
    "00200523": ["ESTAT_IDOU_TOKYO_AREA_NET", "ESTAT_IDOU_TOKYO_NET"],  # 住民基本台帳人口移動報告
    "00200567": ["STAT_CTI_TOTAL_REAL", "STAT_CTI_TOTAL_REAL_YOY"],  # 消費動向指数
    "00350300": ["ESTAT_TRADE_EXPORTS_YOY", "ESTAT_TRADE_IMPORTS_YOY", "ESTAT_TRADE_BALANCE",
                 "ESTAT_TRADE_EX_USA_YOY", "ESTAT_TRADE_EX_CHINA_YOY"],  # 普通貿易統計
    "00100401": ["ESTAT_JUCHU_CORE", "ESTAT_JUCHU_MFG", "ESTAT_JUCHU_NONMFG", "ESTAT_JUCHU_FOREIGN"],  # 機械受注統計調査
    "00100406": ["ESTAT_CI_LEADING", "ESTAT_CI_COINCIDENT", "ESTAT_CI_LAGGING"],  # 景気動向指数
    "00550300": ["ESTAT_IIP_PROD", "ESTAT_IIP_SHIP", "ESTAT_IIP_INV", "ESTAT_IIP_INV_RATIO"],  # 鉱工業指数
    "00450071": ["ESTAT_MK_WAGE_YOY", "ESTAT_MK_SCHED_YOY", "ESTAT_MK_REAL_YOY"],  # 毎月勤労統計調査
}
ESTAT_FRESH_DAYS = 3  # 新着の日からこの日数前以降に新しい値が入った系列を「今回の公表分」とみなす

# (見出し, 判定) の順に最初に当てはまったカテゴリに入れる
CATEGORIES = [
    ("短期金利・為替", lambda s: s["db"] in ("FM01", "FM04", "FM08", "IR01")),
    ("国債利回り", lambda s: s["db"] == "MOF"),
    ("日銀の資金供給", lambda s: s["db"] in ("MD01", "MD06", "BS01", "ACM")),
    ("国の財政（国庫）", lambda s: s["db"] == "PF01"),
    ("物価", lambda s: s["db"] in ("PR01", "PR02", "CPI") or s["code"].startswith(("CPI_", "KOURI_"))),
    ("お金の量・貸出", lambda s: s["db"] in ("MD02", "MD13", "IR04", "LA05")),
    ("景況感・家計の資産", lambda s: s["db"] in ("CO", "FF")),
    ("貿易（国別・品目別）", lambda s: s["code"].startswith(("TRADE_EX_", "TRADE_IM_"))),
    ("国際収支・貿易", lambda s: s["db"] == "BP01" or s["code"].startswith("TRADE_")),
    ("生産・受注・景気", lambda s: s["code"].startswith(("JUCHU_", "CI_", "IIP_"))),
    ("消費・雇用・人口", lambda s: True),
]


def sid(s):
    """系列のID。data/ の CSV ファイル名（拡張子なし）と同じ。"""
    return f"{s['db']}_{s['code'].replace('@', '_at_')}"


def category(s):
    return next(name for name, f in CATEGORIES if f(s))


def read_rows(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def seed_releases(series):
    """初回だけ: 過去の日次レポート（reports/YYYY-MM-DD.md の最新値の表）から公表日を復元する。
    最も古いレポートは基準（公表日不明）として記録し、新着には出さない。"""
    by_name = {s["name"]: s for s in series if s["freq"] != "D"}
    rows, prev = [], {}
    for i, path in enumerate(sorted(glob.glob(os.path.join(REPORTS, "????-??-??.md")))):
        day = os.path.basename(path)[:10]
        for line in open(path, encoding="utf-8"):
            m = re.match(r"\| (.+?) \| (\d{4}(?:-\d{2}|Q\d)) \|", line)
            if not m or m.group(1) not in by_name:
                continue
            s = by_name[m.group(1)]
            if prev.get(s["code"]) != m.group(2):
                rows.append({"seen_on": "" if i == 0 else day, "db": s["db"], "code": s["code"], "obs_date": m.group(2)})
                prev[s["code"]] = m.group(2)
    return rows


# ---- トップの「推移のページ」(短観・国庫の状況・半導体関連の輸出) の要約表 ----
# 分類の表(日銀の資金供給など)と同じ形で出すため、ページごとに主な値と前回比を行にする。

def _num(v, digits=0):
    return f"{v:,.{digits}f}" if v is not None else None


def _diff(v, prev, unit, digits=0):
    if v is None or prev is None:
        return ""
    d = round(v - prev, digits)
    return f"{'+' if d > 0 else '-' if d < 0 else '±'}{abs(d):,.{digits}f}{unit}"


def _yoy(v, prev):
    if v is None or not prev:
        return ""
    r = (v / prev - 1) * 100
    return f"{'+' if r >= 0 else '-'}{abs(r):.1f}%"


def _last2(series):
    """{期: 値} の最新の期・値と前の期の値。"""
    ks = sorted(k for k, v in series.items() if v is not None)
    if not ks:
        return None, None, None
    return ks[-1], series[ks[-1]], (series[ks[-2]] if len(ks) > 1 else None)


def _tankan_page():
    with open(os.path.join(ROOT, "data", "tankan.json"), encoding="utf-8") as f:
        t = json.load(f)
    ser = t["series"]

    def line(label, key, horizon="最近", unit="", digits=0):
        h = ser.get(key, {}).get(horizon, {})
        obs, v, prev = _last2(h)
        if obs is None:
            return None
        return {"label": label, "value": _num(v, digits), "unit": unit, "change": _diff(v, prev, unit or "pt", digits)}

    rows = []
    for name, lines in [
        ("業況判断DI(良い−悪い)", [("大企業 製造業", "業況判断|大企業|製造業"), ("大企業 非製造業", "業況判断|大企業|非製造業"),
                                 ("中小企業 製造業", "業況判断|中小企業|製造業"), ("中小企業 非製造業", "業況判断|中小企業|非製造業")]),
        ("販売価格判断DI(上昇−下落)", [("大企業 製造業", "販売価格|大企業|製造業"), ("大企業 非製造業", "販売価格|大企業|非製造業")]),
        ("雇用人員判断DI(過剰−不足)", [("全規模 全産業", "雇用人員|全規模合計|全産業")]),
        ("資金繰り判断DI(楽である−苦しい)", [("全規模 全産業", "資金繰り|全規模合計|全産業")]),
    ]:
        ls = [x for x in (line(lb, k) for lb, k in lines) if x]
        if ls:
            rows.append({"name": name, "lines": ls})
    ls = [x for x in (line(f"{h}", "物価見通し 物価全般|全規模合計|全産業", h, "%", 1) for h in ("1年後", "3年後", "5年後")) if x]
    for x in ls:
        x["change"] = x["change"].replace("%", "%pt")
    if ls:
        rows.append({"name": "企業の物価見通し(物価全般、全規模・全産業)", "lines": ls})
    latest = t.get("latest")
    return {
        "key": "tankan", "href": "tankan.html", "title": "短観(業況判断DI・価格・雇用・資金繰りなど)の推移",
        "updated": t.get("updated"), "obs": f"{latest[:4]}年{int(latest[5:])}月調査" if latest else None,
        "note": "前回比は前回調査との差", "rows": rows,
    }


def _kokko_page():
    with open(os.path.join(ROOT, "data", "kokko.json"), encoding="utf-8") as f:
        k = json.load(f)
    b = k["boj"]
    latest = k.get("latest")
    if not latest:
        return None
    y, m = int(latest[:4]), int(latest[5:])
    ly = f"{y - 1}-{m:02d}"

    def months12(key, end_y, end_m):
        vals = []
        for i in range(12):
            yy, mm = end_y, end_m - i
            while mm <= 0:
                yy, mm = yy - 1, mm + 12
            vals.append(b.get(key, {}).get(f"{yy}-{mm:02d}"))
        return sum(vals) if all(v is not None for v in vals) else None

    rows = []
    for name, key, how in [
        ("財政資金の対民間収支(受取超過+)", "net", "yoy_diff"),
        ("うち一般財政(一般会計など)", "net_general", "yoy_diff"),
        ("政府預金(月末残高)", "deposit", "mom"),
        ("国債の発行(収入)", "jgb_in", "yoy"),
        ("租税(収入)", "tax", "yoy"),
    ]:
        v, prev = b.get(key, {}).get(latest), b.get(key, {}).get(ly)
        if v is None:
            continue
        if how == "mom":
            _, _, p = _last2({kk: vv for kk, vv in b[key].items() if kk <= latest})
            ch = _diff(v, p, "億円")
            label = "前月比"
        elif how == "yoy":
            ch, label = _yoy(v, prev), "前年同月比"
        else:
            ch, label = _diff(v, prev, "億円"), "前年同月差"
        rows.append({"name": name, "lines": [{"label": "", "value": _num(v), "unit": "億円", "change": ch, "change_label": label}]})
    t12, t12p = months12("tax", y, m), months12("tax", y - 1, m)
    if t12 is not None:
        rows.append({"name": "租税(12か月合計)", "lines": [{"label": "", "value": _num(t12), "unit": "億円", "change": _yoy(t12, t12p), "change_label": "前年比"}]})
    return {
        "key": "kokko", "href": "kokko.html", "title": "国庫の状況(国のお金の出入り・政府預金・国債の発行)の推移",
        "updated": k.get("updated"), "obs": f"{y}年{m}月分", "note": "日本銀行「財政資金収支」", "rows": rows,
    }


def _cgpi_page():
    with open(os.path.join(ROOT, "data", "cgpi.json"), encoding="utf-8") as f:
        c = json.load(f)
    latest = c.get("latest")
    if not latest:
        return None
    idx, tot = c["idx"], c["idx"][c["total"]]
    y, m = int(latest[:4]), int(latest[5:])
    ly = f"{y - 1}-{m:02d}"
    sw = sum(g["weight"] for g in c["groups"])
    rows = [{"name": "国内企業物価指数 総平均(2020年=100)", "lines": [
        {"label": "", "value": _num(tot.get(latest), 1), "unit": "", "change": _yoy(tot.get(latest), tot.get(ly)), "change_label": "前年比"}]}]
    contrib = []
    for g in c["groups"]:
        s = idx.get(g["code"], {})
        v, p = s.get(latest), s.get(ly)
        if v is None or p is None or not tot.get(ly):
            continue
        contrib.append((g["weight"] * (v - p) / (sw * tot[ly]) * 100, g["name"], v, p))
    contrib.sort(key=lambda x: -abs(x[0]))
    for k, name, v, p in contrib[:5]:
        rows.append({"name": f"{name}(寄与度 {'+' if k >= 0 else '-'}{abs(k):.2f}%pt)", "lines": [
            {"label": "", "value": _num(v, 1), "unit": "", "change": _yoy(v, p), "change_label": "前年比"}]})
    return {
        "key": "cgpi", "href": "cgpi.html", "title": "企業物価指数の内訳(類別の前年比・寄与度・指数)の推移",
        "updated": c.get("updated"), "obs": f"{y}年{m}月分",
        "note": "寄与度の大きい5類別。寄与度は総平均の前年比への寄与", "rows": rows,
    }


def _trade_page():
    with open(os.path.join(ROOT, "data", "trade_by_country.json"), encoding="utf-8") as f:
        t = json.load(f)
    rows, obs = [], None
    for it in t["items"]:
        lines = []
        for code, label in (("ALL", "全世界"), ("106", "台湾")):
            c = it["countries"].get(code)
            if not c:
                continue
            last = it["months"][-1]
            v = c.get(last, 0.0)
            ly = f"{int(last[:4]) - 1}{last[4:]}"
            lines.append({"label": label, "value": _num(v, 1), "unit": "億円", "change": _yoy(v, c.get(ly))})
            obs = max(obs or last, last)
        if lines:
            rows.append({"name": f"{it['name']}", "lines": lines})
    return {
        "key": "trade", "href": "trade.html", "title": "半導体関連の輸出(NAND・DRAM・MLCC・製造装置など)の国別の推移",
        "updated": t.get("updated"), "obs": f"{obs[:4]}年{int(obs[5:])}月分" if obs else None,
        "note": "前回比は前年同月比", "rows": rows,
    }


def page_summaries():
    out = []
    for f in (_tankan_page, _kokko_page, _cgpi_page, _trade_page):
        try:
            p = f()
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"page summary {f.__name__}: {e}")
            p = None
        if p:
            out.append(p)
    return out


def main():
    today = dt.date.today().isoformat()
    series = json.load(open(os.path.join(ROOT, "series.json"), encoding="utf-8"))["series"]
    with open(os.path.join(REPORTS, "latest.json"), encoding="utf-8") as f:
        latest = json.load(f)["latest"]
    key = {(s["db"], s["code"]): s for s in series}

    # 公表の記録（月次・四半期の最新観測期が変わった日）
    releases = read_rows(RELEASES) if os.path.exists(RELEASES) else seed_releases(series)
    known = {(r["db"], r["code"], r["obs_date"]) for r in releases}
    for s in series:
        l = latest.get(s["code"])
        if s["freq"] == "D" or not l or (s["db"], s["code"], l["date"]) in known:
            continue
        # その系列の記録が無ければ基準扱い（新しく追加した系列を新着にしない）
        seen = today if any(r["db"] == s["db"] and r["code"] == s["code"] for r in releases) else ""
        releases.append({"seen_on": seen, "db": s["db"], "code": s["code"], "obs_date": l["date"]})
    with open(RELEASES, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["seen_on", "db", "code", "obs_date"])
        w.writeheader()
        w.writerows(releases)

    # 前回比。analyze.py の水準系列は対数変化率なので、ページでは普通の変化率にそろえる
    def change(s, v, p):
        if v is None or p is None:
            return None
        if s["kind"] in ("rate", "flow"):
            return analyze.fmt_change(s, v - p)
        return analyze.fmt_change(s, (v / p - 1) * 100) if p else None

    # 観測期ごとの値（公表の行に値を出すため）
    def value_at(s, obs):
        rows = read_rows(os.path.join(ROOT, "data", sid(s) + ".csv"))
        vals = [r for r in rows if r["value"] not in ("", None)]
        for i, r in enumerate(vals):
            if r["date"] == obs:
                return float(r["value"]), (float(vals[i - 1]["value"]) if i else None)
        return None, None

    since = (dt.date.fromisoformat(today) - dt.timedelta(days=FEED_DAYS)).isoformat()
    days = {}
    for r in releases:
        s = key.get((r["db"], r["code"]))
        if not s or not r["seen_on"] or r["seen_on"] < since:
            continue
        v, p = value_at(s, r["obs_date"])
        days.setdefault(r["seen_on"], []).append({
            "kind": "release", "id": sid(s), "name": s["name"], "obs": r["obs_date"],
            "value": None if v is None else analyze.num(v), "unit": s["unit"],
            "change": change(s, v, p),
        })
    for r in read_rows(os.path.join(REPORTS, "signals_log.csv")):
        s = key.get((r["db"], r["code"]))
        # 毎日値が出る金利・為替・国債利回りは新着に載せない（「毎日の値」に出す）
        if not s or s["freq"] == "D" or r["detected_on"] < since:
            continue
        days.setdefault(r["detected_on"], []).append({
            "kind": "signal", "id": sid(s), "name": s["name"], "obs": r["obs_date"],
            "type": r["type"], "dir": r["dir"], "detail": r["detail"],
        })

    # 日銀ホームページの新着情報（fetch_boj_news.py が書く。為替相場は除いてある）
    for r in read_rows(os.path.join(REPORTS, "boj_news.csv")):
        day = r["published"][:10]
        if day < since:
            continue
        days.setdefault(day, []).append({
            "kind": "news", "id": r["url"], "name": r["title"], "url": r["url"], "time": r["published"][11:16],
        })

    # 系列ごとに最後に新しい値が入った日（status.py の last_new）。ページの見出しの「更新」に使う
    try:
        with open(os.path.join(REPORTS, "status.json"), encoding="utf-8") as f:
            last_new = {k: v.get("last_new") for k, v in json.load(f)["series"].items()}
    except (OSError, ValueError, KeyError):
        last_new = {}

    info = {}
    for s in series:
        l = latest.get(s["code"])
        info[sid(s)] = {
            "name": s["name"], "db": s["db"], "code": s["code"], "freq": s["freq"], "unit": s["unit"],
            "kind": s["kind"], "category": category(s), "updated": last_new.get(sid(s)),
            "date": l and l["date"], "value": l and analyze.num(l["value"]), "change": l and change(s, l["value"], l["prev"]),
            "implication": analyze.IMPLICATIONS.get(s["code"], ""),
            "source": TRADE if s["code"].startswith("TRADE_") else SOURCES.get(s["db"], BOJ),
        }

    # 取り込み状況（status.py が書く）。失敗した系列と長く更新の無い系列をページに出す
    fetch_status = None
    try:
        with open(os.path.join(REPORTS, "status.json"), encoding="utf-8") as f:
            st = json.load(f)
        fetch_status = {
            "checked_at": st["checked_at"], "counts": st["counts"], "total": len(st["series"]),
            "problems": [{"id": k, "name": v["name"], "state": v["state"], "error": v["error"],
                          "latest": v["latest"], "last_ok": v["last_ok"], "last_new": v["last_new"]}
                         for k, v in st["series"].items() if v["state"] in ("error", "stale")],
            "other_errors": [e for e in st["errors"]
                             if not any(v["error"] == e for v in st["series"].values())],
        }
    except (OSError, ValueError, KeyError):
        pass

    trade_updated = None  # 半導体関連の国別推移（trade.html）のデータの更新日
    try:
        with open(os.path.join(ROOT, "data", "trade_by_country.json"), encoding="utf-8") as f:
            trade_updated = json.load(f).get("updated")
    except (OSError, ValueError):
        pass

    tankan_latest = tankan_updated = None  # 短観の推移（tankan.html）の最新の調査回と、新しい回を取り込んだ日
    try:
        with open(os.path.join(ROOT, "data", "tankan.json"), encoding="utf-8") as f:
            t = json.load(f)
        tankan_latest, tankan_updated = t.get("latest"), t.get("updated")
    except (OSError, ValueError):
        pass

    kokko_latest = kokko_updated = None  # 国庫の状況（kokko.html）の最新月と、新しい公表を取り込んだ日
    try:
        with open(os.path.join(ROOT, "data", "kokko.json"), encoding="utf-8") as f:
            k = json.load(f)
        kokko_latest, kokko_updated = k.get("latest"), k.get("updated")
    except (OSError, ValueError):
        pass

    # e-Stat の新着情報（fetch_estat_news.py が書く）。取り込み済みの統計は系列の値と当日の検知を添える。
    # ほかの統計は、日次チェック（Claude）が公表された表を読んで書いた分析（reports/estat_analysis.json、estat_save.py）を添える
    try:
        with open(os.path.join(REPORTS, "estat_analysis.json"), encoding="utf-8") as f:
            analyses = json.load(f).get("items", {})
    except (OSError, ValueError):
        analyses = {}
    signals_by = {}
    for d, items in days.items():
        for it in items:
            if it["kind"] == "signal":
                signals_by.setdefault(it["id"], []).append(dict(it, day=d))
    for r in read_rows(os.path.join(REPORTS, "estat_news.csv")):
        if r["date"] < since:
            continue
        ids = [x for x in ESTAT_LINKS.get(r["toukei"], []) if x in info]
        lo = (dt.date.fromisoformat(r["date"]) - dt.timedelta(days=ESTAT_FRESH_DAYS)).isoformat()
        fresh = [x for x in ids if (info[x]["updated"] or "") >= lo]
        stats = []
        for x in fresh or ids:
            s = info[x]
            stats.append({
                "id": x, "name": s["name"], "obs": s["date"], "value": s["value"], "unit": s["unit"],
                "change": s["change"], "fresh": x in fresh,
                "signals": [{"type": g["type"], "dir": g["dir"], "detail": g["detail"]}
                            for g in signals_by.get(x, []) if g["day"] >= r["date"]],
            })
        item = {
            "kind": "estat", "id": f"estat:{r['toukei'] or r['name']}", "name": r["name"], "url": r["url"],
            "org": r["org"], "status": r["status"], "info": r["info"], "stats": stats,
            "analysis": analyses.get(f"{r['date']}|{r['toukei'] or r['name']}"),
        }
        days.setdefault(r["date"], []).append(item)
        # 公表の翌日以降に分析した分は、分析した日の新着にも「M/D 公表分の分析」として出す
        a = item["analysis"]
        if a and a["analyzed_on"] > r["date"] and a["analyzed_on"] >= since:
            days.setdefault(a["analyzed_on"], []).append(dict(item, published=r["date"]))

    out = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="minutes"),
        "report_date": today,
        "days": [{"date": d, "items": days[d]} for d in sorted(days, reverse=True)],
        "categories": [c for c, _ in CATEGORIES],
        "series": info,
        "fetch_status": fetch_status,
        "trade_updated": trade_updated,
        "tankan_latest": tankan_latest,
        "tankan_updated": tankan_updated,
        "kokko_latest": kokko_latest,
        "kokko_updated": kokko_updated,
        "pages": page_summaries(),
        "disclaimer": analyze.DISCLAIMER,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"feed.json: {sum(len(d['items']) for d in out['days'])}件 / {len(out['days'])}日, 系列 {len(info)}")


if __name__ == "__main__":
    main()
