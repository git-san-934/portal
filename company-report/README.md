# 企業分析レポート

ページ: https://git-san-934.github.io/portal/company-report/

銘柄(証券コードか会社名)を入れて「作成指示」を押すと、投資本 PART5「企業分析レポートの書き方」の8項目でレポートを作り、
このページに足していきます。書いたレポートの中から、シクリカルバリュー株投資(PART4)の考え方で3銘柄を選び、
資産バリュー株選出・シクリカルバリュー株選出と同じ年足チャートで並べます。

本の解説ドキュメント: https://claude.ai/artifact/QiNjntagPKyRvkSAKFztpV

## 最初にやること(1回だけ)

1. Anthropic の API キーを用意する(https://platform.claude.com の API Keys)。
2. このリポジトリの Settings → Secrets and variables → Actions → New repository secret で、
   名前 `ANTHROPIC_API_KEY`、値に API キーを入れて保存する。

キーが無いと、作成指示の Issue に「レポートを作れませんでした」と書いて閉じます。
費用の目安は1社あたり100円前後(Claude Opus 5.5・Web 検索10回まで。調べる量で変わります)。
モデルは環境変数 `REPORT_MODEL` で変えられます。

## しくみ

```
ページの「作成指示」 → GitHub の Issue 作成画面(タイトル「企業分析レポートを作成: 5949 3315」)
  → request-company-report.yml(所有者が作った Issue だけ受け付け、4けたのコードを最大5社取り出す)
  → update-company-report.yml(codes つき)
       1. scripts/make_report.py   数字を集め、Claude にレポートを書いてもらう → data/reports/<コード>.json・data/index.json
       2. scripts/select_picks.py  レポートの会社から3銘柄を選び、チャートを作る → data/picks.json
       3. コミット → Pages を再デプロイ → Issue にリンクを書いて閉じる
```

`update-company-report.yml` は平日 16:45・20:45 にも動き、いまの株価で3銘柄とチャートだけを作り直します(Claude は呼びません)。

## レポートの中身(本の8項目)

| 項目 | 数字(機械で集める) | 文章(Claude) |
|---|---|---|
| 1 会社名 | 株価・時価総額・PBR・PER・筆頭株主 | 正式名・ひとこと |
| 2 沿革と事業内容 | — | 年表・事業の説明・セグメント(Web で調べる) |
| 3 業績推移 | 売上高・営業利益・純利益の棒グラフ(売上と利益は本のとおり別グラフ)、10期の EPS | 流れの説明 |
| 4 財務諸表の要約 | 損益計算書・貸借対照表・キャッシュフロー計算書(4期)、10期の EPS・配当・BPS | 急に変わった年とその理由 |
| 5 財務指標 | 自己資本比率・ROE など | 健全性・収益性・成長性の表 |
| 6 企業価値 | 時価総額 | 厳しめ・強気の価値と計算方法 |
| 7 投資判断 | — | 7項目 A〜E、強み・弱み、「危ない会社」のサイン、ライバル比較 |
| 8 総括 | — | 90秒で話せるまとめ |
| おまけ: シクリカルバリューで見ると | ふるい・A/B/C のチェック・目標株価の目安 | 候補/見送り/対象外、チェックリスト、黒字に戻る根拠、売る条件 |

数字の表とグラフは Claude に作らせず、集めたデータをそのまま出します(作り話の数字が入らないように)。
材料は `sbi-screener/data/latest.json`(株価・時価総額・信用残)、`float-screen/data/screen.json`(有報の10期データ)、
`cyclical-value/data/sectors.json`(業種)、yfinance(4期の財務諸表)。Claude は最新の決算資料・沿革・ニュースを Web で調べ、`sources` に URL を残します。

## 3銘柄の選び方(`scripts/select_picks.py`)

1. レポートで「対象外」(景気で赤字と黒字をくり返す会社ではない)とした会社は外す
2. 「候補」と判断した会社 → 機械のふるいに残る会社 → A いま赤字・B 戻れば2倍以上・C 自己資本比率40%以上 の合格数
   → チェックリストの ○ の数 → 目標までの余地、の順に並べて上から3社

ふるい・目標株価(10年の最高 EPS × PER 8倍)・チャートは `cyclical-value/scripts/select_cyclical.py` の定数と関数をそのまま使います。
選んだ3銘柄が変わったら `data/picks.json` の `history` に日付ごとに残します。

## 手で動かすとき

```sh
pip install -r company-report/scripts/requirements.txt -r cyclical-value/scripts/requirements.txt
export ANTHROPIC_API_KEY=...            # または ant auth login
python company-report/scripts/make_report.py 5949
python company-report/scripts/select_picks.py
# Claude を呼ばず数字だけ集めて試すとき
SKIP_PRICES=1 python company-report/scripts/make_report.py --no-llm 5949
```
