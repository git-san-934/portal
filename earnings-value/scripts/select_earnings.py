"""収益バリュー株を選び直して ../data/latest.json と ../data/history.json を書く。

GitHub Actions(.github/workflows/update-earnings-value.yml)から平日の取引終了後に定期実行される。
SBIスクリーナーの CSV を取り込んだ直後と、ページの「今すぐ選び直す」からも起動する。
作りは資産バリュー株選出(asset-value/scripts/select_value.py)と同じ。

材料:
- 株価・PER・PBR・BPS・EPS・時価総額・配当利回り・信用残: sbi-screener/data/latest.json(SBI証券のスクリーナー)
- 終値: tse-price-db の data/latest.json(Yahoo Finance)。SBIのデータより新しいか同じ日なら、
  その終値で PER・PBR・時価総額を計算し直す(SBIは取引時間中に書き出すことがあるため)
- 営業利益率・ROA・自己資本比率・ネットキャッシュ・営業利益の伸び・EPS の推移:
  float-screen/data/screen.json(有価証券報告書)
- チャートの年末株価: yfinance(Yahoo Finance)。取れなかったときは前回のチャートを残す
  チャートは今回の3銘柄に加えて、履歴に残っている過去の3銘柄の分も毎回最新のデータで作り直す

選び方(本「収益バリュー株投資」の5条件 + 質のチェック):
1. ふるい(5条件): 営業利益率10%以上・PER 0〜10倍・PBR 1.5倍以下・ROA 7%以上・時価総額300億円以下
2. 質のチェック(4つ):
   A: 自己資本比率 50%以上(借金が少ない)
   B: ネットキャッシュがプラス(お金 > 借金)
   C: EPS が3期続けて増えている(有報のEPSが7期以上あること。上場まもない会社は判断できないので外す)
   D: 営業利益が前の期より減っていない、かつ伸びが +50% 以下(一時的に跳ねた利益・景気の波に乗っただけの利益を外す)
3. チェックの合格数が多い順、同じなら「余裕」の大きい順に並べ、上の3つを選ぶ
   余裕 = 5条件それぞれの「基準にくらべて何倍よいか」のうち、いちばん小さいもの
   (営業利益率÷10%・10÷PER・1.5÷PBR・ROA÷7%・300億円÷時価総額。1.2なら、どの条件も2割以上の余裕で合格)

環境変数 TSE_PRICE_URL / SKIP_PRICES / SKIP_TSE でテスト用に差し替えられる。
"""

import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "earnings-value"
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

# 5条件(本の基準)
OM_MIN, PER_MAX, PBR_MAX, ROA_MIN, MCAP_MAX = 0.10, 10.0, 1.5, 0.07, 300.0  # 時価総額は億円
# 質のチェック
ER_MIN = 0.50  # A: 自己資本比率
EPS_UP, EPS_YEARS = 3, 7  # C: EPS が何期続けて増えているか / EPS が何期分あれば判断するか
OG_MAX = 0.50  # D: 営業利益の伸びの上限(これより大きいと一時的な利益の可能性)
TOP_N, NEXT_N = 3, 3
COND = "営業利益率10%以上・PER 10倍以下・PBR 1.5倍以下・ROA 7%以上・時価総額300億円以下"


def load_json(src):
    if str(src).startswith("http"):
        req = urllib.request.Request(str(src), headers={"User-Agent": "portal-earnings-value"})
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


def r2(v, n=2):
    return None if v is None else round(v, n)


def eps_streak(r):
    """有報の EPS が直近で何期続けて増えているか、と EPS の期数(空欄は飛ばす)。"""
    e = [v for v in ((r.get("dt") or {}).get("e") or []) if v is not None]
    k = 0
    for i in range(len(e) - 1, 0, -1):
        if e[i] > e[i - 1]:
            k += 1
        else:
            break
    return k, len(e)


