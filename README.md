# portal

声で使えるアプリの入口ページ（まとめページ）。

## 公開URL

GitHub Pages を有効にすると、次のURLで見られます:

https://git-san-934.github.io/portal/

## 中身

- `index.html` — 入口ページ本体。1ファイルだけで動きます。
- `market-today/` — 掲載アプリの1つ「今日の株式市場」の本体(一覧のいちばん上)。日経平均・ドル円・長期金利・原油・日経平均VI・信用評価損益率・裁定買い残を、中学生にもわかるグラフとまとめコメントで出します。GitHub Actions が平日 15:30 の取引終了のあと(15:50・17:40・18:50・20:45 と、材料データの更新時)に作り直します。詳細は `market-today/README.md` を参照。
- `tse-chart-scroll/` — 掲載アプリの1つ「東証チャートスクロール」の本体(このリポジトリ内に同梱)。詳細は `tse-chart-scroll/README.md` を参照。
- `holdings/` — 掲載アプリの1つ「持ち株チェック」の本体(このリポジトリ内に同梱)。毎日のチェック結果は `holdings/data/check.json`、株価データは GitHub Actions が平日に自動更新します。詳細は `holdings/README.md` を参照。
- `news/` — 「持ち株の新着情報」のデータを集める仕組み。2026-12-01 から画面は「ホームページの新着チェック」の「ニュース・開示」タブに統合し、ポータルの一覧からは外した(`news/` を開くとそのタブへ転送)。本体(このリポジトリ内に同梱)。持ち株の公式サイトのニュースと EDINET(米国株は SEC)の提出書類を GitHub Actions が毎日 1:00・5:41・6:41・7:41・8:23・12:45・15:45 に集めます。詳細は `news/README.md` を参照。
- `site-watch/` — 掲載アプリの1つ「ホームページの新着チェック」の本体(このリポジトリ内に同梱)。持ち株(日本株・米国株)の公式サイト全体を GitHub Actions が毎日 5:04・8:48・11:50・17:34 に巡回し、新しく増えたページ・PDF を一覧にします。詳細は `site-watch/README.md` を参照。
- `boj-stats/` — 掲載アプリの1つ「日銀統計の新着」の本体(このリポジトリ内に同梱)。日本銀行の統計APIと財務省・総務省統計局・e-Stat のデータを GitHub Actions が平日 7:14・8:14・8:44・10:15・18:30 に取得し、新しい公表と大きな変化を一覧にします。詳細は `boj-stats/README.md` を参照。
- `scandal-watch/` — 掲載アプリの1つ「不祥事株のその後」の本体(このリポジトリ内に同梱)。不祥事の一覧は `scandal-watch/data/cases.json`、その後の株価は GitHub Actions が平日に自動で計算します。詳細は `scandal-watch/README.md` を参照。
- `nikkei43/` — 掲載アプリの1つ「日経4.3ブル 暴落買いナビ」の本体(このリポジトリ内に同梱)。SBI日本株4.3ブルの基準価額を GitHub Actions が平日の夜と翌朝に自動取得します。詳細は `nikkei43/README.md` を参照。
- `nikkei-per/` — 掲載アプリの1つ「日経平均PER 買い時・売り時」の本体。日経平均の日次PER・終値を GitHub Actions が平日の夕方と夜に自動取得して分析し直します。詳細は `nikkei-per/README.md` を参照。
- `lev3x/` — 掲載アプリの1つ「米国3倍ブル 下落率ランキング」の本体(このリポジトリ内に同梱)。米国上場の3倍ブルETF/ETN 36銘柄の終値を GitHub Actions が火〜土の 7:15・9:15 に Yahoo Finance から取得し、過去1年の最高値からの下落率を計算します。
- `lev3watch/` — 掲載アプリの1つ「3倍ブル見張り台」の本体。案1(SPY が200日平均の+3%超で UPRO、−3%未満で現金)の合図と、米国株指数の3倍ブル5本(TQQQ・UPRO・UDOW・TNA・MIDU)の1年高値からの下落率を、GitHub Actions が火〜土の 7:20・9:20 に Yahoo Finance から取得して更新します。`data/history.json` は2026-10-23までの検証結果(3倍は再現値)で固定です。
- `float-screen/` — 掲載アプリの1つ「銘柄スクリーニング」の本体(このリポジトリ内に同梱)。データ(`float-screen/data/screen.json`)は stock-yukasyouken-jigyou リポジトリの有価証券報告書データから作っています。
- `sbi-screener/` — 掲載アプリの1つ「SBIスクリーナー 共通データ」。SBI証券のスクリーナーで書き出した CSV を `sbi-screener/inbox/` にアップロードすると、GitHub Actions が JSON(`sbi-screener/data/latest.json`)に変換し、どのアプリからも `sbi-screener/sbi-screener.js` で読めるようにします。詳細は `sbi-screener/README.md` を参照。
- `buyback-ratio/` — 掲載アプリの1つ「自社株買い比率」の本体(このリポジトリ内に同梱)。データ(`buyback-ratio/data/buyback.json` と Excel)は float-screen の有報データ、IR Watch の自社株買い集計、Yahoo Finance の株価から作っています。GitHub Actions が平日 17:30 に IR Watch の新しい取得枠と Yahoo Finance の株価を取り直して更新します(`buyback-ratio/scripts/build_buyback.py`)。ページの「今すぐ更新」からも起動できます。
- `asset-value/` — 掲載アプリの1つ「資産バリュー株選出」の本体(このリポジトリ内に同梱)。PBR0.5倍以下・自己資本比率60%以上・PER12倍以下で絞り、株式分割などで数字が合わない銘柄を外してから、「お金+持っている株>時価総額」「本業が黒字」「配当・純資産が安定」の合格数で3銘柄を選びます。材料は SBIスクリーナー共通データ(取引終了後は東証株価データベースの終値)と float-screen の有報データ、チャートの年末株価は Yahoo Finance。GitHub Actions が平日 16:20・20:20・翌朝10:50 と SBI の CSV 取り込み後に選び直し、選ばれた銘柄を `asset-value/data/history.json` に日付ごとに残します。ページの「今すぐ選び直す」からも起動できます。ロジックは `asset-value/scripts/select_value.py`。
- `earnings-value/` — 掲載アプリの1つ「収益バリュー株選出」の本体(このリポジトリ内に同梱)。資産バリュー株選出と同じ作り。営業利益率10%以上・PER10倍以下・PBR1.5倍以下・ROA7%以上・時価総額300億円以下の5条件で絞り、「自己資本比率50%以上」「ネットキャッシュがプラス」「EPSが3期連続増」「営業利益が減っていない・伸びすぎていない」の合格数と、5条件の余裕の大きさで3銘柄を選びます。材料は資産バリュー株選出と同じ。GitHub Actions が平日 16:30・20:30・翌朝11:00 と SBI の CSV 取り込み後に選び直し、選ばれた銘柄を `earnings-value/data/history.json` に日付ごとに残します。ページの「今すぐ選び直す」からも起動できます。ロジックは `earnings-value/scripts/select_earnings.py`、ルールは `earnings-value/README.md`。
- `cyclical-value/` — 掲載アプリの1つ「シクリカルバリュー株選出」の本体(このリポジトリ内に同梱)。資産バリュー株選出と同じ作り。景気の波で赤字と黒字をくり返す昔からある業種(東証33業種)で、10期に赤字1回以上・黒字3回以上、直近のEPSが10期の最高の1/3以下の会社を「ふるい」にかけ、「いま赤字」「戻れば2倍以上(最高EPS×PER8倍)」「自己資本比率40%以上」の合格数で並べます。毎日ふるいの1〜3位を3銘柄として自動で選び、`cyclical-value/data/history.json` に日付ごとに残します。黒字に戻る根拠を調べた銘柄は `cyclical-value/data/picks.json` に理由つきで足します。GitHub Actions が平日 16:35・20:35・翌朝11:05 と SBI の CSV 取り込み後にふるいとチャートを作り直します。ページの「今すぐ更新」からも起動できます。ロジックは `cyclical-value/scripts/select_cyclical.py`、ルールは `cyclical-value/README.md`。
- `company-report/` — 掲載アプリの1つ「企業分析レポート」の本体(このリポジトリ内に同梱)。銘柄を入れて「作成指示」を押すと(Issue 経由で `update-company-report.yml` が起動)、投資本 PART5 の8項目でレポートを作り、`company-report/data/reports/` に足します。材料はポータルにある有報データ(銘柄スクリーニング・広告費ウォッチの書類ID)と EDINET の有報本文(共用の `EDINET_API_KEY`)で、文章は本の目安にあてはめて自動で書きます(有料 API なし)。チャートは資産バリュー株選出と同じで、平日 16:45・20:45 に株価を新しくします。詳細は `company-report/README.md` を参照。
- `daily-picks/` — 掲載アプリの1つ「今日の3銘柄」の本体(このリポジトリ内に同梱)。本の12条件で選んだ日本株3銘柄を、Claude の定期タスクが火〜土の未明に `daily-picks/data/picks.json` へ足していきます。詳細は `daily-picks/README.md` を参照。
- `cup-handle/` — 掲載アプリの1つ「カップウィズハンドル」の本体(このリポジトリ内に同梱)。東証の全銘柄(プライム・スタンダード・グロース)の株価と四半期決算を GitHub Actions が平日 16:40・20:10 に Yahoo Finance から取得し、カップウィズハンドル型で売上高・営業利益が前年同期比+20%以上の銘柄を `cup-handle/data/result.json` に書き出します。判定ロジックは `cup-handle/scripts/cwh.py`。
- `box-breakout/` — 掲載アプリの1つ「ボックス上放れ」の本体(このリポジトリ内に同梱)。ダーバスのボックス理論で、東証の全銘柄の買いの合図(ボックス上限の上抜け)と、保有中の銘柄の損切りライン(ボックス下限の10%下)を GitHub Actions が平日 16:50・20:20 に Yahoo Finance から判定し、`box-breakout/data/result.json` に書き出します。ルールは `box-breakout/scripts/box.py`。
- `ad-watch/` — 掲載アプリの1つ「広告費ウォッチ」の本体(このリポジトリ内に同梱)。広告宣伝費・売上高・営業利益は GitHub Actions が毎日 EDINET の有価証券報告書から自動で集めます。詳細は `ad-watch/README.md` を参照。

