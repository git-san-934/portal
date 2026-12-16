# 日銀統計の蓄積と変化検知

日本銀行「時系列統計データ検索サイト」のAPI（2026年2月公開, https://www.stat-search.boj.or.jp/info/api_manual.pdf）から統計を取り、
このフォルダに蓄積して、急変・トレンド転換・1年高値/安値更新を検知する。標準ライブラリのPythonのみで動く。

| ファイル | 役割 |
|---|---|
| series.json | 取得する系列の一覧（DB・系列コード・頻度・種類）。ここに追記すれば対象が増える |
| fetch.py | APIから取得して data/<DB>_<CODE>.csv に追記・改定反映。`python3 fetch.py discover FM08 D` で日次系列の候補一覧。`python3 fetch.py --backfill` で series.json の "since" を持つ系列（短観の業況判断DI・資金循環の家計、合成グラフの日銀の資金供給・物価・お金の量・貸出の系列）を長期分（1995年〜）取り直す |
| backfill_history.py | 合成グラフ用の過去分を一度だけ埋める（既にある日付は書き換えない）。営業毎旬報告の2015年以前は日銀勘定の月末残高（BS01）を data/history/ACM_<CODE>.csv に、消費者物価（全国・東京都区部）は2020年基準の長期時系列の指数から、国・地域別の輸出入は税関「輸出入額の推移」から、台湾向けの品目は品別国別表（e-Stat）の2015年以前から、既存の CSV の前に足す |
| analyze.py | 変化検知。reports/YYYY-MM-DD.md, reports/latest.json, reports/signals_log.csv（検知履歴） |
| status.py | 取り込みの成功・失敗を系列ごとに記録。reports/status.json（系列ごとの状態）, reports/fetch_history.csv（実行ごとの記録） |
| fetch_boj_news.py | 日本銀行ホームページ「新着情報（総合）」のRSSを reports/boj_news.csv に蓄積（RSSは約1か月分なので毎回足していく）。為替相場のお知らせは除く。ページの新着に「日銀」として載る |
| fetch_estat_news.py | 政府統計の総合窓口(e-Stat)の新着情報一覧（whats-new、約1週間分）を reports/estat_news.csv に蓄積。ページの新着に「e-Stat」として載り、取り込み済みの系列がある統計（build_site.py ESTAT_LINKS）は最新値・前回比・検知を添える。ほかの統計は折りたたみの一覧 |
| estat_tables.py / estat_pending.py / estat_save.py | e-Stat の新着のうち数値を自動で出せない統計を、平日朝の日次チェック（Claude）が公表された表を読んで分析する仕組み。手順は ESTAT_ANALYSIS.md。分析は reports/estat_analysis.json に入り、build_site.py が新着に添える。グラフ（charts）と「この統計とは」（about）は分析ページ estat.html（assets/estat.js）が出す |
| fetch_acmai.py | 日銀「営業毎旬報告」（日銀の貸借対照表、毎月10日・20日・月末現在）の公表ページの表を data/BOJ_ACMAI.csv（全項目の縦持ち、億円）に蓄積し、主要項目を ACM_<CODE>.csv にする（2016年1月〜）。CSV に無い回の HTML だけ読む。series.json の freq "J" は旬次 |
| fetch_tankan.py | 日銀「短観（概要）」の各回の zip（Excel）から業況判断DI・需給/在庫/価格・設備・雇用人員・資金繰り/貸出態度/借入金利水準・企業の物価見通しを data/tankan.json に蓄積（2021年3月調査〜）。毎回は今の5年分の一覧ページだけを見て、新しい回の zip があるときだけ取る。ページは tankan.html |
| fetch_kokko.py | 国庫の状況を data/kokko.json に蓄積。財務省「国庫の状況報告書」（四半期、https://www.mof.go.jp/policy/exchequer/reference/exchequer_report/data.htm の別表 Excel、令和5年度第1・四半期〜）は一覧を見て未取り込みの期だけ取り、別表1（財政資金対民間収支）・別表5（政府預金）・参考（政府短期証券）を読む。日銀API の財政資金収支（DB "PF01"、月次、1983年4月〜）は毎回直近2年を取り直す。ページは kokko.html。政府預金(PFRP580)と対民間収支尻(PFRP2T03@)は series.json にも入れて新着・検知の対象 |
| fetch_cgpi.py | 国内企業物価指数（2020年基準）の総平均と23類別の指数を data/cgpi.json に蓄積。日銀API の DB "PR01"（月次、1960年1月〜）、初回は全期間・以後は直近3年を取り直す。類別のウエイト（日銀 2020年基準 weight.xlsx、総平均=1000）はスクリプトに持ち、寄与度はページ側で計算。ページは cgpi.html。基準改定（2025年基準）でコードとウエイトを差し替える |
| run_daily.sh | 取得→取り込み状況の記録→分析をまとめて実行（日次ルーチン用） |
| raw/ | APIの生レスポンス（日付ごと） |

