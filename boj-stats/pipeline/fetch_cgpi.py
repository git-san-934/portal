#!/usr/bin/env python3
"""国内企業物価指数（2020年基準）の類別の指数を data/cgpi.json に蓄積する。ページは cgpi.html。

取得元は日本銀行 時系列統計データ検索サイトの DB "PR01"（月次、1960年1月〜、毎月の公表日 8:50 に更新）。
総平均と23の類別の指数（2020年=100）を取る。初回（JSON に無いとき）は全期間、以後は直近3年を取り直して改定に追随する。

前年比の寄与度はページ側で計算する（類別 i の寄与度 = ウエイト_i ×（指数_i,t − 指数_i,t-12）÷（ウエイト合計 × 総平均_t-12）×100）。
ウエイトは日本銀行「2020年基準 国内企業物価指数のウエイト」（https://www.boj.or.jp/statistics/pi/cgpi_2020/weight.xlsx、
連鎖方式の表の 2019/2020CY 列。固定基準方式の 2020年基準ウエイトと同じで、総平均 = Σ ウエイト×類別指数 ÷ 1000 が
2020年1月以降の全月で ±0.06 以内＝四捨五入の範囲で一致することを確かめた）。2020年1月より前の指数は旧基準からの接続で、
このウエイトでは足し上がらないので、寄与度は前年同月が2020年1月以降の月（2021年1月〜）だけ出す。
次の基準改定（2025年基準）で系列コード（PRCG20_…）とウエイトが変わるので、そのときこの表を差し替える。

結果は last_fetch.json の errors に「CGPI: …」で残る（fetch.py の後に実行する前提）。標準ライブラリのみ。
"""
import datetime as dt, json, os

from fetch import ROOT, RAW, api, load_summary, save_summary, guarded

OUT = os.path.join(ROOT, "data", "cgpi.json")
FROM = "196001"

TOTAL = "PRCG20_2200000000"
# 類別: (系列コード, 名前, 2020年基準ウエイト(総平均=1000), 大類別)
GROUPS = [
    ("PRCG20_2200120001", "飲食料品", 144.6, "工業製品"),
    ("PRCG20_2200220001", "繊維製品", 9.4, "工業製品"),
    ("PRCG20_2200320001", "木材・木製品", 9.6, "工業製品"),
    ("PRCG20_2200420001", "パルプ・紙・同製品", 28.8, "工業製品"),
    ("PRCG20_2200520001", "化学製品", 86.1, "工業製品"),
    ("PRCG20_2200620001", "石油・石炭製品", 52.8, "工業製品"),
    ("PRCG20_2200720001", "プラスチック製品", 41.0, "工業製品"),
    ("PRCG20_2200820001", "窯業・土石製品", 23.4, "工業製品"),
    ("PRCG20_2200920001", "鉄鋼", 50.6, "工業製品"),
    ("PRCG20_2201020001", "非鉄金属", 26.7, "工業製品"),
    ("PRCG20_2201120001", "金属製品", 43.7, "工業製品"),
    ("PRCG20_2201220001", "はん用機器", 33.3, "工業製品"),
    ("PRCG20_2201320001", "生産用機器", 45.8, "工業製品"),
    ("PRCG20_2201420001", "業務用機器", 14.9, "工業製品"),
    ("PRCG20_2201520001", "電子部品・デバイス", 19.3, "工業製品"),
    ("PRCG20_2201620001", "電気機器", 50.0, "工業製品"),
    ("PRCG20_2201720001", "情報通信機器", 18.2, "工業製品"),
    ("PRCG20_2201820001", "輸送用機器", 150.9, "工業製品"),
    ("PRCG20_2201920001", "その他工業製品", 43.2, "工業製品"),
    ("PRCG20_2202020001", "農林水産物", 40.3, "農林水産物"),
    ("PRCG20_2202120001", "鉱産物", 3.7, "鉱産物"),
    ("PRCG20_2202220001", "電力・都市ガス・水道", 58.4, "電力・都市ガス・水道"),
    ("PRCG20_2202320001", "スクラップ類", 5.3, "スクラップ類"),
]


def fetch_all(data, rawdir):
    idx = data.setdefault("idx", {})
    full = not idx.get(TOTAL)
    start = FROM if full else f"{dt.date.today().year - 3}01"
    codes = [TOTAL] + [g[0] for g in GROUPS]
    res = api("getDataCode", db="PR01", code=",".join(codes), startDate=start)
    os.makedirs(rawdir, exist_ok=True)
    with open(os.path.join(rawdir, "PR01_cgpi.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
    if str(res.get("STATUS")) != "200":
        raise ValueError(f"日銀API {res.get('MESSAGEID')} {res.get('MESSAGE')}")
    changed, n = False, 0
    for d in res.get("RESULTSET") or []:
        code = d.get("SERIES_CODE")
        if code not in codes:
            continue
        v = d.get("VALUES") or {}
        dst = idx.setdefault(code, {})
        for p, val in zip(v.get("SURVEY_DATES") or [], v.get("VALUES") or []):
            if val is None or val == "":
                continue
            k = f"{str(p)[:4]}-{str(p)[4:6]}"
            x = float(val)
            if dst.get(k) != x:
                dst[k] = x
                changed = True
            n += 1
    missing = [c for c in codes if not idx.get(c)]
    if missing:
        raise ValueError(f"返らなかった系列: {', '.join(missing)}")
    return changed, n


def main():
    today = dt.date.today().isoformat()
    rawdir = os.path.join(RAW, today)
    summary = load_summary()
    try:
        with open(OUT, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    before = data.get("latest")
    try:
        changed, n = fetch_all(data, rawdir)
    except Exception as e:
        summary["errors"].append(f"CGPI: {type(e).__name__}: {e}")
        save_summary(summary)
        print(f"企業物価 類別: 取得失敗 {e}")
        return 1
    idx = data["idx"]
    latest = max(idx[TOTAL])
    # 最新月の値が全類別にそろっていること（そろっていなければ前の月を最新とする）
    while any(latest not in idx[g[0]] for g in GROUPS):
        latest = max(k for k in idx[TOTAL] if k < latest)
    data.update({
        "source": "日本銀行 時系列統計データ検索サイト DB PR01（国内企業物価指数 2020年基準）",
        "total": TOTAL,
        "groups": [{"code": c, "name": nm, "weight": w, "major": mj} for c, nm, w, mj in GROUPS],
        "weight_base": "2020年基準（総平均=1000）",
        "contrib_from": "2021-01",
        "latest": latest,
    })
    if changed or latest != before or not data.get("updated"):
        data["updated"] = today
        if latest != before:
            summary["updated"].append({"db": "CGPI", "code": "groups", "new": 1, "revised": 0, "latest": latest})
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(OUT + ".tmp", OUT)
    save_summary(summary)
    print(f"企業物価 類別（PR01）: {n}件, 最新 {latest}{'（更新あり）' if changed else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(guarded("CGPI", main))