## 掲載しているアプリ

| アプリ | リンク先 |
|---|---|
| 今日の株式市場 | https://git-san-934.github.io/portal/market-today/ |
| ユーチューブ要約 | https://git-san-934.github.io/youtube-yoyaku/ |
| 日経4.3ブル 暴落買いナビ | https://git-san-934.github.io/portal/nikkei43/ |
| 日経平均PER 買い時・売り時 | https://git-san-934.github.io/portal/nikkei-per/ |
| カップウィズハンドル | https://git-san-934.github.io/portal/cup-handle/ |
| ボックス上放れ | https://git-san-934.github.io/portal/box-breakout/ |
| 資産バリュー株選出 | https://git-san-934.github.io/portal/asset-value/ |
| 収益バリュー株選出 | https://git-san-934.github.io/portal/earnings-value/ |
| シクリカルバリュー株選出 | https://git-san-934.github.io/portal/cyclical-value/ |
| 企業分析レポート | https://git-san-934.github.io/portal/company-report/ |
| 今日の3銘柄 | https://git-san-934.github.io/portal/daily-picks/ |
| 持ち株チェック | https://git-san-934.github.io/portal/holdings/ |
| ホームページの新着チェック | https://git-san-934.github.io/portal/site-watch/ |
| 米国3倍ブル 下落率ランキング | https://git-san-934.github.io/portal/lev3x/ |
| 3倍ブル見張り台 | https://git-san-934.github.io/portal/lev3watch/ |
| 日銀統計の新着 | https://git-san-934.github.io/portal/boj-stats/ |
| SBIスクリーナー 共通データ | https://git-san-934.github.io/portal/sbi-screener/ |
| 銘柄スクリーニング | https://git-san-934.github.io/portal/float-screen/ |
| 東証株価データベース | https://git-san-934.github.io/tse-price-db/ |
| 東証チャートスクロール | https://git-san-934.github.io/portal/tse-chart-scroll/ |
| 自社株買情報 | https://git-san-934.github.io/ir-watch-app/ |