def evaluate(sbi, scr, tse, sbi_date):
    """5条件に合う銘柄を、チェック結果つきで返す。"""
    out = []
    for c, b in sbi.items():
        r = scr.get(c)
        if not r or not b.get("price") or not b.get("bps") or not b.get("eps") or not b.get("mcap"):
            continue
        om, ra = r.get("om"), r.get("ra")
        if om is None or ra is None:
            continue
        # 株価: tse-price-db の終値が SBI と同じ日以降ならそちらを使う
        price, pdate, psrc = float(b["price"]), sbi_date, "SBI"
        t = tse.get(c)
        if t and t[0] >= sbi_date:
            pdate, price, psrc = t[0], t[1], "終値"
        k = price / float(b["price"])
        # SBIの株価をそのまま使うときは SBI の PER・PBR(スクリーナーと同じ値)。終値に差し替えたときは計算し直す
        per = b["per"] if psrc == "SBI" and b.get("per") is not None else price / b["eps"]
        pbr = b["pbr"] if psrc == "SBI" and b.get("pbr") is not None else price / b["bps"]
        mc = b["mcap"] * k / 100  # 億円(自己株込み)
        if not (om >= OM_MIN and 0 < per <= PER_MAX and pbr <= PBR_MAX and ra >= ROA_MIN and mc <= MCAP_MAX):
            continue
        # 余裕: 5条件それぞれ、基準の何倍よいか。いちばん小さいものがその銘柄の余裕
        room = {"営業利益率": om / OM_MIN, "PER": PER_MAX / per, "PBR": PBR_MAX / pbr,
                "ROA": ra / ROA_MIN, "時価総額": MCAP_MAX / mc}
        weak = min(room, key=room.get)
        er, nc, og = r.get("er"), r.get("nc"), r.get("og")
        up, ny = eps_streak(r)
        a_ok = er is not None and er >= ER_MIN
        b_ok = nc is not None and nc > 0
        c_ok = ny >= EPS_YEARS and up >= EPS_UP
        d_ok = og is not None and 0 <= og <= OG_MAX
        dt = r.get("dt") or {}
        out.append({
            "c": c, "n": b.get("name") or r["n"], "m": b.get("market") or "",
            "price": round(price, 1), "pdate": pdate, "psrc": psrc,
            "om": r2(om, 4), "per": r2(per, 1), "pbr": r2(pbr), "ra": r2(ra, 4), "mc": r2(mc, 1),
            "room": r2(room[weak], 3), "weak": weak,
            "er": r2(er, 3), "nc": r2(nc, 3), "og": r2(og, 4), "up": up, "ny": ny,
            "sg": r2(r.get("sg"), 4), "dy": r2(b.get("div_yield") / k if b.get("div_yield") else None),
            "fy": (dt.get("y") or [""])[-1],
            "chk": [a_ok, b_ok, c_ok, d_ok], "score": int(a_ok) + int(b_ok) + int(c_ok) + int(d_ok),
        })
    out.sort(key=lambda x: (-x["score"], -(x["room"] or 0)))
    for i, x in enumerate(out, 1):
        x["rank"] = i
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
    """資産バリュー株選出と同じ形のチャート用データ(年末株価・EPS×最高/最低PER・純資産・自社株買い・配当)。"""
    dt = r.get("dt") or {}
    ys, eps, dps, bps, kk = (dt.get(k) or [] for k in ("y", "e", "d", "b", "k"))
    fy_dates = [month_end(y.replace(".", "-")) for y in ys]
    mp = dict(monthly)
    # 年末株価(各年12月の終値)+ 現在値
    p = [[f"{y}-12-31", round(mp[f"{y}-12"], 1)] for y in range(2016, NOW.year) if f"{y}-12" in mp]
    p.append([x["pdate"], x["price"]])
    # 各決算期末の株価 ÷ EPS で過去10年の最高・最低PER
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
        "epsl": [[d, v] for d, v in zip(fy_dates, eps)],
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
    keys = ("c", "n", "price", "om", "per", "pbr", "ra", "mc", "room", "weak", "score", "chk")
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
    top, nxt = cands[:TOP_N], cands[TOP_N:TOP_N + NEXT_N]
    n_full = sum(1 for x in cands if x["score"] == 4)
    dates = sorted({x["pdate"] for x in cands})
    price_date = dates[-1] if dates else sbi_date

    # 履歴: 株価の日付ごとに1件。同じ日にやり直したら上書きする(その日の数字は選んだときのまま残す)
    hist = json.loads(HIST.read_text(encoding="utf-8")) if HIST.exists() else {"entries": []}
    price_src = "終値(東証株価データベース)" if any(x["psrc"] == "終値" for x in cands) else "SBI現在値"
    entry = {
        "date": price_date, "run_at": NOW.strftime("%Y-%m-%d %H:%M"), "price_src": price_src,
        "n_pass": len(cands), "n_full": n_full, "top": [pick(x) for x in top], "next": [pick(x) for x in nxt],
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
    prev_charts = dict(prev.get("chart_by_code", {}))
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
        "cond": COND, "n_pass": len(cands), "n_full": n_full,
        "top": [x["c"] for x in top], "next": [x["c"] for x in nxt],
        "rows": cands, "chart_by_code": charts,
    }
    DATA.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    HIST.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"株価 {price_date}: 5条件に合う {len(cands)}銘柄(チェック全部合格 {n_full})")
    for x in top + nxt:
        print(f"  {x['rank']}. {x['c']} {x['n']} 営業利益率{x['om']:.0%} PER{x['per']} PBR{x['pbr']} "
              f"ROA{x['ra']:.0%} 時価総額{x['mc']}億円 余裕{x['room']}({x['weak']}) チェック{x['score']}/4")
    with open("summary.txt", "w", encoding="utf-8") as f:
        f.write(f"{price_date} " + "・".join(x["n"] for x in top))


if __name__ == "__main__":
    main()
