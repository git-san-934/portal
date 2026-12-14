"""49社チャート(growth.html)の現在値を yfinance(Yahoo Finance)の最新の終値に差し替え、
../data/growth_charts.json を書き直す。

差し替えるもの(銘柄ごと):
- cur(現在値)と p の最後の点(チャートの右端)
- b の最後の点の日付(EPS×最高/最低PER の線を右端まで延ばしている点)
- mc(時価総額、億円): 株価の変化率をそのまま掛ける(株数は変わらない前提)
- dev(最低PER線からの乖離率): cur ÷ line − 1
年をまたいだときは、前の年の最後の終値を「年末終値」の点として残す。
最後に dev の低い順(赤字で dev が無い銘柄は最後)に並べ直す。

EPS・PER・自社株買い額・配当は決算で変わるもので、ここでは触らない。
前回の日付より後に株式分割・併合があった銘柄は、過去の株価・EPS との基準がずれるため更新せずに残す。

GitHub Actions(.github/workflows/update-growth-prices.yml)から実行される。
半分以上の銘柄が取れないときはファイルを書き換えずに終了コード1で終わる。
`--check` を付けると取得と計算だけ行い、ファイルは書き換えない。
"""

import json
import math
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf

PATH = Path(__file__).resolve().parent.parent / "data" / "growth_charts.json"
JST = timezone(timedelta(hours=9))
CHECK = "--check" in sys.argv


def column(df, ticker, name):
    try:
        s = df[ticker][name] if isinstance(df.columns, pd.MultiIndex) else df[name]
    except KeyError:
        return None
    return s.dropna()


def main():
    d = json.loads(PATH.read_text(encoding="utf-8"))
    rows = d["rows"]
    last_dates = [date.fromisoformat(r["p"][-1][0]) for r in rows if r.get("p")]
    start = min(last_dates, default=date.today() - timedelta(days=30)) - timedelta(days=5)
    tickers = [f"{r['c']}.T" for r in rows]
    df = yf.download(tickers, start=start.isoformat(), actions=True, auto_adjust=False,
                     progress=False, group_by="ticker", threads=True)

    ok, skipped, newest = 0, [], None
    for r, t in zip(rows, tickers):
        close = column(df, t, "Close")
        if close is None or close.empty or not math.isfinite(close.iloc[-1]):
            skipped.append(f"{r['c']}(取得できず)")
            continue
        old_day = date.fromisoformat(r["p"][-1][0])
        splits = column(df, t, "Stock Splits")
        if splits is not None and any(v and v > 0 and k.date() > old_day for k, v in splits.items()):
            skipped.append(f"{r['c']}(分割・併合あり)")
            continue
        day = close.index[-1].date()
        if day < old_day:
            skipped.append(f"{r['c']}(前回より古い)")
            continue
        price = round(float(close.iloc[-1]), 1)
        # 年をまたいだら、前の年の最後の終値を年末終値として残す
        if day.year > old_day.year:
            prev_year = close[close.index.map(lambda x: x.year) == old_day.year]
            r["p"][-1] = [f"{old_day.year}-12-31", round(float(prev_year.iloc[-1]), 1) if not prev_year.empty else r["p"][-1][1]]
            r["p"].append([day.isoformat(), price])
        else:
            r["p"][-1] = [day.isoformat(), price]
        if r.get("b") and r["b"][-1][0] == old_day.isoformat():
            r["b"][-1][0] = day.isoformat()
        if r.get("cur"):
            r["mc"] = round(r["mc"] * price / r["cur"], 1)
        r["cur"] = price
        r["dev"] = round(price / r["line"] - 1, 4) if r.get("line") else None
        newest = max(newest or day, day)
        ok += 1

    print(f"更新 {ok}/{len(rows)} 社")
    for s in skipped:
        print("  更新せず:", s)
    if ok * 2 < len(rows):
        print("半分以上の銘柄が取れなかったため、書き換えません")
        sys.exit(1)

    rows.sort(key=lambda r: (r.get("dev") is None, r.get("dev") or 0))
    d["price_date"] = newest.isoformat()
    d["price_updated"] = datetime.now(JST).strftime("%Y-%m-%d %H:%M")
    if CHECK:
        print("--check のため書き換えません。先頭5社:", [(r["c"], r["cur"], r["dev"]) for r in rows[:5]])
        return
    PATH.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