新しいアプリを増やすときは、`index.html` の `<main class="apps">` の中に
`<a class="app-card">` のかたまりをもう1つコピーして、リンク先・アイコン・
名前・説明を書き換えます。

## データの扱い

このページ自体にはデータを保存しません。各アプリの記録は、それぞれのアプリを
開いた端末のブラウザの中だけに保存されます。

## データ更新が失敗したときの自動やり直し

GitHub の混雑で、データ更新やページの公開(デプロイ)が失敗することがあります。そのときは次の3段階で自動的にやり直すので、ボタンを押す必要はありません。

1. **push のぶつかり**: 各データ更新は `.github/scripts/push-with-retry.sh` で push します。ほかの更新と同時になって断られたら、最新を取り込み直して最大5回までやり直します。
2. **ページの公開**: `deploy.yml` は「Fetching artifact metadata failed」などで公開に失敗したら、30秒・90秒待って最大3回まで公開し直します。ほかのワークフローの起動も `.github/scripts/run-workflow-with-retry.sh` で最大5回までやり直します。
3. **それでも失敗したら**: `auto-rerun.yml` が、失敗したジョブを3分後(2回目の失敗なら10分後)に自動で再実行します。1つの実行につき最大2回まで(合計3回)。待っている間に同じ更新の新しい実行が始まっていたり成功していたりしたら、やり直しません。PR での確認の実行はやり直しません。

データ更新のワークフローを新しく足したときは、`auto-rerun.yml` の `workflows:` にその `name:` を書き足してください。
