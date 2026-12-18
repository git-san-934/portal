"""「今日の株式市場」まとめ(ポータルのいちばん上に出す欄)のデータを作る。

ポータル内の各アプリがすでに集めているデータを集めて、中学生にもわかる言葉の
まとめコメントをつけ、../data/summary.json に書き出す。

  日経平均の終値 ........ nikkei-per/data/per_daily.json(日経平均PER アプリ)
                          + Yahoo Finance ^N225(その日の高値・安値と、PER アプリより先に取れたときの終値)
  ドル円 ................ Yahoo Finance USDJPY=X(持ち株チェックと同じ取り方)
                          取れないときは boj-stats/pipeline/data/FM08_FXERD04.csv(日銀統計の新着)
  長期金利(10年国債) .... boj-stats/pipeline/data/MOF_JGB10Y.csv(日銀統計の新着・財務省)
  WTI(原油) ............. Yahoo Finance CL=F
  日経平均VI・信用評価損益率・裁定買い残
                          nikkei-per/data/sentiment.json(日経平均PER アプリの需給データ)

Yahoo Finance に届かないとき(ネットワークの制限など)は、その部分だけ空にして続ける。
GitHub Actions(.github/workflows/update-market-today.yml)が平日 15:30 の大引けのあとに何回か動かす。

  python market-today/scripts/build_summary.py          # summary.json を書き出す
  python market-today/scripts/build_summary.py --check  # 書き出さずに中身を表示するだけ
  python market-today/scripts/build_summary.py --force  # 中身が同じでも書き出す(「今すぐ更新」用)
"""

import csv
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_PATH = ROOT / "market-today" / "data" / "summary.json"
PER_DAILY = ROOT / "nikkei-per" / "data" / "per_daily.json"
SENTIMENT = ROOT / "nikkei-per" / "data" / "sentiment.json"
FX_CSV = ROOT / "boj-stats" / "pipeline" / "data" / "FM08_FXERD04.csv"
JGB_CSV = ROOT / "boj-stats" / "pipeline" / "data" / "MOF_JGB10Y.csv"

JST = timezone(timedelta(hours=9))
CHART_DAYS = 250  # グラフに出す日数(およそ1年。3ヶ月の表示もここから切り出す)
LONG_YEARS = 10  # 長い期間のグラフ(10年)。点が多すぎないよう週ごと(その週の最後の日)にする
WEEKDAYS = "月火水木金土日"


# ---------------------------------------------------------------- 読み込み


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"読めませんでした: {path} ({e})", file=sys.stderr)
        return None


def read_csv(path):
    """date,value の CSV を [(日付, 値)] にする"""
    rows = []
    try:
        with path.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                try:
                    rows.append((r["date"], float(r["value"])))
                except (KeyError, TypeError, ValueError):
                    continue
    except OSError as e:
        print(f"読めませんでした: {path} ({e})", file=sys.stderr)
    return rows


def yahoo(ticker, period="1y"):
    """Yahoo Finance の日足 [(日付, 始値, 高値, 安値, 終値)]。取れないときは []"""
    try:
        import yfinance as yf
    except ImportError:
        print("yfinance が入っていないので Yahoo Finance は使いません", file=sys.stderr)
        return []
    for attempt in range(2):
        try:
            df = yf.download(
                ticker, period=period, interval="1d", auto_adjust=False,
                actions=False, progress=False, threads=False,
            )
        except Exception as e:  # noqa: BLE001 — yfinance は色々な例外を投げる
            print(f"{ticker}: {e}", file=sys.stderr)
            continue
        if df is None or df.empty:
            continue
        if hasattr(df.columns, "levels"):  # 1銘柄でも列が2段になる版がある
            df.columns = df.columns.get_level_values(0)
        out = []
        for idx, r in df.iterrows():
            vals = [r.get(k) for k in ("Open", "High", "Low", "Close")]
            if any(v is None or v != v for v in vals):  # NaN を飛ばす
                continue
            out.append((idx.date().isoformat(), *(float(v) for v in vals)))
        if out:
            return out
    print(f"{ticker}: Yahoo Finance から取れませんでした", file=sys.stderr)
    return []


