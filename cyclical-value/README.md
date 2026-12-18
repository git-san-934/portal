# シクリカルバリュー株選出

ページ: https://git-san-934.github.io/portal/cyclical-value/

「冬に海の家のかき氷屋さんを安く買う」ように、景気の波で赤字と黒字をくり返す“昔からある業界”の会社を、
赤字で人気がないときに安く買い、黒字に戻って値上がりしたら売るための3銘柄を選びます。
もとにしているのは投資本 PART4「赤字の会社こそ大儲けできるんだ(シクリカルバリュー株投資)」と、その解説ドキュメント
(https://claude.ai/artifact/Ld2YjdtA3XDEwbNzj8m8JB)のチェックリストです。

資産バリュー株選出(`asset-value/`)・収益バリュー株選出(`earnings-value/`)と同じ作り(ふるい・チャート・履歴・自動更新・「今すぐ更新」)です。
毎日、ふるいの順位1〜3位をその日の3銘柄として自動で選び、4〜6位を次点として `data/history.json` に日付ごとに残します。
本は最後に「黒字に戻る理由を人に説明できるか」を確かめるとしているので、根拠を調べた銘柄は `data/picks.json` に理由つきで書き、
ページの「黒字に戻る根拠を調べた銘柄」(3銘柄に入ったときはそのカード)に表示します。

## ふるい(`scripts/select_cyclical.py`)

1. 業種: 昔からある、景気で利益が上下する東証33業種(`OLD_SECTORS`)
   水産・農林業、鉱業、建設業、繊維製品、パルプ・紙、化学、石油・石炭製品、ゴム製品、ガラス・土石製品、鉄鋼、非鉄金属、
   金属製品、機械、輸送用機器、電気・ガス業、海運業、卸売業
2. くり返し: 10期の EPS のうち赤字が1期以上(`LOSS_MIN`)、黒字が3期以上(`PROFIT_MIN`)
3. 谷: 直近の期の EPS が10期の最高の 1/3 以下(`TROUGH`)
4. 3つのチェックの合格数が多い順、同じなら2期連続赤字の会社、目標までの余地の大きい順に並べる
   - A: いま赤字(直近の期の EPS < 0)
   - B: 戻れば2倍以上(目標株価の目安 ÷ 株価 ≥ 2、`UPSIDE_OK`)
   - C: つぶれにくい(自己資本比率 40%以上、`ER_OK`)

目標株価の目安 = 10期の最高 EPS × PER 8倍(`TARGET_PER`)。好調なときは利益がふくらむので PER は低めに見ます(本の名村造船所は5倍)。
最高 EPS が2番目の3倍(`SPIKE`)より大きいときは一回きりの利益とみて、2番目を使います。

2026-12-14 の SBI データでは133銘柄がふるいに残り、ユニプレスが2位、SECカーボンが5位、日本コークス工業が15位(自己資本比率で C が×)でした。

## 黒字に戻る根拠の調べ方(人または Claude)

毎日の3銘柄は自動ですが、買う前にはふるいの上のほうから、解説ドキュメントの「銘柄選びチェックリスト」を1社ずつ確かめます。

| まとまり | 確かめること |
|---|---|
| 業界を選ぶ | 昔からある業界で業界ごと消えそうにないか/値段と景気でもうけが決まるか/「いま好調」と話題になっていないか |
| 会社を確かめる | 10年で赤字と黒字をくり返しているか/同業(5社くらい)も同じ時期に赤字・黒字か/いま赤字か(理想は2年連続)/元に戻ればいくら稼げるか |
| 黒字に戻る根拠 | 売れる数が増え始めているか/値段が上がりそうか/赤字の原因が消えそうか(工場整理・減損ずみなど)/赤字中の設備投資や自社株買いなど底打ちのサイン/理由を人に説明できるか |
| 値段と出口 | PSR(時価総額÷売上高)が安いか(目安0.5倍以下、会社の過去と比べる)/目標株価と「こうなったら売る」を決めたか |

決算短信・決算説明資料・ニュースは必ず最新のものを調べ、`sources` に URL を残します。
「業績が良くなってきたから買おう」ではもう遅い(本)ので、すでに大きく回復して目標までの余地が小さい会社は次点にします。

## データ

| ファイル | 中身 | 誰が書くか |
|---|---|---|
| `data/picks.json` | 黒字に戻る根拠を調べた銘柄の記録。調べた日ごとに1件。理由・気をつけること・売る条件・チェックリストの結果・調べた資料つき。数字は選んだ日の値のまま残す | 人 / Claude |
| `data/latest.json` | 最新の結果。`rows` がふるいに残った全銘柄(チェック結果つき)、`top` が今回の3銘柄、`chart_by_code` が今回の3銘柄・履歴に残る全銘柄・`picks.json` に出てくる銘柄のチャート(毎回最新のデータで作り直す)。各銘柄の `ev` は2つめのチャート(収益バリュー株選出と同じ形)のデータ | Actions |
| `data/history.json` | 株価の日付ごとに1件(同じ日に作り直したら上書き)。その日のふるいの1〜3位(3銘柄)と4〜6位(次点)の株価・目標までの余地・チェック結果。数字はその日の値のまま残す(資産バリュー株選出と同じ) | Actions |
| `data/sectors.json` | 銘柄コード → 東証33業種。取れなかったときのための控え | Actions |

材料は `sbi-screener/data/latest.json`(株価・時価総額・信用残)、tse-price-db の `data/latest.json`(SBI と同じ日以降の終値があれば差し替え)、
`float-screen/data/screen.json`(有報の10期の EPS・配当・BPS・自己資本比率)、業種は stock-yukasyouken-jigyou の `screen/jpx_list.csv`
(だめなら JPX の data_j.xls)、チャートの年末株価は yfinance。PSR の売上高は `picks.json` の `sales`(今期の会社予想、億円)。

## 更新

`.github/workflows/update-cyclical-value.yml` が平日 16:35・20:35・翌朝 11:05 JST、SBIスクリーナーの CSV 取り込み後、
ページの「今すぐ更新」(`request-cyclical-value-update.yml`、Issue 経由)で動きます。
`cyclical-value/scripts/`・`cyclical-value/data/picks.json`・`float-screen/data/screen.json` が main で変わったときも作り直します。
失敗したときは `auto-rerun.yml` が自動でやり直します。

### 手で動かすとき

```sh
pip install -r cyclical-value/scripts/requirements.txt
python cyclical-value/scripts/select_cyclical.py
# 過去の日の履歴を作り直すとき(その日の SBI データを使う)
SBI_PATH=sbi-screener/data/history/2026-12-15.json SKIP_TSE=1 python cyclical-value/scripts/select_cyclical.py
# 年末株価(Yahoo Finance)や業種一覧を取らずに試すとき
SKIP_PRICES=1 SKIP_SECTORS=1 python cyclical-value/scripts/select_cyclical.py
```

## 毎日の自動分析(Claude の定期タスク)

Claude の定期タスクが平日 21:47(JST、夜の更新 20:35 のあと)に動き、`data/latest.json` の `top`(その日の1〜3位)のうち、
`data/picks.json` にまだ分析がない銘柄(または最後の分析から90日以上たった銘柄)を、上のチェックリストで調べます。
ユニプレスと同じ形(`catch`・`story`・`reasons`・`risks`・`sell`・`checks`・`sources`)で `picks.json` の `entries` のいちばん上に
その日の項目として足し、main に直接コミットします(『シクリカルバリュー株 分析追加 (YYYY-MM-DD 銘柄名)』)。
新しい銘柄が無い日は何もしません。コミットすると `update-cyclical-value.yml` が動いてページに反映されます。

## 調べた銘柄を追加するとき(追加・変更のルール)

- 3銘柄そのものは毎日自動で選ぶので、手で足さない。選ぶ数は `select_cyclical.py` の `TOP_N`(3銘柄)と `NEXT_N`(次点)
- 根拠を調べた銘柄を足すときは `data/picks.json` の `entries` の **いちばん上に1件足す**。古い項目は消さない(過去に選んだ銘柄のチャートも作り続ける)
- 1件の形:
  - `date`(選んだ日)・`by`(だれが選んだか)・`price_src`(株価の出どころ)・`summary`(3銘柄をまとめた説明)
  - `picks`: 調べた銘柄。各銘柄に `c`(コード)・`n`(名前)・`sec`(業種と中身)・`price`・`mc`(時価総額 億円)・`sales`(今期の売上高予想 億円)・
    `psr`・`pbr`・`er`(自己資本比率)・`eps_max`・`target`(目安の目標株価)・`up`(目標÷株価)・`dy`(配当利回り%)・
    `catch`(ひとこと)・`story`(中学生にもわかる説明)・`reasons`(黒字に戻る根拠)・`risks`(気をつけること)・
    `sell`(売る条件)・`checks`(`[まとまり, 質問, "○"/"△"/"×", メモ]` の並び)・`sources`(`[資料名, URL]` の並び)
  - `next`: 次点。`c`・`n`・`price`・`why`(次点にした理由)
- 同じ銘柄を持ち続けるときも、見直した日に新しい項目を足し、理由を書き直す
- 売ったときやシナリオがくずれたときは、新しい項目の `summary` にそう書き、その銘柄を `picks` から外す
- `picks.json` を main に入れると、ふるいとチャートが自動で作り直される
- 履歴を直すときは `data/history.json` の該当する日の項目を消すか直す
- ふるいの基準を変えるときは `select_cyclical.py` の上のほうの定数(`OLD_SECTORS`・`LOSS_MIN`・`PROFIT_MIN`・`TROUGH`・`TARGET_PER`・`UPSIDE_OK`・`ER_OK`・`SPIKE`)を変える。
  変えたら、ページの「どうやって選んでいるの？」とこの README の「ふるい」も同じに直す
