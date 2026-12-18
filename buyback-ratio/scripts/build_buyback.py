"""自社株買い比率のデータ(../data/buyback.json と buyback_ratio.xlsx)を作り直す。

GitHub Actions(.github/workflows/update-buyback-ratio.yml)から平日に定期実行される。
ページの「今すぐ更新」からも起動できる(request-buyback-ratio-update.yml)。

材料:
- 10期の自社株買い額と時価総額: float-screen/data/screen.json(同じリポジトリ、単位は百万円)
- 「今期枠÷時価総額」の株価・時価総額: sbi-screener/data/latest.json(SBI証券のスクリーナー)。
  SBI に時価総額が無い銘柄だけ screen.json の時価総額を使う。
- 今期の取得枠: まず data/edinet_buyback.json(EDINET の自己株券買付状況報告書を
  fetch_edinet_buyback.py が読んだもの)。今年の決議の上限総額を足し、報告月末までの累計取得額も出す。
  EDINET にまだ報告書が無い会社(決議から最初の報告書までの1か月ほど)だけ、
  data/caps_seed.json(2026-11-30に集めた株探・KabuBase・TDnetの値)と
  IR Watch の自社株買い集計(TDnet、直近の開示)を使う。同じ会社は大きい方の金額。
  年が変わったら、その年の発表だけを使う。
- 年初に買った場合の騰落率: yfinance(Yahoo Finance)の日次終値。株式分割だけ調整し、配当は含めない。
  取れなかった銘柄は前回の値を残す。

環境変数 IRWATCH_URL / SKIP_PRICES でテスト用に差し替えられる。
"""

import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "buyback-ratio"
DATA = APP / "data"
OUT_JSON = DATA / "buyback.json"
OUT_XLSX = DATA / "buyback_ratio.xlsx"
SEED = DATA / "caps_seed.json"
EDINET = DATA / "edinet_buyback.json"
SCREEN = ROOT / "float-screen" / "data" / "screen.json"
SBI = ROOT / "sbi-screener" / "data" / "latest.json"
IRWATCH_URL = os.environ.get(
    "IRWATCH_URL", "https://git-san-934.github.io/ir-watch-app/treasury-stock-summary.json"
)
JST = timezone(timedelta(hours=9))
NOW = datetime.now(JST)
YEAR = NOW.year
RET_YEARS = list(range(YEAR, YEAR - 8, -1))  # 今年から7年前まで


