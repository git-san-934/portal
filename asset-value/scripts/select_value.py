"""資産バリュー株を選び直して ../data/latest.json と ../data/history.json を書く。

GitHub Actions(.github/workflows/update-asset-value.yml)から平日の取引終了後に定期実行される。
SBIスクリーナーの CSV を取り込んだ直後と、ページの「今すぐ更新」からも起動する。

材料:
- 株価・PBR・PER・BPS・時価総額・配当利回り・信用残: sbi-screener/data/latest.json(SBI証券のスクリーナー)
- 終値: tse-price-db の data/latest.json(Yahoo Finance)。SBIのデータより新しいか同じ日なら、
  その終値で PBR・PER・時価総額を計算し直す(SBIは取引時間中に書き出すことがあるため)
- 自己資本比率・ネットキャッシュ・政策保有株・営業利益率・減配回数・純資産の連続増加・10期の推移:
  float-screen/data/screen.json(有価証券報告書)
- チャートの年末株価: yfinance(Yahoo Finance)。取れなかったときは前回のチャートを残す
  チャートは今回の3銘柄に加えて、履歴に残っている過去の3銘柄の分も毎回最新のデータで作り直す

選び方(本「資産バリュー」のステップ1 + 優先順位):
1. PBR 0.5倍以下・自己資本比率60%以上・PER 0〜12倍 で絞る
2. 株式分割などで SBI と有報の数字が合わない銘柄は外す(株数・BPS が 0.8〜1.25倍から外れたら)
3. 次の3つのチェックに合う数が多い順、同じならお金の多い順
   A: (ネットキャッシュ + 政策保有株) ÷ 時価総額 > 1
   B: 本業が黒字(営業利益率 > 0)
   C: 配当と純資産が安定(10期で減配なし、かつ純資産が10期以上続けて増加)

環境変数 TSE_PRICE_URL / SKIP_PRICES / SKIP_TSE でテスト用に差し替えられる。
"""

import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "asset-value"
DATA = APP / "data"
OUT = DATA / "latest.json"
HIST = DATA / "history.json"
SBI = ROOT / "sbi-screener" / "data" / "latest.json"
SBI_HIST = ROOT / "sbi-screener" / "data" / "history"
SCREEN = ROOT / "float-screen" / "data" / "screen.json"
TSE_PRICE_URL = os.environ.get(
    "TSE_PRICE_URL", "https://raw.githubusercontent.com/git-san-934/tse-price-db/main/data/latest.json"
)
JST = timezone(timedelta(hours=9))
NOW = datetime.now(JST)

PBR_MAX, ER_MIN, PER_MAX = 0.5, 0.60, 12.0
RATIO_OK = (0.8, 1.25)  # SBI と有報の株数・BPS のずれの許容範囲
BPS_STREAK = 10  # 純資産が何期続けて増えていれば「安定」か
TOP_N, NEXT_N = 3, 3
COND = "PBR 0.5倍以下・自己資本比率60%以上・PER 12倍以下"