def yahoo_latest(ticker):
    """Yahoo Finance のいちばん新しい5分足 → (日本時間の日付, "HH:MM", 値)。取れないときは None"""
    try:
        import yfinance as yf
        df = yf.download(ticker, period="5d", interval="5m", auto_adjust=False,
                         actions=False, progress=False, threads=False)
    except Exception as e:  # noqa: BLE001
        print(f"{ticker} 5分足: {e}", file=sys.stderr)
        return None
    if df is None or df.empty:
        return None
    if hasattr(df.columns, "levels"):
        df.columns = df.columns.get_level_values(0)
    close = df["Close"].dropna()
    if close.empty:
        return None
    ts = close.index[-1]
    ts = (ts.tz_localize("UTC") if ts.tzinfo is None else ts).tz_convert("Asia/Tokyo")
    ts = ts + timedelta(minutes=5)  # 5分足の時刻は足の始まりなので、終わりの時刻にする
    return ts.date().isoformat(), ts.strftime("%H:%M"), round(float(close.iloc[-1]), 2)


def with_latest(rows, latest):
    """日足 [(日付, 値)] の最後を、いちばん新しい値に入れかえる → (rows, 日付, 時刻)"""
    if not rows or not latest:
        return rows, (rows[-1][0] if rows else None), None
    d, t, v = latest
    rows = rows[:-1] + [(rows[-1][0], v)]
    return rows, d, t


PER_LINES = (20, 14)  # 日経平均のグラフに点線で重ねる PER の倍率


def per_lines(nk):
    """日経平均のグラフに重ねる「PER が N 倍なら日経平均はいくら」の線。

    1株あたり利益(EPS) = 終値 ÷ PER(加重平均。無い日は指数ベース)を日ごとに出し、× N 倍する。
    PER がまだ出ていない日(Yahoo で先に取れた今日の分など)は、いちばん新しい EPS を使う。
    """
    per = read_json(PER_DAILY) or {}
    eps, pers = {}, {}
    for r in per.get("rows", []):
        p = r.get("weighted") or r.get("index_based")
        if r.get("close") and p:
            eps[r["date"]] = float(r["close"]) / float(p)
            pers[r["date"]] = float(p)
    if not eps:
        return {}
    first = eps[min(eps)]
    last, series = None, []
    for d, _ in nk:
        last = eps.get(d, last)
        series.append(last if last is not None else first)
    out = {f"per{n}": [round(e * n) for e in series] for n in PER_LINES}
    # 過去1年(いちばん新しい PER の日から365日)の PER の平均。その倍率なら日経平均はいくら、の線
    newest = date.fromisoformat(max(pers))
    year = [p for d, p in pers.items() if date.fromisoformat(d) > newest - timedelta(days=365)]
    avg = round(sum(year) / len(year), 1)
    out["per_avg"] = [round(e * avg) for e in series]
    out["per_avg_x"] = avg
    return out


def weekly_floor(rows, years=LONG_YEARS):
    """最後の years 年より前を捨てる(日足のまま)"""
    if not rows:
        return rows
    last = date.fromisoformat(rows[-1][0])
    start = (last - timedelta(days=round(365.25 * years))).isoformat()
    return [r for r in rows if r[0] >= start]


def weekly(rows, years=LONG_YEARS):
    """[(日付, 値)] の最後の years 年ぶんを、週ごと(その週の最後の日)にする"""
    if not rows:
        return []
    last = date.fromisoformat(rows[-1][0])
    start = (last - timedelta(days=round(365.25 * years))).isoformat()
    out, prev = [], None
    for d, v in rows:
        if d < start:
            continue
        wk = date.fromisoformat(d).isocalendar()[:2]
        if out and wk == prev:
            out[-1] = (d, v)
        else:
            out.append((d, v))
        prev = wk
    return out


def chart(rows, with_per=False):
    c = {"dates": [d for d, _ in rows], "values": [v for _, v in rows]}
    if with_per:
        c.update(per_lines(rows))
    return c


# ---------------------------------------------------------------- 言葉づくり


def jdate(iso, base=None):
    """2026-12-10 → 12月10日(木)。base(最新日)と年がちがうときは年もつける"""
    d = date.fromisoformat(iso)
    y = f"{d.year}年" if base and base[:4] != iso[:4] else ""
    return f"{y}{d.month}月{d.day}日({WEEKDAYS[d.weekday()]})"


def yen(v):
    return f"{v:,.0f}円"


def direction(diff, flat):
    if diff is None:
        return "none"
    if abs(diff) <= flat:
        return "flat"
    return "up" if diff > 0 else "down"


def size_word(pct):
    """変化率(%)の大きさを、ことばにする"""
    a = abs(pct)
    if a < 0.3:
        return "ほんの少し"
    if a < 1:
        return "少し"
    if a < 2:
        return ""
    if a < 4:
        return "大きく"
    return "とても大きく"


def pair(rows):
    """[(日付, 値)] から (最新日, 最新値, 前の値)"""
    if not rows:
        return None, None, None
    d, v = rows[-1]
    prev = rows[-2][1] if len(rows) >= 2 else None
    return d, v, prev


