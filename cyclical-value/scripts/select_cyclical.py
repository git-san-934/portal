"""シクリカルバリュー株の候補を選び直し、選んだ銘柄のチャートを作って ../data/latest.json を書く。

GitHub Actions(.github/workflows/update-cyclical-value.yml)から平日の取引終了後に定期実行される。
SBIスクリーナーの CSV を取り込んだ直後と、ページの「今すぐ更新」からも起動する。

資産バリュー株選出(asset-value/)と同じ作り。ちがうのは、最後の3銘柄を機械で決めず、
人(または Claude)が「黒字に戻る根拠」を調べて data/picks.json に書く点。
本(PART4 シクリカルバリュー株投資)が「黒字に戻る理由を説明できるときだけ買う」としているため。
このスクリプトは、その下調べになる「ふるい」と、選んだ銘柄のチャートを毎回最新のデータで作り直し、
株価の日付ごとに data/history.json へ「その日の3銘柄と次点」を残す(資産バリュー株選出と同じ)。

材料:
- 株価・時価総額・配当利回り・信用残: sbi-screener/data/latest.json(SBI証券のスクリーナー)
- 終値: tse-price-db の data/latest.json(Yahoo Finance)。SBIのデータより新しいか同じ日ならその終値を使う
- 10期の EPS・配当・BPS・自己資本比率: float-screen/data/screen.json(有価証券報告書)
- 業種(東証33業種): JPX の上場銘柄一覧(stock-yukasyouken-jigyou の screen/jpx_list.csv、だめなら JPX の data_j.xls)。
  取れなかったときは前回の data/sectors.json を使う
- チャートの年末株価: yfinance(Yahoo Finance)。取れなかったときは前回のチャートを残す

ふるい(本の「銘柄の探し方」のうち、数字でわかるところ):
1. 昔からある、景気で利益が上下する業種(OLD_SECTORS)
2. 10期のうち赤字が1期以上、黒字が3期以上(赤字と黒字をくり返している)
3. 直近の期の EPS が10期の最高の 1/3 以下(いま景気の谷にいる)
並べ方: 次の3つのチェックの合格数が多い順、同じなら「戻ったときの値上がり余地」が大きい順
   A: いま赤字(直近の期の EPS がマイナス)
   B: 戻れば2倍以上(10期の最高 EPS × TARGET_PER ÷ 株価 が 2 以上)
   C: つぶれにくい(自己資本比率 40%以上)

環境変数 TSE_PRICE_URL / SKIP_PRICES / SKIP_TSE / SKIP_SECTORS / SBI_PATH でテスト用に差し替えられる
(SBI_PATH に sbi-screener/data/history/日付.json を渡すと、その日の履歴を作り直せる)。
"""

import csv
import importlib.util
import io
import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "cyclical-value"
DATA = APP / "data"
OUT = DATA / "latest.json"
PICKS = DATA / "picks.json"
HIST = DATA / "history.json"
SECTORS = DATA / "sectors.json"
SBI = Path(os.environ.get("SBI_PATH") or ROOT / "sbi-screener" / "data" / "latest.json")
SBI_HIST = ROOT / "sbi-screener" / "data" / "history"
SCREEN = ROOT / "float-screen" / "data" / "screen.json"
TSE_PRICE_URL = os.environ.get(
    "TSE_PRICE_URL", "https://raw.githubusercontent.com/git-san-934/tse-price-db/main/data/latest.json"
)
# 業種(東証33業種)は、銘柄スクリーニング(float-screen)のデータを作るときに JPX から取っている一覧を使う。
# 読めなければ JPX の data_j.xls を直接取る
JPX_LIST_URL = os.environ.get(
    "JPX_LIST_URL",
    "https://raw.githubusercontent.com/git-san-934/stock-yukasyouken-jigyou/claude/stock-screen/screen/jpx_list.csv",
)
JPX_URL = "https://www.jpx.co.jp/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_j.xls"
JST = timezone(timedelta(hours=9))
NOW = datetime.now(JST)

