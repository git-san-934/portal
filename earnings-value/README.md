# 収益バリュー株選出

ページ: https://git-san-934.github.io/portal/earnings-value/

「毎年たくさん卵を産むニワトリが安く売られている」ような、本業でよく稼ぐのに株価が安い会社を3つ選びます。
資産バリュー株選出(`asset-value/`)と同じ作りです。

## 選び方(`scripts/select_earnings.py`)

1. ふるい(本「収益バリュー株投資」の5条件): 営業利益率 10%以上・PER 0〜10倍・PBR 1.5倍以下・ROA 7%以上・時価総額 300億円以下
2. 質のチェック(4つ)
   - A: 自己資本比率 50%以上
   - B: ネットキャッシュがプラス(お金 > 借金)
   - C: EPS が3期続けて増えている(有報の EPS が7期以上ある会社だけ。上場まもない会社は判断できないので×)
   - D: 営業利益が前の期より減っていない、かつ伸びが +50% 以下(一時的に跳ねた利益・景気の波に乗っただけの利益を外す)
3. チェックの合格数が多い順、同じなら「余裕」の大きい順に並べ、上の3つを選ぶ
   - 余裕 = 5条件それぞれの「基準の何倍よいか」(営業利益率÷10%・10÷PER・1.5÷PBR・ROA÷7%・300億円÷時価総額)のいちばん小さい値

2026-12-14 15:04 の SBI データでは5条件に69銘柄が合い、4つのチェックに全部合格したのは10銘柄。
上位3つがウォンテッドリー(3991)・戸上電機製作所(6643)・東海ソフト(4430)。

## データ

| ファイル | 中身 |
|---|---|
| `data/latest.json` | 最新の結果。`rows` が5条件に合った全銘柄(チェック結果・余裕つき)、`chart_by_code` が今回の3銘柄と、履歴に残る過去の3銘柄すべてのチャート(毎回最新のデータで作り直す) |
| `data/history.json` | 選ばれた3銘柄と次点3銘柄の履歴。株価の日付ごとに1件(同じ日に選び直したら上書き)。数字は選んだ日の値のまま残す |

材料は `sbi-screener/data/latest.json`(株価・PER・PBR・BPS・EPS・時価総額・信用残)、tse-price-db の `data/latest.json`
(SBI と同じ日以降の終値があれば差し替え)、`float-screen/data/screen.json`(有報の営業利益率・ROA・自己資本比率・ネットキャッシュ・営業利益の伸び・10期の推移)、
チャートの年末株価は yfinance。

チャートの描き方は `chart.js`(シクリカルバリュー株選出 `cyclical-value/` の各銘柄の2つめのチャートでも使う)。
データは `scripts/select_earnings.py` の `build_chart`(シクリカルバリュー株選出の `select_cyclical.py` も読み込んで使う)。

| 項目 | もとのデータ |
|---|---|
| 営業利益率 | screen.json `om` |
| ROA | screen.json `ra`(純利益 ÷ 総資産の平均) |
| 自己資本比率 | screen.json `er` |
| ネットキャッシュ | screen.json `nc`(時価総額に対する割合。プラスかどうかだけ見る) |
| 営業利益の伸び | screen.json `og`(前の期からの伸び) |
| EPS の推移 | screen.json `dt.e` |
| PER・PBR・時価総額 | SBI(終値に差し替えたときは 株価÷EPS・株価÷BPS・時価総額×株価の比 で計算し直す) |

## 更新

`.github/workflows/update-earnings-value.yml` が平日 16:30・20:30・翌朝 11:00 JST、SBIスクリーナーの CSV 取り込み後、
ページの「今すぐ選び直す」(`request-earnings-value-update.yml`、Issue 経由)で動きます。
`earnings-value/scripts/` や `float-screen/data/screen.json` が main で変わったときも選び直します。
失敗したときは `auto-rerun.yml` が自動でやり直します。

### 手で動かすとき

```sh
pip install -r earnings-value/scripts/requirements.txt
python earnings-value/scripts/select_earnings.py
# 年末株価(Yahoo Finance)を取らずに試すとき
SKIP_PRICES=1 python earnings-value/scripts/select_earnings.py
```

## 条件や銘柄を変えたいとき(追加・変更のルール)

- 基準の数字は `select_earnings.py` の上のほうの定数(`OM_MIN`・`PER_MAX`・`PBR_MAX`・`ROA_MIN`・`MCAP_MAX`・`ER_MIN`・`EPS_UP`・`EPS_YEARS`・`OG_MAX`)を変える。
  変えたら、ページの「どうやって選んでいるの？」とこの README の「選び方」も同じに直す
- チェックを足すときは `evaluate()` の `chk` に足し、ページの `checks()`・表の見出しと列、`score` の満点(`/4`)を合わせて直す
- 選ぶ数は `TOP_N`(今回の銘柄)と `NEXT_N`(次点)
- 銘柄を手で選んで足すことはしない(毎回、同じルールで選び直す)。過去に選ばれた銘柄は `history.json` に残り、チャートも作り続ける
- 履歴を直すときは `data/history.json` の該当する日の項目を消すか直す(`latest.json` は次の実行で作り直される)