def load_json(src):
    if str(src).startswith("http"):
        req = urllib.request.Request(str(src), headers={"User-Agent": "portal-asset-value"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    return json.loads(Path(src).read_text(encoding="utf-8"))


def sbi_rows(doc):
    cols = doc["cols"]
    return {str(a[0]): dict(zip(cols, a)) for a in doc["rows"]}


def load_tse():
    """銘柄コード → (日付, 終値)。読めなければ空。"""
    if os.environ.get("SKIP_TSE"):
        return {}
    try:
        d = load_json(TSE_PRICE_URL)
    except Exception as e:
        print(f"東証株価データベースを読めませんでした: {e}", file=sys.stderr)
        return {}
    out = {}
    for it in d.get("items", []):
        c = str(it.get("code", ""))
        if len(c) == 5 and c.endswith("0"):
            c = c[:4]
        if it.get("close") and it.get("date"):
            out[c] = (it["date"], float(it["close"]))
    print(f"東証株価データベース: {len(out)}銘柄 (updated_at {d.get('updated_at')})")
    return out


def ratio_ok(v):
    return v is None or RATIO_OK[0] <= v <= RATIO_OK[1]


def r2(v, n=2):
    return None if v is None else round(v, n)


def evaluate(sbi, scr, tse, sbi_date):
    """ステップ1に合う銘柄を、チェック結果つきで返す。"""
    out = []
    for c, b in sbi.items():
        r = scr.get(c)
        if not r or not b.get("price") or not b.get("bps") or not b.get("eps"):
            continue
        if r.get("er") is None or not r.get("mc"):
            continue
        # 株価: tse-price-db の終値が SBI と同じ日以降ならそちらを使う
        price, pdate, psrc = float(b["price"]), sbi_date, "SBI"
        t = tse.get(c)
        if t and t[0] >= sbi_date:
            pdate, price, psrc = t[0], t[1], "終値"
        k = price / float(b["price"])
        # SBIの株価をそのまま使うときは SBI の PBR・PER(スクリーナーと同じ値)。終値に差し替えたときは計算し直す
        pbr = b["pbr"] if psrc == "SBI" and b.get("pbr") is not None else price / b["bps"]
        per = b["per"] if psrc == "SBI" and b.get("per") is not None else price / b["eps"]
        if not (pbr <= PBR_MAX and r["er"] >= ER_MIN and 0 < per <= PER_MAX):
            continue
        tr = r.get("t") or 0  # 自己株式の割合(SBIの時価総額は自己株込み、有報側は自己株抜き)
        mcap = b["mcap"] * k if b.get("mcap") else None  # 百万円
        mc_now = mcap * (1 - tr) if mcap else None
        # 株式分割チェック: 有報時点の株数と SBI の株数、BPS をくらべる
        p_old = (r.get("pb") or 0) * (r.get("bps") or 0)
        sh = (mc_now / price) / (r["mc"] / p_old) if mc_now and p_old else None
        bp = r["bps"] / b["bps"] if r.get("bps") else None
        dv = None
        if b.get("div_yield") and r.get("d"):
            dv = r["d"] / (b["div_yield"] / 100 * b["price"])
        cov = ((r.get("nc") or 0) + (r.get("xm") or 0)) * r["mc"] / mc_now if mc_now else None
        excl = None
        if not (ratio_ok(sh) and ratio_ok(bp)):
            f = sh if not ratio_ok(sh) else bp
            excl = f"SBIと有報の数字が{f:.2f}倍ずれている(株式分割などの可能性)"
        elif cov is None:
            excl = "時価総額が無い"
        a_ok = cov is not None and cov > 1
        b_ok = (r.get("om") or 0) > 0
        c_ok = r.get("dc") == 0 and (r.get("bk") or 0) >= BPS_STREAK
        dt = r.get("dt") or {}
        out.append({
            "c": c, "n": b.get("name") or r["n"], "m": b.get("market") or "",
            "price": round(price, 1), "pdate": pdate, "psrc": psrc,
            "pbr": r2(pbr), "per": r2(per, 1), "er": r2(r["er"], 3),
            "nc": r2((r.get("nc") or 0) * r["mc"] / mc_now, 3) if mc_now else None,
            "xm": r2((r.get("xm") or 0) * r["mc"] / mc_now, 3) if mc_now else None,
            "cov": r2(cov, 3), "om": r2(r.get("om"), 4), "dc": r.get("dc"), "bk": r.get("bk"),
            "dy": r2(b.get("div_yield") / k if b.get("div_yield") else None),
            "mc": r2(mcap / 100, 1) if mcap else None,  # 億円(自己株込み)
            "sg": r2(r.get("sg"), 4), "fy": (dt.get("y") or [""])[-1],
            "chk": [a_ok, b_ok, c_ok], "score": int(a_ok) + int(b_ok) + int(c_ok),
            "split": {"shares": r2(sh), "bps": r2(bp), "div": r2(dv)}, "excl": excl,
        })
    out.sort(key=lambda x: (x["excl"] is not None, -x["score"], -(x["cov"] or 0)))
    rank = 0
    for x in out:
        if x["excl"] is None:
            rank += 1
            x["rank"] = rank
    return out


def fetch_year_prices(codes):
    """銘柄コード → [(日付, 終値)] の月末終値(株式分割調整済み・配当調整なし)。"""
    if os.environ.get("SKIP_PRICES") or not codes:
        return {}
    try:
        import yfinance as yf
    except ImportError:
        print("yfinance が無いので年末株価を取れません", file=sys.stderr)
        return {}
    out = {}
    for c in codes:
        try:
            df = yf.Ticker(f"{c}.T").history(start="2015-01-01", interval="1d", auto_adjust=False, actions=False)
            s = df["Close"].dropna()
            if s.empty:
                continue
            m = s.groupby([s.index.year, s.index.month]).last()
            out[c] = [(f"{y:04d}-{mo:02d}", float(v)) for (y, mo), v in m.items()]
        except Exception as e:
            print(f"{c}: 株価を取れませんでした ({e})", file=sys.stderr)
    return out


def month_end(ym):
    y, m = int(ym[:4]), int(ym[5:7])
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return (nxt - timedelta(days=1)).isoformat()


def build_chart(x, r, monthly, sbi_bps, margin):
    """growth.html と同じ形のチャート用データ。"""
    dt = r.get("dt") or {}
    ys, eps, dps, bps, kk = (dt.get(k) or [] for k in ("y", "e", "d", "b", "k"))
    fy_dates = [month_end(y.replace(".", "-")) for y in ys]
    mp = dict(monthly)
    # 年末株価(各年12月の終値)+ 現在値
    p = [[f"{y}-12-31", round(mp[f"{y}-12"], 1)] for y in range(2016, NOW.year) if f"{y}-12" in mp]
    p.append([x["pdate"], x["price"]])
    # 各決算期末の株価 ÷ EPS で過去10年の最高・最低PER(IRBANK の年度別PERの代わり)
    pers = []
    for d, e in zip(fy_dates, eps):
        v = mp.get(d[:7])
        if v and e and e > 0:
            pers.append(v / e)
    hi = round(max(pers), 2) if pers else None
    lo = round(min(pers), 2) if pers else None
    b = []
    for d, e in zip(fy_dates, eps):
        b.append([d, round(e * hi, 1) if hi and e and e > 0 else None, round(e * lo, 1) if lo and e and e > 0 else None])
    last_eps = eps[-1] if eps else None
    if b:
        b.append([x["pdate"], b[-1][1], b[-1][2]])
    line = b[-1][2] if b else None
    note = []
    if not monthly:
        note.append("過去の株価を取れなかったため、現在値だけ表示")
    elif pers:
        note.append("PERは決算期末の株価÷EPSで計算")
    return {
        "c": x["c"], "n": x["n"], "mc": x["mc"], "p": p, "b": b, "hi": hi, "lo": lo,
        "eps": last_eps, "cur": x["price"], "line": line,
        "dev": round(x["price"] / line - 1, 4) if line else None, "note": note,
        "k": [[d, round((v or 0) / 100, 2)] for d, v in zip(fy_dates, kk)],
        "dps": [[d, v] for d, v in zip(fy_dates, dps)],
        "bps": [[d, v] for d, v in zip(fy_dates, bps)] + [[x["pdate"], round(sbi_bps, 1)]],
        "margin": margin,
    }


def margin_of(c, sbi, sbi_date):
    """SBIの信用残の直近値と、約1か月前(30日以上前の最新日)の値。"""
    b = sbi.get(c) or {}
    if b.get("margin_buy") is None and b.get("margin_sell") is None:
        return None
    m = {"date": sbi_date, "buy": b.get("margin_buy"), "sell": b.get("margin_sell")}
    limit = (date.fromisoformat(sbi_date) - timedelta(days=30)).isoformat()
    olds = sorted(p.stem for p in SBI_HIST.glob("*.json") if p.stem <= limit)
    if olds:
        try:
            prev = sbi_rows(load_json(SBI_HIST / f"{olds[-1]}.json")).get(c)
            if prev:
                m.update(prev_date=olds[-1], prev_buy=prev.get("margin_buy"), prev_sell=prev.get("margin_sell"))
        except Exception as e:
            print(f"信用残の前の値を読めませんでした: {e}", file=sys.stderr)
    return m


def quote(c, sbi, tse, sbi_date):
    """ふるいに残らなかった銘柄(過去に選ばれた銘柄)の今の株価。"""
    b = sbi.get(c)
    if not b or not b.get("price") or not b.get("bps"):
        return None
    price, pdate = float(b["price"]), sbi_date
    t = tse.get(c)
    if t and t[0] >= sbi_date:
        pdate, price = t[0], t[1]
    k = price / float(b["price"])
    return {"c": c, "n": b.get("name") or c, "price": round(price, 1), "pdate": pdate,
            "mc": round(b["mcap"] * k / 100, 1) if b.get("mcap") else None}


def pick(x):
    keys = ("c", "n", "price", "pbr", "per", "er", "cov", "dy", "score", "chk")
    return {k: x[k] for k in keys}


def main():
    prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    sbi_doc = load_json(SBI)
    sbi = sbi_rows(sbi_doc)
    sbi_date = sbi_doc["as_of"]
    screen = load_json(SCREEN)
    scr = {r["c"]: r for r in screen["rows"]}
    tse = load_tse()

    cands = evaluate(sbi, scr, tse, sbi_date)
    ok = [x for x in cands if x["excl"] is None]
    top, nxt = ok[:TOP_N], ok[TOP_N:TOP_N + NEXT_N]
    dates = sorted({x["pdate"] for x in cands})
    price_date = dates[-1] if dates else sbi_date

    # 履歴: 株価の日付ごとに1件。同じ日にやり直したら上書きする(その日の数字は選んだときのまま残す)
    hist = json.loads(HIST.read_text(encoding="utf-8")) if HIST.exists() else {"entries": []}
    price_src = "終値(東証株価データベース)" if any(x["psrc"] == "終値" for x in cands) else "SBI現在値"
    entry = {
        "date": price_date, "run_at": NOW.strftime("%Y-%m-%d %H:%M"), "price_src": price_src,
        "n_pass": len(cands), "top": [pick(x) for x in top], "next": [pick(x) for x in nxt],
    }
    hist["entries"] = [e for e in hist["entries"] if e["date"] != price_date] + [entry]
    hist["entries"].sort(key=lambda e: e["date"], reverse=True)

    # チャートは、今回の3銘柄と、これまでに選ばれた全銘柄の分を、毎回最新のデータで作り直す
    by_c = {x["c"]: x for x in cands}
    codes = [x["c"] for x in top]
    for e in hist["entries"]:
        for y in e["top"]:
            if y["c"] not in codes:
                codes.append(y["c"])
    monthly = fetch_year_prices(codes)
    prev_charts = {ch["c"]: ch for ch in prev.get("charts", [])}
    prev_charts.update(prev.get("chart_by_code", {}))
    charts = {}
    for c in codes:
        x = by_c.get(c) or quote(c, sbi, tse, sbi_date)
        pc = prev_charts.get(c)
        if x is None or c not in scr:
            if pc:  # 今のデータに無い(上場廃止など)ときは前回のチャートを残す
                charts[c] = dict(pc, stale=True)
            continue
        if c not in monthly and pc and len(pc["p"]) > 1:
            # 年末株価を取れなかったら前回のチャートに現在値だけ差し替える
            ch = dict(pc)
            ch["p"] = [q for q in ch["p"][:-1]] + [[x["pdate"], x["price"]]]
            ch["cur"] = x["price"]
            ch["dev"] = round(x["price"] / ch["line"] - 1, 4) if ch.get("line") else None
            ch["margin"] = margin_of(c, sbi, sbi_date)
            ch.pop("stale", None)
            charts[c] = ch
            continue
        charts[c] = build_chart(x, scr[c], monthly.get(c, []), sbi[c]["bps"], margin_of(c, sbi, sbi_date))
        charts[c]["pdate"] = x["pdate"]

    doc = {
        "updated": entry["run_at"],
        "price_date": price_date,
        "price_src": price_src,
        "sbi_as_of": sbi_date, "sbi_uploaded": sbi_doc.get("uploaded_at"),
        "screen_updated": screen.get("updated"), "fy_range": screen.get("fy_range"),
        "cond": COND, "n_pass": len(cands), "n_ok": len(ok),
        "top": [x["c"] for x in top], "next": [x["c"] for x in nxt],
        "rows": cands, "chart_by_code": charts,
    }
    DATA.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    HIST.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"株価 {price_date}: 条件に合う {len(cands)}銘柄(除外 {len(cands) - len(ok)})")
    for x in top + nxt:
        print(f"  {x['rank']}. {x['c']} {x['n']} PBR{x['pbr']} PER{x['per']} 自己資本{x['er']:.0%} "
              f"お金+株{x['cov']:.2f}倍 チェック{x['score']}/3")
    with open("summary.txt", "w", encoding="utf-8") as f:
        f.write(f"{price_date} " + "・".join(x["n"] for x in top))


if __name__ == "__main__":
    main()