# 収益バリュー株選出(earnings-value/)と同じ形のチャート(EPS×最高/最低PER・純資産・自社株買い)も、
# 銘柄ごとに2つめのチャートとして出す。データの作り方は向こうの build_chart をそのまま使う
_spec = importlib.util.spec_from_file_location("select_earnings", ROOT / "earnings-value" / "scripts" / "select_earnings.py")
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)

# 本に出てくる「昔からある、どの会社でも中身があまり変わらない(コモディティ)」業界と、
# 景気の波で利益が大きく上下する業界(東証33業種の名前)
OLD_SECTORS = {
    "水産・農林業", "鉱業", "建設業", "繊維製品", "パルプ・紙", "化学", "石油・石炭製品", "ゴム製品",
    "ガラス・土石製品", "鉄鋼", "非鉄金属", "金属製品", "機械", "輸送用機器", "電気・ガス業",
    "海運業", "卸売業",
}
LOSS_MIN, PROFIT_MIN = 1, 3  # 10期で赤字が何期以上・黒字が何期以上あればくり返しとみるか
TROUGH = 1 / 3  # 直近の EPS が10期の最高の何倍以下なら「谷」とみるか
TARGET_PER = 8  # 目標株価 = 10期の最高 EPS × この PER(好調なときは利益がふくらむので低めに見る。本の名村造船所は5倍)
UPSIDE_OK = 2.0  # B: 目標株価が今の株価の何倍以上なら合格か
SPIKE = 3  # 最高 EPS が2番目のこの倍より大きいときは、一回きりの利益とみて2番目を使う
ER_OK = 0.40  # C: 自己資本比率がいくつ以上なら合格か
NEXT_N = 3  # 履歴に残す「ふるいの上位(選んだ銘柄を除く)」の数
COND = "昔からある景気に左右される業種・10期で赤字1回以上と黒字3回以上・直近のEPSが10期の最高の1/3以下"


def load_json(src):
    if str(src).startswith("http"):
        req = urllib.request.Request(str(src), headers={"User-Agent": "portal-cyclical-value"})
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


def _sector_map(rows):
    m = {}
    for code, sec in rows:
        code, sec = str(code).strip(), str(sec).strip()
        if sec not in ("-", "", "nan"):
            m[code] = sec
    return m


def load_sectors(sbi):
    """銘柄コード → 東証33業種。JPX の上場銘柄一覧を取り直し、だめなら前回の sectors.json、それもなければ SBI の業種列。"""
    prev = json.loads(SECTORS.read_text(encoding="utf-8")) if SECTORS.exists() else {}
    if not os.environ.get("SKIP_SECTORS"):
        for name, url in (("銘柄スクリーニングの JPX 一覧", JPX_LIST_URL), ("JPX の data_j.xls", JPX_URL)):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 portal-cyclical-value"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    raw = r.read()
                if url.endswith(".csv"):
                    rd = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
                    m = _sector_map((row["コード"], row["33業種区分"]) for row in rd)
                else:
                    import pandas as pd

                    df = pd.read_excel(io.BytesIO(raw), dtype=str)
                    m = _sector_map(zip(df["コード"], df["33業種区分"]))
                if len(m) > 1000:
                    doc = {"updated": NOW.strftime("%Y-%m-%d"), "source": name, "map": m}
                    SECTORS.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                    print(f"業種: {name}から {len(m)}銘柄")
                    return m, doc["updated"]
            except Exception as e:
                print(f"{name}を取れませんでした: {e}", file=sys.stderr)
    if prev.get("map"):
        print(f"業種: 前回の sectors.json ({prev.get('updated')}) を使います")
        return prev["map"], prev.get("updated")
    m = {c: b["sector"] for c, b in sbi.items() if b.get("sector")}
    if m:
        print(f"業種: SBI の業種列 {len(m)}銘柄")
        return m, "SBI"
    print("業種がわからないので、業種のふるいを外します", file=sys.stderr)
    return {}, None


def r2(v, n=2):
    return None if v is None else round(v, n)