# ---------------------------------------------------------------- 各データ


def nikkei_series():
    """日経平均の終値 [(日付, 終値)](10年ぶん)と、最新日の (高値, 安値)"""
    per = read_json(PER_DAILY) or {}
    rows = [(r["date"], float(r["close"])) for r in per.get("rows", []) if r.get("close")]
    ohlc = yahoo("^N225")
    hl = {}
    if ohlc:
        hl = {d: (h, l) for d, _o, h, l, _c in ohlc}
        last = rows[-1][0] if rows else ""
        # PER アプリより先に Yahoo に今日の終値が載っていれば、それを足す
        for d, _o, _h, _l, c in ohlc:
            if d > last:
                rows.append((d, round(c, 2)))
    rows = weekly_floor(rows)
    high_low = hl.get(rows[-1][0]) if rows else None
    # 何時の数字か: 取引時間中(15:30 まで)に作ったときは Yahoo の最新の値と時刻、引けたあとは終値(15:30)
    when = "15:30"
    now = datetime.now(JST)
    if rows and rows[-1][0] == now.date().isoformat() and now.strftime("%H:%M") < "15:30":
        latest = yahoo_latest("^N225")
        if latest and latest[0] == rows[-1][0]:
            rows[-1] = (rows[-1][0], latest[2])
            when = latest[1]
    return rows, high_low, when


def usdjpy_series():
    """→ (rows, 出どころ, 日本時間の日付, 時刻)"""
    rows = [(d, round(c, 2)) for d, _o, _h, _l, c in yahoo("USDJPY=X", period=f"{LONG_YEARS}y")]
    if len(rows) >= 20:
        rows, d, t = with_latest(rows, yahoo_latest("USDJPY=X"))
        return rows, "Yahoo Finance(持ち株チェックと同じ)", d, t
    rows = weekly_floor(read_csv(FX_CSV))
    return rows, "日本銀行 ドル円スポット17時(日銀統計の新着)", (rows[-1][0] if rows else None), "17:00"


def wti_series():
    """→ (rows, 日本時間の日付, 時刻)"""
    rows = [(d, round(c, 2)) for d, _o, _h, _l, c in yahoo("CL=F", period="1mo")]
    return with_latest(rows, yahoo_latest("CL=F"))


def sentiment_rows(sent, key, pick=None):
    data = (sent or {}).get(key) or {}
    rows = []
    for d in sorted(data):
        v = data[d]
        if pick is not None:
            v = v[pick] if isinstance(v, list) and len(v) > pick else None
        if isinstance(v, (int, float)):
            rows.append((d, float(v)))
    return rows


# ---------------------------------------------------------------- まとめ


