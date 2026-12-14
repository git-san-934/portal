"""企業分析レポートを書いた会社の中から、シクリカルバリュー株投資の考え方で3銘柄を選び、
チャート(資産バリュー株選出・シクリカルバリュー株選出と同じ年足チャート)を作って ../data/picks.json に書く。

make_report.py のあとと、平日の取引終了後(.github/workflows/update-company-report.yml)に動く。

選び方(シクリカルバリュー株選出 cyclical-value/README.md と同じ考え方):
1. レポートの「シクリカルバリューで見ると」で Claude が「対象外」とした会社は外す
2. 次の順に並べて上から3社
   - 「候補」と判断した会社が先
   - 機械のふるい(昔からある業種・10期で赤字1回以上と黒字3回以上・直近EPSが最高の1/3以下)に残る会社が先
   - A いま赤字 / B 戻れば2倍以上 / C 自己資本比率40%以上 の合格数が多い順
   - チェックリスト(本の17問)の ○ の数が多い順
   - 目標株価の目安(10年の最高EPS×PER8倍)までの余地が大きい順
株価は毎回いまの値で計算し直すので、レポートを書いた日から値上がりしすぎた会社は B が × になって下がる。
"""

import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "company-report" / "data"
OUT = DATA / "picks.json"
JST = timezone(timedelta(hours=9))
NOW = datetime.now(JST)

_spec = importlib.util.spec_from_file_location("select_cyclical", ROOT / "cyclical-value" / "scripts" / "select_cyclical.py")
cyc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cyc)


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def main():
    sbi_doc = cyc.load_json(cyc.SBI)
    sbi = cyc.sbi_rows(sbi_doc)
    sbi_date = sbi_doc["as_of"]
    scr = {r["c"]: r for r in cyc.load_json(cyc.SCREEN)["rows"]}
    tse = cyc.load_tse()
    sectors = (load(cyc.SECTORS, {}) or {}).get("map", {})
    prev = load(OUT, {}) or {}

    rows = []
    for f in sorted((DATA / "reports").glob("*.json")):
        rep = load(f)
        if not rep:
            continue
        c, w = rep["c"], rep.get("writeup") or {}
        cy = w.get("cyclical") or {}
        verdict = cy.get("verdict") or "未判定"
        if "対象外" in verdict:
            continue
        b, r = sbi.get(c), scr.get(c)
        if not b or not b.get("price") or not r:
            continue
        e = (r.get("dt") or {}).get("e") or []
        if not e or any(v is None for v in e):
            continue
        price, pdate, _ = cyc.cur_price(c, b, tse, sbi_date)
        mx = cyc.best_eps(e)
        target = mx * cyc.TARGET_PER if mx > 0 else None
        up = target / price if target else 0
        er = r.get("er")
        chk = [e[-1] < 0, up >= cyc.UPSIDE_OK, er is not None and er >= cyc.ER_OK]
        screen = (sectors.get(c) in cyc.OLD_SECTORS and sum(v < 0 for v in e) >= cyc.LOSS_MIN
                  and sum(v > 0 for v in e) >= cyc.PROFIT_MIN and mx > 0 and e[-1] <= mx * cyc.TROUGH)
        marks = [k[2] for k in cy.get("checks", []) if len(k) >= 3]
        rows.append({
            "c": c, "n": rep["n"], "sec": sectors.get(c, ""), "report_date": rep["date"],
            "verdict": verdict, "why": cy.get("why", ""), "screen": bool(screen), "chk": chk,
            "score": sum(chk), "ok": marks.count("○"), "n_checks": len(marks),
            "price": round(price, 1), "pdate": pdate, "target": round(target) if target else None,
            "up": round(up, 2), "er": er, "sales": cy.get("sales"),
            "catch": w.get("catch", ""),
        })
    rows.sort(key=lambda x: ("候補" not in x["verdict"], not x["screen"], -x["score"], -x["ok"], -x["up"]))
    for i, x in enumerate(rows, 1):
        x["rank"] = i
    top = [x["c"] for x in rows[:3]]

    # 選んだ3銘柄と、前回までに選んだことのある銘柄のチャートを作り直す
    hist = prev.get("history", [])
    if top and (not hist or hist[0]["codes"] != top):
        hist.insert(0, {"date": NOW.strftime("%Y-%m-%d"), "codes": top,
                        "names": [next(x["n"] for x in rows if x["c"] == c) for c in top],
                        "prices": [next(x["price"] for x in rows if x["c"] == c) for c in top]})
    codes = list(dict.fromkeys(top + [c for h in hist for c in h["codes"]]))
    monthly = cyc.fetch_month_prices(codes)
    sales_of = {x["c"]: x["sales"] for x in rows}
    prev_charts = prev.get("chart_by_code", {})
    charts = {}
    for c in codes:
        b, r, pc = sbi.get(c), scr.get(c), prev_charts.get(c)
        if not b or not b.get("price") or not r:
            if pc:
                charts[c] = dict(pc, stale=True)
            continue
        price, pdate, _ = cyc.cur_price(c, b, tse, sbi_date)
        mc = round(b["mcap"] * price / float(b["price"]) / 100, 1) if b.get("mcap") else None
        m = monthly.get(c)
        if not m and pc and len(pc["p"]) > 1:  # 年末株価を取れなければ前回のチャートに現在値だけ差し替え
            ch = dict(pc)
            ch["p"] = ch["p"][:-1] + [[pdate, round(price, 1)]]
            ch.update(cur=round(price, 1), pdate=pdate, mc=mc, margin=cyc.margin_of(c, sbi, sbi_date))
            ch["up"] = round(ch["target"] / price, 2) if ch.get("target") else None
            ch.pop("stale", None)
            charts[c] = ch
            continue
        charts[c] = cyc.build_chart(c, b.get("name") or r["n"], price, pdate, mc, r, m or [],
                                    cyc.margin_of(c, sbi, sbi_date), sales_of.get(c))
        charts[c]["sec"] = sectors.get(c, "")

    doc = {
        "updated": NOW.strftime("%Y-%m-%d %H:%M"), "price_date": sbi_date,
        "target_per": cyc.TARGET_PER, "top": top, "rows": rows, "history": hist, "chart_by_code": charts,
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"レポート {len(rows)}社から選んだ3銘柄: " + "・".join(f"{x['c']} {x['n']}" for x in rows[:3]))


if __name__ == "__main__":
    sys.exit(main())