def cur_price(c, b, tse, sbi_date):
    """今の株価(SBI。東証株価データベースの終値が同じ日以降ならそちら)。"""
    price, pdate, psrc = float(b["price"]), sbi_date, "SBI"
    t = tse.get(c)
    if t and t[0] >= sbi_date:
        pdate, price, psrc = t[0], t[1], "終値"
    return price, pdate, psrc


def best_eps(e):
    """10期の最高 EPS。1期だけとび抜けている(2番目の SPIKE 倍より大きい)ときは、一回きりの利益とみて2番目を使う。"""
    pos = sorted((v for v in e if v is not None and v > 0), reverse=True)
    if not pos:
        return 0
    if len(pos) >= 2 and pos[0] > pos[1] * SPIKE:
        return pos[1]
    return pos[0]


def evaluate(sbi, scr, tse, sbi_date, sectors):
    """ふるいに残った銘柄を、チェック結果つきで返す。"""
    out = []
    for c, b in sbi.items():
        r = scr.get(c)
        if not r or not b.get("price"):
            continue
        sec = sectors.get(c)
        if sectors and sec not in OLD_SECTORS:
            continue
        e = (r.get("dt") or {}).get("e") or []
        if len(e) < 6 or any(v is None for v in e):
            continue
        neg, pos, mx, last = sum(v < 0 for v in e), sum(v > 0 for v in e), best_eps(e), e[-1]
        if neg < LOSS_MIN or pos < PROFIT_MIN or mx <= 0 or last > mx * TROUGH:
            continue
        streak = 0
        for v in reversed(e):
            if v >= 0:
                break
            streak += 1
        price, pdate, psrc = cur_price(c, b, tse, sbi_date)
        k = price / float(b["price"])
        target = mx * TARGET_PER
        up = target / price
        er = r.get("er")
        bps = b.get("bps") or r.get("bps")  # 赤字の会社は SBI に BPS が無いことがあるので有報の値で補う
        bps = bps if bps and bps > 0 else None
        a_ok, b_ok, c_ok = last < 0, up >= UPSIDE_OK, er is not None and er >= ER_OK
        dt = r.get("dt") or {}
        out.append({
            "c": c, "n": b.get("name") or r["n"], "m": b.get("market") or "", "sec": sec or "",
            "price": round(price, 1), "pdate": pdate, "psrc": psrc,
            "eps": r2(last, 1), "eps_max": r2(mx, 1), "loss": neg, "streak": streak,
            "target": round(target), "up": r2(up), "er": r2(er, 3),
            "pbr": r2(price / bps) if bps else None,
            "dy": r2(b.get("div_yield") / k if b.get("div_yield") else None),
            "mc": r2(b["mcap"] * k / 100, 1) if b.get("mcap") else None,  # 億円
            "fy": (dt.get("y") or [""])[-1],
            "chk": [a_ok, b_ok, c_ok], "score": int(a_ok) + int(b_ok) + int(c_ok),
        })
    out.sort(key=lambda x: (-x["score"], -min(x["streak"], 2), -x["up"]))
    for i, x in enumerate(out, 1):
        x["rank"] = i
    return out


def fetch_month_prices(codes):
    """銘柄コード → [(年-月, 月末終値)](株式分割調整済み・配当調整なし)。"""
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


def build_ev_chart(c, name, price, pdate, mc, r, monthly, bps):
    """収益バリュー株選出と同じ形のチャート用データ(年末株価・EPS×最高/最低PER・純資産・自社株買い・配当)。
    信用残は1つめのチャートの下に出すので入れない。赤字の期は EPS×PER の線が途切れる。"""
    x = {"c": c, "n": name, "mc": mc, "pdate": pdate, "price": round(price, 1)}
    ch = ev.build_chart(x, r, monthly, bps or 0, None)
    if not bps:  # 今の BPS がわからないときは、純資産の線の右端(現在)を付けない
        ch["bps"] = ch["bps"][:-1]
    for k in ("margin", "epsl", "eps", "mc"):
        ch.pop(k, None)
    return ch