def build():
    nk_all, nk_hl, nk_time = nikkei_series()
    fx_all, fx_src, fx_date, fx_time = usdjpy_series()
    nk, fx = nk_all[-CHART_DAYS:], fx_all[-CHART_DAYS:]  # コメントとふだんのグラフは1年ぶん
    jgb = read_csv(JGB_CSV)
    wti, wti_date, wti_time = wti_series()
    sent = read_json(SENTIMENT)
    vi = sentiment_rows(sent, "vi")
    hyoka = sentiment_rows(sent, "hyoka")
    arb = sentiment_rows(sent, "arbitrage", pick=1)

    if not nk:
        raise SystemExit("日経平均のデータがないので作れません")

    indicators = []
    comments = []

    def add(topic, text):
        comments.append({"topic": topic, "text": text})

    # --- 日経平均
    nd, nv, np_ = pair(nk)
    ndiff = nv - np_ if np_ else None
    npct = ndiff / np_ * 100 if np_ else None
    ndir = direction(ndiff, 0)
    indicators.append({
        "key": "nikkei", "name": "日経平均株価", "date": nd, "time": nk_time,
        "value": f"{nv:,.2f}円",
        "change": f"{ndiff:+,.0f}円" if ndiff is not None else "",
        "change_pct": f"{npct:+.2f}%" if npct is not None else "",
        "dir": ndir, "per": "前の日から",
        "easy": "日本を代表する225社の株価をまとめた数字。日本の株の「体温計」",
    })
    if ndiff is not None:
        verb = "上がりました" if ndiff > 0 else "下がりました" if ndiff < 0 else "変わりませんでした"
        sw = size_word(npct)
        headline = f"日経平均は前の日より{abs(ndiff):,.0f}円、{sw}{verb}" if ndiff else f"日経平均は{verb}"
        c = f"日経平均株価は {yen(nv)} で、前の日より {abs(ndiff):,.0f}円({abs(npct):.2f}%)、{sw}{verb}。"
        if nk_hl:
            up = nk_hl[0] - np_
            dn = nk_hl[1] - np_
            if up > 0 and dn < 0:
                c += (f"1日の中では、いちばん高いときに前の日より {up:,.0f}円高く、"
                      f"いちばん安いときに {-dn:,.0f}円安くなり、上がったり下がったり忙しい1日でした。")
            elif up > 0:
                c += f"1日の中では、いちばん高いときに前の日より {up:,.0f}円高くなりました。"
            else:
                c += f"1日の中では、いちばん安いときに前の日より {-dn:,.0f}円安くなりました。"
        add("nikkei", c)
    else:
        headline = f"日経平均は {yen(nv)}"
    hi_d, hi_v = max(nk, key=lambda r: r[1])
    lo_d, lo_v = min(nk, key=lambda r: r[1])
    from_hi = (nv / hi_v - 1) * 100
    if from_hi > -1:
        add("nikkei", f"この1年でいちばん高い水準({jdate(hi_d, nd)}の {yen(hi_v)})のあたりにいます。")
    else:
        add("nikkei",
            f"この1年でいちばん高かったのは {jdate(hi_d, nd)} の {yen(hi_v)} で、今はそこから {abs(from_hi):.0f}% 下にいます。"
            f"いちばん安かった {jdate(lo_d, nd)} の {yen(lo_v)} よりは {(nv / lo_v - 1) * 100:.0f}% 上です。"
        )

    # --- ドル円
    fd, fv, fp = pair(fx)
    if fv is not None:
        fdiff = fv - fp if fp else None
        fdir = direction(fdiff, 0.05)
        indicators.append({
            "key": "usdjpy", "name": "ドル円", "date": fx_date or fd, "time": fx_time,
            "value": f"{fv:,.2f}円",
            "change": f"{fdiff:+.2f}円" if fdiff is not None else "",
            "change_pct": f"{fdiff / fp * 100:+.2f}%" if fdiff is not None else "",
            "dir": fdir, "per": "前の日から",
            "easy": "1ドルを買うのに何円いるか。数字が大きくなると「円安」",
        })
        if fdir == "up":
            add("usdjpy",
                f"ドル円は1ドル={fv:.2f}円で、前の日より {fdiff:.2f}円 円安になりました。"
                "円安になると、外国から買うもの(ガソリンや食べ物など)は高くなりやすく、外国にものを売る会社にはうれしい動きです。"
            )
        elif fdir == "down":
            add("usdjpy",
                f"ドル円は1ドル={fv:.2f}円で、前の日より {-fdiff:.2f}円 円高になりました。"
                "円高になると、外国から買うものは安くなりやすく、外国にものを売る会社には少し苦しい動きです。"
            )
        elif fdiff is not None:
            add("usdjpy", f"ドル円は1ドル={fv:.2f}円で、前の日からほとんど動きませんでした。")

    # --- 長期金利
    jd, jv, jp = pair(jgb)
    if jv is not None:
        jdiff = jv - jp if jp is not None else None
        indicators.append({
            "key": "jgb10", "name": "長期金利(10年)", "date": jd, "time": None, "asof": "終値",
            "value": f"{jv:.3f}%",
            "change": f"{jdiff:+.3f}%" if jdiff is not None else "", "change_pct": "",
            "dir": direction(jdiff, 0.0005), "per": "前の日から",
            "easy": "国が10年間お金を借りるときの利息。上がると住宅ローンなども高くなりやすい",
        })

    # --- WTI
    wd, wv, wp = pair(wti)
    if wv is not None:
        wdiff = wv - wp if wp else None
        indicators.append({
            "key": "wti", "name": "原油(WTI)", "date": wti_date or wd, "time": wti_time,
            "value": f"{wv:.2f}ドル",
            "change": f"{wdiff:+.2f}ドル" if wdiff is not None else "",
            "change_pct": f"{wdiff / wp * 100:+.2f}%" if wdiff is not None else "",
            "dir": direction(wdiff, 0.005), "per": "前の日から",
            "easy": "アメリカの原油(ガソリンのもと)1たる(約159L)の値段",
        })

    # --- 日経平均VI
    vd, vv, vp = pair(vi)
    if vv is not None:
        vdiff = vv - vp if vp is not None else None
        indicators.append({
            "key": "vi", "name": "日経平均VI", "date": vd, "time": None, "asof": "終値",
            "value": f"{vv:.1f}",
            "change": f"{vdiff:+.1f}" if vdiff is not None else "", "change_pct": "",
            "dir": direction(vdiff, 0.05), "per": "前の日から",
            "easy": "投資家の「こわがり度」。20くらいがふつう、30をこえるとかなり不安",
        })
        if vv >= 30:
            mood = "30をこえていて、投資家はかなりこわがっています。値動きが大きくなりやすい時です"
        elif vv >= 25:
            mood = "ふつう(20くらい)より高く、投資家は少し不安な気持ちです"
        elif vv >= 18:
            mood = "ふつうくらいで、投資家はおちついています"
        else:
            mood = "低く、投資家は安心しきっています"
        add("vi", f"投資家の「こわがり度」を表す日経平均VIは {vv:.1f} で、{mood}。")

    # --- 信用評価損益率
    hd, hv, hp = pair(hyoka)
    if hv is not None:
        hdiff = hv - hp if hp is not None else None
        indicators.append({
            "key": "hyoka", "name": "信用評価損益率", "date": hd, "time": None, "asof": "時点(週1回)",
            "value": f"{hv:.1f}%",
            "change": f"{hdiff:+.1f}%" if hdiff is not None else "", "change_pct": "",
            "dir": direction(hdiff, 0.05), "per": "前の週から",
            "easy": "お金を借りて株を買った人が、今どれくらい損しているか。−20%近くは「売りが出つくしやすい」",
        })
        if hv <= -20:
            add("hyoka", f"お金を借りて株を買った人たちは平均で {abs(hv):.0f}% 損をしていて、売りたい人が出つくして、下げ止まりやすいと言われる水準です。")
        elif hv <= -10:
            add("hyoka", f"お金を借りて株を買った人たちは平均で {abs(hv):.0f}% 損をしています(週に1回の数字)。")

    # --- 裁定買い残
    ad, av, ap = pair(arb)
    if av is not None:
        adiff = av - ap if ap is not None else None
        indicators.append({
            "key": "arbitrage", "name": "裁定買い残", "date": ad, "time": None, "asof": "時点",
            "value": f"{av / 100000:.2f}億株",
            "change": f"{adiff / 10:+,.0f}万株" if adiff is not None else "", "change_pct": "",
            "dir": direction(adiff, 0), "per": "前の日から",
            "easy": "先物と株の値段の差を使う取引で買われている株の量。多いほど、あとで売りが出やすい",
        })


    return {
        "generated_at": datetime.now(JST).strftime("%Y-%m-%dT%H:%M+09:00"),
        "market_date": nd,
        "market_time": nk_time,
        "market_date_label": jdate(nd),
        "headline": headline,
        "comments": comments,
        "indicators": indicators,
        # nikkei/usdjpy は日ごとの1年ぶん(3ヶ月の表示もここから)、*_10y は週ごとの10年ぶん
        "charts": {
            "nikkei": chart(nk, with_per=True),
            "usdjpy": chart(fx),
            "nikkei_10y": chart(weekly(nk_all), with_per=True),
            "usdjpy_10y": chart(weekly(fx_all)),
        },
        "sources": [
            "日経平均: 日経平均PER アプリ(日経平均プロフィル)・Yahoo Finance",
            "PER20倍・14倍の線: 日経平均プロフィルの PER(加重平均)から 1株あたり利益 = 終値 ÷ PER を出し、×20・×14 した値",
            "PER1年平均の線: 過去1年の PER(加重平均)を平均した倍率 × 1株あたり利益",
            f"ドル円: {fx_src}",
            "長期金利: 財務省 国債金利情報(日銀統計の新着)",
            "原油(WTI): Yahoo Finance",
            "日経平均VI・信用評価損益率・裁定買い残: 日経平均PER アプリの需給データ(日本取引所グループほか)",
        ],
        "note": "まとめコメントは数字から自動で作っています。投資の判断はご自分でお願いします。",
    }


def main():
    out = build()
    if "--check" in sys.argv:
        print(json.dumps({k: v for k, v in out.items() if k != "charts"}, ensure_ascii=False, indent=1))
        return
    old = read_json(OUT_PATH) if OUT_PATH.exists() else None
    # --force(「今すぐ更新」から): 数字が同じでも更新時刻を入れて書き出す(ページが「できた」とわかるように)
    if "--force" not in sys.argv and old and {k: v for k, v in old.items() if k != "generated_at"} == {
        k: v for k, v in out.items() if k != "generated_at"
    }:
        print("中身に変化なし。書き出しません")
        return
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"書き出しました: {OUT_PATH} ({out['market_date']})")


if __name__ == "__main__":
    main()