def load_json_url(url):
    if url.startswith("http"):
        req = urllib.request.Request(url, headers={"User-Agent": "portal-buyback-ratio"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    return json.loads(Path(url).read_text(encoding="utf-8"))


def load_sbi():
    """SBIスクリーナーの最新データを {コード: {price, mcap}} と日付で返す。無ければ空。"""
    if not SBI.exists():
        return {}, "", ""
    doc = json.loads(SBI.read_text(encoding="utf-8"))
    cols = doc["cols"]
    out = {}
    for a in doc["rows"]:
        r = dict(zip(cols, a))
        out[str(r["code"]).strip().upper()] = r
    fa = doc.get("field_as_of") or {}
    return out, fa.get("price") or doc.get("as_of", ""), fa.get("mcap") or doc.get("as_of", "")


def collect_caps(prev):
    """会社ごとに今年の自社株買い額(円)の最大値を返す。"""
    items = json.loads(SEED.read_text(encoding="utf-8"))
    # 前回までに IR Watch から拾った分も残す(IR Watch は直近の開示しか持たないため)
    for r in prev.get("cap", []):
        if r.get("src") == "TDnet(IR Watch)":
            items.append({"c": r["c"], "yen": r["cap"] * 1e8, "dt": r["dt"], "src": r["src"]})
    try:
        ir = load_json_url(IRWATCH_URL)
        n = 0
        for r in ir.get("rows", []):
            amt = r.get("totalPlannedAmountYen")
            dt = (r.get("latestDisclosureAt") or "")[:10]
            if amt and dt:
                items.append({"c": str(r["code"]), "yen": float(amt), "dt": dt, "src": "TDnet(IR Watch)"})
                n += 1
        print(f"IR Watch: {n}件 (generatedAt {ir.get('generatedAt')})")
    except Exception as e:  # 取れなくても前回までの値で作る
        print(f"IR Watch を読めませんでした: {e}", file=sys.stderr)
    caps = {}
    for it in items:
        if not it["dt"].startswith(str(YEAR)):
            continue
        cur = caps.get(it["c"])
        if cur is None or it["yen"] > cur["yen"]:
            caps[it["c"]] = it
    edinet = edinet_caps()
    print(f"EDINET の報告書から: {len(edinet)}社 / それ以外の出典だけ: {len(set(caps) - set(edinet))}社")
    caps.update(edinet)
    return caps


def edinet_caps():
    """自己株券買付状況報告書から、今年決議した枠(上限総額の合計)と累計取得額を会社ごとに"""
    doc = json.loads(EDINET.read_text(encoding="utf-8")) if EDINET.exists() else {}
    if doc.get("year") != YEAR:
        return {}
    out = {}
    for c, v in doc.get("companies", {}).items():
        res = [x for x in v["res"] if min(x["rd"]).startswith(str(YEAR)) and x.get("my")]
        if not res:
            continue
        yen = sum(x["my"] for x in res)
        done = sum(x.get("cy") or 0 for x in res)
        last = max(res, key=lambda x: min(x["rd"]))
        out[c] = {
            "c": c, "yen": yen, "done": done, "dt": max(max(x["rd"]) for x in res), "src": "EDINET",
            "n_res": len(res), "p1": last.get("p1"), "asof": max(x["asof"] for x in res),
            "doc": last["id"], "est": any(x.get("est") for x in res),
        }
    return out


def fetch_returns(codes, prev_ret):
    """各年1月の最初の営業日の終値で買い、直近の終値まで持った場合の騰落率。"""
    if os.environ.get("SKIP_PRICES"):
        return prev_ret
    import yfinance as yf

    out = dict(prev_ret)
    tickers = [f"{c}.T" for c in codes]
    df = yf.download(
        tickers, start=f"{RET_YEARS[-1]}-01-01", auto_adjust=False, actions=False,
        progress=False, group_by="ticker", threads=True,
    )
    for c, t in zip(codes, tickers):
        try:
            s = (df[t]["Close"] if len(tickers) > 1 else df["Close"]).dropna()
            if s.empty:
                continue
            last = float(s.iloc[-1])
            r = {}
            for y in RET_YEARS:
                ys = s[s.index.year == y]
                if not ys.empty:
                    r[str(y)] = round(last / float(ys.iloc[0]) - 1, 4)
            out[c] = {"last": round(last, 1), "last_date": s.index[-1].strftime("%Y-%m-%d"), "r": r}
        except Exception as e:
            print(f"{c}: 株価を取れませんでした ({e})", file=sys.stderr)
    return out


def main():
    prev = json.loads(OUT_JSON.read_text(encoding="utf-8")) if OUT_JSON.exists() else {}
    screen = json.loads(SCREEN.read_text(encoding="utf-8"))
    rows = {r["c"]: r for r in screen["rows"]}

    sbi, sbi_price_date, sbi_mc_date = load_sbi()
    caps = collect_caps(prev)
    cap_rows = []
    n_fallback = 0
    for c, it in caps.items():
        r = rows.get(c)
        s = sbi.get(c) or {}
        if s.get("mcap"):
            mc_oku = s["mcap"] / 100
            mcd = sbi_mc_date
        elif r and r.get("mc"):
            mc_oku = r["mc"] / 100
            mcd = screen.get("price_date", "")
            n_fallback += 1
        else:
            continue
        name = (r or {}).get("n") or s.get("name") or c
        market = ((r or {}).get("m") or s.get("market") or "").split("（")[0]
        cap_oku = it["yen"] / 1e8
        cap_rows.append({
            "c": c, "n": name, "m": market, "cap": round(cap_oku, 1),
            "p": s.get("price"), "mc": round(mc_oku, 1), "mcd": mcd,
            "r": round(cap_oku / mc_oku, 5), "dt": it["dt"], "src": it["src"],
        })
        if it["src"] == "EDINET":
            done_oku = it["done"] / 1e8
            cap_rows[-1].update({
                "done": round(done_oku, 2), "dr": round(done_oku / mc_oku, 5),
                "prog": round(it["done"] / it["yen"], 4), "p1": it["p1"], "asof": it["asof"],
                "nres": it["n_res"], "doc": it["doc"],
            })
            if it["est"]:
                cap_rows[-1]["est"] = True
    if n_fallback:
        print(f"SBIに時価総額が無く float-screen の値を使った銘柄: {n_fallback}社")
    cap_rows.sort(key=lambda x: -x["r"])
    capr = {x["c"]: x["r"] for x in cap_rows}

    all_rows = []
    for r in screen["rows"]:
        dt = r.get("dt") or {}
        k = dt.get("k") or []
        if not r.get("mc") or not k:
            continue
        k = [(v or 0) for v in k]
        mc_oku = r["mc"] / 100
        all_rows.append({
            "c": r["c"], "n": r["n"], "m": r["m"].split("（")[0], "mc": round(mc_oku, 1),
            "fy": (dt.get("y") or [""])[-1], "last": round(k[-1] / 100, 2),
            "lr": round(k[-1] / r["mc"], 5), "tot": round(sum(k) / 100, 2),
            "tr": round(sum(k) / r["mc"], 5), "k": [round(v / 100, 4) for v in k],
            "cr": capr.get(r["c"]),
        })
    all_rows.sort(key=lambda x: -x["lr"])

    steady = [x for x in all_rows if len(x["k"]) == 10 and all(v > 0 for v in x["k"])
              and all(v >= 0.001 * x["mc"] for v in x["k"])]
    ret = fetch_returns([x["c"] for x in steady], prev.get("ret", {}))
    ret = {c: v for c, v in ret.items() if c in {x["c"] for x in steady}}
    ends = sorted({v.get("last_date", "") for v in ret.values() if v.get("last_date")})

    out = {
        "updated": NOW.strftime("%Y-%m-%d %H:%M"),
        "price_mc_date": screen.get("price_date", ""),
        "cap_price_date": sbi_price_date,
        "cap_mc_date": sbi_mc_date,
        "ret_end": ends[-1] if ends else prev.get("ret_end", ""),
        "ret_years": [str(y) for y in RET_YEARS],
        "cap": cap_rows,
        "all": all_rows,
        "ret": ret,
    }
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"今期枠 {len(cap_rows)}社 / 全社 {len(all_rows)}社 / 毎期一定額以上 {len(steady)}社 / 騰落率 {len(ret)}社")
    write_xlsx(out, steady)


def write_xlsx(d, steady):
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    blue = Font(color="0563C1", underline="single")

    def sheet(title, header, widths, first=False):
        ws = wb.active if first else wb.create_sheet(title)
        ws.title = title
        ws.append(header)
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
            ws.cell(1, i).font = Font(bold=True, color="FFFFFF")
            ws.cell(1, i).fill = PatternFill("solid", fgColor="305496")
        ws.freeze_panes = "C2"
        return ws

    def finish(ws, pct_cols, name_col=3, fmt="0.0%"):
        for row in ws.iter_rows(min_row=2):
            for c in pct_cols:
                row[c - 1].number_format = fmt
            code = row[1].value
            row[name_col - 1].hyperlink = f"https://finance.yahoo.co.jp/quote/{code}.T/chart"
            row[name_col - 1].font = blue
        ws.auto_filter.ref = ws.dimensions

    kh = [f"{i}期前" for i in range(9, 0, -1)] + ["直近期"]
    pad = lambda k: [None] * (10 - len(k)) + [round(v, 1) for v in k]

    ws = sheet("説明", ["自社株買い比率(東証上場)  更新 " + d["updated"]], [140], first=True)
    for line in [
        "今期枠÷時価総額: 今年決議された自社株買いの取得枠(上限総額、同じ年に複数あれば合計)÷時価総額。"
        "出典が EDINET の会社は自己株券買付状況報告書の値で、報告月末までの取得済み額と進捗も載せる。"
        "EDINET にまだ報告書が無い会社だけ、TDnet・株探・KabuBase の値。",
        "全社: 有報のキャッシュ・フロー計算書「自己株式の取得による支出」の直近10期と時価総額の比率(億円)。",
        "10期連続: 直近10期すべてで自社株買いがある会社。",
        "毎期一定額以上: 10期連続のうち、どの年も時価総額の0.1%以上を買っている会社。",
        "年初に買った場合の騰落率: 各年1月の最初の営業日の終値で買い、直近の終値まで持った場合(配当は含めない)。",
        "今期枠÷時価総額の株価・時価総額は SBI証券のスクリーナー(" + (d.get("cap_mc_date") or "-") + ")。"
        "SBIに無い銘柄だけ " + d["price_mc_date"] + " の時価総額。",
        "ほかのシートの時価総額は " + d["price_mc_date"] + " の株価。企業名を押すと Yahoo!ファイナンスのチャートが開く。",
    ]:
        ws.append([line])

    ws = sheet("今期枠÷時価総額", ["順位", "コード", "企業名", "市場", "取得枠(億円)", "株価(円)", "時価総額(億円)", "時価総額の日付",
                "枠÷時価総額", "取得済み(億円)", "取得済み÷時価総額", "進捗", "取得期間の終わり", "報告月末", "決議・発表日", "出典"],
               [6, 8, 34, 12, 12, 10, 14, 13, 11, 13, 13, 9, 14, 12, 12, 16])
    for i, x in enumerate(d["cap"], 1):
        ws.append([i, x["c"], x["n"], x["m"], x["cap"], x.get("p"), x["mc"], x.get("mcd"), x["r"], x.get("done"), x.get("dr"),
                   x.get("prog"), x.get("p1"), x.get("asof"), x["dt"], x["src"]])
    finish(ws, [9, 11, 12])

    ws = sheet("全社_直近期実績と10年", ["順位", "コード", "企業名", "市場", "時価総額(億円)", "直近期", "直近期(億円)", "直近期÷時価総額",
               "10期合計(億円)", "10期合計÷時価総額", "今期枠÷時価総額"] + kh, [6, 8, 34, 12, 12, 9, 12, 11, 12, 11, 12] + [9] * 10)
    for i, x in enumerate(d["all"], 1):
        ws.append([i, x["c"], x["n"], x["m"], x["mc"], x["fy"], x["last"], x["lr"], x["tot"], x["tr"], x["cr"]] + pad(x["k"]))
    finish(ws, [8, 10, 11])

    streak = sorted([x for x in d["all"] if len(x["k"]) == 10 and all(v > 0 for v in x["k"])], key=lambda x: -x["tr"])
    ws = sheet("10期連続", ["順位", "コード", "企業名", "市場", "時価総額(億円)", "10期合計(億円)", "10期合計÷時価総額", "直近期÷時価総額",
               "最も少ない年(億円)", "毎期1億円以上"] + kh, [6, 8, 34, 12, 12, 12, 11, 11, 13, 10] + [9] * 10)
    for i, x in enumerate(streak, 1):
        mn = min(x["k"])
        ws.append([i, x["c"], x["n"], x["m"], x["mc"], x["tot"], x["tr"], x["lr"], round(mn, 2), "○" if mn >= 1 else ""] + pad(x["k"]))
    finish(ws, [7, 8])

    st = sorted(steady, key=lambda x: -min(x["k"]) / x["mc"])
    ws = sheet("毎期一定額以上", ["順位", "コード", "企業名", "時価総額(億円)", "最も少ない年÷時価総額", "10期平均÷時価総額", "10期合計(億円)",
               "毎期0.5%以上"] + kh, [6, 8, 34, 12, 14, 12, 12, 10] + [9] * 10)
    for i, x in enumerate(st, 1):
        mr = min(x["k"]) / x["mc"]
        ws.append([i, x["c"], x["n"], x["mc"], mr, x["tot"] / 10 / x["mc"], x["tot"], "○" if mr >= 0.005 else ""] + pad(x["k"]))
    finish(ws, [5, 6], fmt="0.00%")

    ys = d["ret_years"]
    ws = sheet("年初に買った場合の騰落率", ["順位", "コード", "企業名", "直近の株価"] + [f"{y}年1月" for y in ys], [6, 8, 34, 12] + [11] * len(ys))
    rr = sorted(st, key=lambda x: -((d["ret"].get(x["c"]) or {}).get("r", {}).get(ys[4]) or -9))
    for i, x in enumerate(rr, 1):
        o = d["ret"].get(x["c"]) or {"r": {}}
        ws.append([i, x["c"], x["n"], o.get("last")] + [o["r"].get(y) for y in ys])
    finish(ws, list(range(5, 5 + len(ys))), fmt="+0.0%;-0.0%")

    wb.save(OUT_XLSX)


if __name__ == "__main__":
    main()