## 現在の対象
- 日次: 無担保コールO/N物レート・出来高（FM01）、ドル円17時・ユーロドル（FM08）、基準貸付利率（IR01）
- 月次: マネタリーベース・日銀当座預金（MD01）、当座預金増減要因と金融調節（MD06）

## 追加の対象（2026-09-28）
- 国債利回り 2年・10年・30年（財務省CSV、fetch_mof.py）
- 物価: 企業物価（PR01）、企業向けサービス価格（PR02）
- 金融: マネーストック（MD02）、銀行貸出（MD13）、貸出約定平均金利（IR04）、コール残高（FM04）
- 四半期: 主要銀行貸出動向アンケート（LA05）、短観（CO）、資金循環の家計（FF）。日付は 2026Q2 形式
- 新着情報との対応は reports/whatsnew_coverage.md

## 追加の対象（2026-09-30）
- 財務省 貿易統計（通関ベース、月次原数値）: 輸出額・輸入額・差引（億円）と輸出入の前年同月比。
  e-Stat の「貿易概況 州別輸出入時系列表」CSV から fetch_estat.py の trade() で取る。2007-12〜
- 2026-10-21: e-Stat には前月分が月末ごろ（確報の時期）に載るため、総額と地域(国)別（米国・中国・EU・ASEAN・台湾）は
  税関の報道発表 https://www.customs.go.jp/toukei/shinbun/happyou.htm の月ごとの XML（速報、公表日 8:50）で e-Stat に無い月を埋める。
  e-Stat に載ればそちらの値で上書き。品別国別表（HS 9桁、台湾向け半導体など）は税関の検索システムでも月末まで出ないので従来どおり。
  税関サイトはこの開発環境のプロキシでは 403 で、GitHub Actions からは届く。
- 2026-10-01: 貿易統計を細分化。地域(国)別（米国・中国・EU・ASEAN・台湾の輸出入）と、品別国別表（HS 9桁×国）から台湾向けの
  NAND（854232921）・DRAM（854232911）・未組立メモリ（854232100）・MLCC（853224）・集積回路計（8542）・半導体製造装置（8486）。
  品目・国を足すときは series.json に "trade" 付きの系列を1件足す（書き方は fetch_estat.py の trade() を参照）。
- 2026-10-01: 半導体関連の国別推移。series.json の trade_by_country（品目ごとの HS 接頭辞）について、品別国別表から全輸出先の月次輸出額を
  data/trade_by_country.json に蓄積（2016年〜、億円）。portal の boj-stats/trade.html が国別の輸出額・前年同月比を表示する。
- 2026-10-01: 同じ JSON に数量（qty、単位 qty_unit。千個は個に換算）を追加。品目の HS コードの単位が揃うときだけ入れ、
  揃わない品目（集積回路計）は qty_unit が null。数量の無い古い JSON なら2016年から取り直す。trade.html で数量と単価（金額÷数量）も表示する。

- 2026-10-01: 国別の輸出系列ページ（米国・中国・台湾）に主な品目の内訳。国別概況品別表から series.json の trade_goods_countries の国について
  主な品目（fetch_estat.py GOODS_JA、概況品コード）の月次輸出額を data/trade_goods_by_country.json に蓄積。ページ側は assets/goods.js。