def build_chart(c, name, price, pdate, mc, r, monthly, margin, sales, bps=None):
    """年末株価・決算期ごとの EPS(棒)・目標株価・配当のチャート用データ。
    ev に収益バリュー株選出と同じ形のチャート用データ(build_ev_chart)も入れる。"""
    dt = r.get("dt") or {}
    ys, eps, dps = (dt.get(k) or [] for k in ("y", "e", "d"))
    fy_dates = [month_end(y.replace(".", "-")) for y in ys]
    mp = dict(monthly)
    p = [[f"{y}-12-31", round(mp[f"{y}-12"], 1)] for y in range(2016, NOW.year) if f"{y}-12" in mp]
    p.append([pdate, round(price, 1)])
    # 決算期末の株価 ÷ EPS で、黒字の年の PER の範囲(参考)
    pers = [mp[d[:7]] / e for d, e in zip(fy_dates, eps) if mp.get(d[:7]) and e and e > 0]
    mx = best_eps(eps) or None
    target = round(mx * TARGET_PER) if mx and mx > 0 else None
    note = []
    if not monthly:
        note.append("過去の株価を取れなかったため、現在値だけ表示")
    return {
        "c": c, "n": name, "mc": mc, "p": p, "cur": round(price, 1), "pdate": pdate,
        "eps": [[d, None if v is None else round(v, 1)] for d, v in zip(fy_dates, eps)],
        "dps": [[d, v] for d, v in zip(fy_dates, dps)],
        "eps_max": r2(mx, 1), "target": target, "target_per": TARGET_PER,
        "up": r2(target / price) if target else None,
        "per_lo": r2(min(pers)) if pers else None, "per_hi": r2(max(pers)) if pers else None,
        "psr": r2(mc / sales) if mc and sales else None, "sales": sales,
        "margin": margin, "note": note,
        "ev": build_ev_chart(c, name, price, pdate, mc, r, monthly, bps),
    }


