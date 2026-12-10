# 今日の株式市場(ポータルのいちばん上の欄)

ポータル(`../index.html`)のいちばん上に出す「今日の Japan / 今日の株式市場 / 今日の為替(ドル円)」の欄。
中学生にもわかる言葉のまとめコメントと、1年分の折れ線グラフを出します。

- `scripts/build_summary.py` — ポータル内の各アプリのデータを集めて `data/summary.json` を作る
- `assets/widget.js` / `assets/widget.css` — `index.html` から読みこむ表示部分
- `.github/workflows/update-market-today.yml` — 平日 15:30 の取引終了のあと(15:50・17:40・18:50・20:45)と、
  日経平均PER・日銀統計の新着のデータが更新されたときに作り直す

## データの出どころ

| 項目 | 取り方 |
|---|---|
| 日経平均株価(終値・1年のグラフ) | `nikkei-per/data/per_daily.json`。その日の高値・安値と、PER アプリより先に出た終値は Yahoo Finance `^N225` |
| ドル円 | Yahoo Finance `USDJPY=X`(取れないときは `boj-stats` の日銀 17時レート) |
| 長期金利(10年) | `boj-stats/pipeline/data/MOF_JGB10Y.csv`(財務省) |
| 原油(WTI) | Yahoo Finance `CL=F` |
| 日経平均VI・信用評価損益率・裁定買い残 | `nikkei-per/data/sentiment.json` |

信用評価損益率は週に1回、裁定買い残は翌営業日の公表なので、表には「何日の数字か」を一緒に出しています。

手元で確かめるとき: `python market-today/scripts/build_summary.py --check`