- 2026-12-17: 国別の輸入系列ページ（米国・中国）にも主な品目の内訳。国別概況品別表（輸入、tclass2=000001013200）から
  輸入の概況品（fetch_estat.py GOODS_JA_IM、輸出とは別のコード体系）の月次輸入額を data/trade_goods_im_by_country.json に蓄積。
- 2026-12-17: EU・ASEAN も輸出・輸入とも品目の内訳。国別概況品別表の加盟国の値を合計（fetch_estat.py GOODS_GROUPS）。
  英国は 2020-01 まで EU、東ティモールは 2025-11 から ASEAN に含め、貿易概況の地域別の総額と一致することを確認。
- 2026-12-17: 輸出総額・輸入総額のページにも品目の内訳（国コード ALL = 全ての国の合計。概況品の大分類の合計が総額と一致することを確認）。

日次の当座預金残高速報やオペ結果は日銀本体サイト（www.boj.or.jp）の個別ページ公表で、APIには月次しか無いため未対応。
長期金利（財務省の国債金利CSV）や株価は日銀統計外なので、必要なら別ソースとして追加する。

- 2026-11-24: e-Stat の新着に数値を添えるため、主要統計を e-Stat のファイルから追加（fetch_estat.py、分類「生産・受注・景気」と「消費・雇用・人口」）。
  機械受注 長期系列（JUCHU_、季調・億円、2005-04〜）、景気動向指数 長期系列（CI_、2020年=100、1985〜）、
  鉱工業指数（IIP_、季調、2020年基準の時系列データ2018〜に直近月の速報ファイルを重ねる）、
  毎月勤労統計（MK_、5人以上・調査産業計の前年比。累積データCSV（約16MB、確報）は新しい月が載ったときだけ読み、実質賃金は最新の速報で先に埋める）。
  新しく足した系列の初回の検知は過去の公表分なので、analyze.py が検知日を空にして記録し新着に出さない。
## 取り込みの成功・失敗
- 取得元（日銀API・財務省・統計局・e-Stat の各統計）ごとに独立して動き、1つが失敗しても残りは取り込む。
  一時的な接続エラーは日銀APIと e-Stat で自動で取り直す
- 失敗は last_fetch.json の errors に「DB: 内容」「DB/系列コード: 内容」「ESTAT 統計名: 内容」の形で残る。スクリプトが想定外のエラーで落ちても「DB: 想定外のエラー …」として残る
- status.py が系列ごとに状態を判定して reports/status.json に書く: new（新しい値あり）/ unchanged（公表待ち）/ error（今回失敗）/
  stale（新しい値が日次8日・月次50日・四半期110日を超えて入っていない。取得元の形式変更などで黙って止まっている疑い）。
  最後に成功した日（last_ok）、連続失敗回数（fail_streak）、最後に新しい値が入った日（last_new）も持つ
- reports/fetch_history.csv に実行ごとの件数とエラーを1行ずつ追記する
- error か stale があれば run_daily.sh は終了コード 1。共有フォルダの日次ルーチンはその日にスレッドで知らせ、
  portal の GitHub Actions はジョブを失敗にせず（メールは送らない）、注釈と実行の要約に残す。
  portal のページにも「前回の取得」として失敗した系列が出る。ページの「今すぐ更新」から GitHub の Run workflow で手動実行もできる
- 貿易ページ(trade.html)の「このページを更新」は貿易統計だけを取り直す: 更新依頼の Issue を作ると request-boj-trade-update.yml が update-boj-stats.yml を scope=trade で起動し、run_trade.sh（fetch_estat.py --only trade → status.py --only ESTAT_TRADE_ → analyze.py）を動かす。他の系列の取り込み状況は前回のまま

## 検知ルール
- 急変: 前回比が過去の変化の標準偏差の2.5倍超。金利系は0.05%pt以上の動きも急変扱い
- トレンド転換: 短期/長期移動平均のクロス（日次20/60、月次3/12）
- 1年高値/安値更新
資産クラスとの関係（analyze.py の IMPLICATIONS）は一般的な傾向の整理で、売買推奨ではない。