def main():
    prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    picks = json.loads(PICKS.read_text(encoding="utf-8")) if PICKS.exists() else {"entries": []}
    sbi_doc = load_json(SBI)
    sbi = sbi_rows(sbi_doc)
    sbi_date = sbi_doc["as_of"]
    screen = load_json(SCREEN)
    scr = {r["c"]: r for r in screen["rows"]}
    tse = load_tse()
    sectors, sec_updated = load_sectors(sbi)

    cands = evaluate(sbi, scr, tse, sbi_date, sectors)
    dates = sorted({x["pdate"] for x in cands})
    price_date = dates[-1] if dates else sbi_date
    price_src = "終値(東証株価データベース)" if any(x["psrc"] == "終値" for x in cands) else "SBI現在値"

    # 選んだ銘柄(picks.json の全期間)のチャートを、毎回最新のデータで作り直す
    entries = sorted(picks.get("entries", []), key=lambda e: e["date"], reverse=True)
    top = [x["c"] for x in entries[0]["picks"]] if entries else []
    sales_of = {}
    codes = []
    for e in entries:
        for x in e["picks"]:
            if x["c"] not in codes:
                codes.append(x["c"])
            sales_of.setdefault(x["c"], x.get("sales"))  # 新しい項目の売上高(億円)を優先
    monthly = fetch_month_prices(codes)
    prev_charts = prev.get("chart_by_code", {})
    charts = {}
    for c in codes:
        b, r, pc = sbi.get(c), scr.get(c), prev_charts.get(c)
        if not b or not b.get("price") or not r:
            if pc:  # 今のデータに無い(上場廃止など)ときは前回のチャートを残す
                charts[c] = dict(pc, stale=True)
            continue
        price, pdate, _ = cur_price(c, b, tse, sbi_date)
        mc = round(b["mcap"] * price / float(b["price"]) / 100, 1) if b.get("mcap") else None
        if c not in monthly and pc and len(pc["p"]) > 1:
            # 年末株価を取れなかったら、前回のチャートに現在値だけ差し替える
            ch = dict(pc)
            ch["p"] = ch["p"][:-1] + [[pdate, round(price, 1)]]
            ch.update(cur=round(price, 1), pdate=pdate, mc=mc, margin=margin_of(c, sbi, sbi_date))
            ch["up"] = r2(ch["target"] / price) if ch.get("target") else None
            ch["psr"] = r2(mc / ch["sales"]) if mc and ch.get("sales") else None
            if ch.get("ev"):
                e = dict(ch["ev"])
                e["p"] = e["p"][:-1] + [[pdate, round(price, 1)]]
                e["cur"] = round(price, 1)
                e["dev"] = round(price / e["line"] - 1, 4) if e.get("line") else None
                ch["ev"] = e
            ch.pop("stale", None)
            charts[c] = ch
            continue
        charts[c] = build_chart(c, b.get("name") or r["n"], price, pdate, mc, r, monthly.get(c, []),
                                margin_of(c, sbi, sbi_date), sales_of.get(c),
                                bps=b.get("bps") or ((r.get("dt") or {}).get("b") or [None])[-1])
        charts[c]["sec"] = sectors.get(c, "")

    # 履歴: 株価の日付ごとに1件(資産バリュー株選出と同じ)。同じ日にやり直したら上書きする。
    # その日に持っている3銘柄(picks.json のいちばん新しい項目)の、その日の株価・目標までの余地と、
    # ふるいの上位(選んだ銘柄を除く)を次点として残す
    by_c = {x["c"]: x for x in cands}
    hist = json.loads(HIST.read_text(encoding="utf-8")) if HIST.exists() else {"entries": []}
    cur_entry = next((e for e in entries if e["date"] <= price_date), entries[-1] if entries else None)
    held = []
    for x in (cur_entry["picks"] if cur_entry else []):
        ch, b = charts.get(x["c"]), sbi.get(x["c"])
        if not ch or ch.get("stale"):
            continue
        price = ch["cur"]
        held.append({
            "c": x["c"], "n": x["n"], "price": price, "target": ch.get("target"),
            "up": r2(ch["target"] / price) if ch.get("target") else None, "psr": ch.get("psr"),
            "picked": cur_entry["date"], "picked_price": x["price"],
            "score": by_c[x["c"]]["score"] if x["c"] in by_c else None,
            "rank": by_c[x["c"]]["rank"] if x["c"] in by_c else None,
        })
    nxt = [{"c": x["c"], "n": x["n"], "price": x["price"], "target": x["target"], "up": x["up"],
            "score": x["score"], "rank": x["rank"], "sec": x["sec"]}
           for x in cands if x["c"] not in {h["c"] for h in held}][:NEXT_N]
    if held:
        entry = {"date": price_date, "run_at": NOW.strftime("%Y-%m-%d %H:%M"), "price_src": price_src,
                 "n_pass": len(cands), "picked": cur_entry["date"], "top": held, "next": nxt}
        hist["entries"] = [e for e in hist["entries"] if e["date"] != price_date] + [entry]
        hist["entries"].sort(key=lambda e: e["date"], reverse=True)
        HIST.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")

    doc = {
        "updated": NOW.strftime("%Y-%m-%d %H:%M"),
        "price_date": price_date, "price_src": price_src,
        "sbi_as_of": sbi_date, "sbi_uploaded": sbi_doc.get("uploaded_at"),
        "screen_updated": screen.get("updated"), "fy_range": screen.get("fy_range"),
        "sectors_updated": sec_updated, "cond": COND if sectors else COND.split("・", 1)[1] + "(業種はわからず未確認)",
        "target_per": TARGET_PER, "n_pass": len(cands),
        "top": top, "rows": cands, "chart_by_code": charts,
    }
    DATA.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    print(f"株価 {price_date}: ふるいに残ったのは {len(cands)}銘柄")
    for x in cands[:10]:
        print(f"  {x['rank']}. {x['c']} {x['n']} [{x['sec']}] EPS {x['eps']}(最高 {x['eps_max']}) "
              f"目標 {x['target']}円 余地 {x['up']}倍 自己資本 {x['er']} チェック {x['score']}/3")
    names = [charts[c]["n"] for c in top if c in charts]
    with open("summary.txt", "w", encoding="utf-8") as f:
        f.write(f"{price_date} " + "・".join(names))


if __name__ == "__main__":
    main()
