# 日銀統計の新着

https://git-san-934.github.io/portal/boj-stats/

日本銀行の統計(金利・為替・資金供給・物価・貸出・短観・資金循環・国際収支)と、財務省の国債利回り、総務省統計局・e-Stat の消費者物価・家計調査・雇用などを平日に集め、

- 新しく公表された値(月次・四半期の最新の期が変わったもの)
- 大きな変化(急変・移動平均のクロス・1年高値/安値の更新)

を日付ごとの箇条書きで表示します。各項目から系列ページ(`series.html?id=...`)に移り、チャート・検知の履歴・最近の値・出典を見られます。

## 構成

| パス | 役割 |
|---|---|
| `index.html`, `series.html`, `assets/` | ページ本体 |
| `data/feed.json` | ページが読むデータ(`pipeline/build_site.py` が作る) |
| `pipeline/` | 取得と変化検知(標準ライブラリの Python のみ)。中身は `pipeline/README.md` |
| `pipeline/data/*.csv` | 系列ごとの蓄積データ(系列ページのチャートもここを読む) |
| `pipeline/reports/signals_log.csv` | 検知の履歴 |
| `pipeline/reports/releases_log.csv` | 公表を見つけた日の記録 |
| `tankan.html`, `assets/tankan.js` | 短観(概要)の業況判断DIなどの推移。`pipeline/data/tankan.json`(`pipeline/fetch_tankan.py` が作る)を読む。2021年3月調査以降は短観(概要)の zip、2020年9月調査以前(1995年3月調査〜)の判断DIは日銀APIの全国短観・判断項目から一度だけ取り込む(2004年3月調査で断層)。企業の物価見通しは同じAPIから2014年3月調査以降 |
| `kokko.html`, `assets/kokko.js` | 国庫の状況(国のお金の出入り・政府預金・国債の発行と償還・政府短期証券)。`pipeline/data/kokko.json`(`pipeline/fetch_kokko.py` が作る)を読む。長期の月次(1983年4月〜)は日銀APIの財政資金収支(DB "PF01")、内訳の詳しい表は財務省「国庫の状況報告書」の各四半期の別表 Excel(令和5年度第1・四半期〜) |
| `cgpi.html`, `assets/cgpi.js` | 企業物価指数の内訳(国内企業物価指数の23類別)。総平均の前年比への寄与度の積み上げ棒(7つにまとめ、2021年1月〜)、類別の一覧(前年比・寄与度・前月比)、選んだ類別の指数・前年比、23類別の小さなグラフ。`pipeline/data/cgpi.json`(`pipeline/fetch_cgpi.py` が作る)を読む |

## 更新

`.github/workflows/update-boj-stats.yml` が平日 7:14・8:14・8:44・10:15・18:30(日本時間)に
`pipeline/run_daily.sh`(取得→検知)と `pipeline/build_site.py` を実行し、変わったデータをコミットしてページを再デプロイします。
GitHub の Actions 画面から「Run workflow」で手動でも動かせます。

集める系列は `pipeline/series.json` に追記すると増えます。
