# 資産バリュー株選出

ページ: https://git-san-934.github.io/portal/asset-value/

「1000円入った財布が500円以下で売られている」ような、資産にくらべて株価がとても安い会社を3つ選びます。

## 選び方(`scripts/select_value.py`)

1. ふるい: PBR 0.5倍以下・自己資本比率 60%以上・PER 0〜12倍
2. 数字のずれを外す: SBI の株数・BPS と有価証券報告書の値が 0.8〜1.25倍から外れたら、株式分割の調整漏れなどとして外す
   (佐藤食品工業 1→2分割、丸藤シートパイル 1→5分割で誤りが出たため)
3. 3つのチェックの合格数が多い順、同じなら A の倍率が大きい順に並べ、上の3つを選ぶ
   - A: (ネットキャッシュ + 政策保有株) ÷ 時価総額(自己株抜き) > 1
   - B: 営業利益率 > 0
   - C: 10期で減配なし、かつ純資産(BPS)が10期以上続けて増加

## データ

| ファイル | 中身 |
|---|---|
| `data/latest.json` | 最新の結果。`rows` がふるいに残った全銘柄(チェック結果・除外理由つき)、`charts` が上位3銘柄のチャート |
| `data/history.json` | 選ばれた3銘柄と次点3銘柄の履歴。株価の日付ごとに1件(同じ日に選び直したら上書き) |

材料は `sbi-screener/data/latest.json`(株価・PBR・PER・BPS・時価総額・信用残)、tse-price-db の `data/latest.json`
(SBI と同じ日以降の終値があれば差し替え)、`float-screen/data/screen.json`(有報の財務と10期の推移)、
チャートの年末株価は yfinance。

## 更新

`.github/workflows/update-asset-value.yml` が平日 16:20・20:20・翌朝 10:50 JST、SBIスクリーナーの CSV 取り込み後、
ページの「今すぐ選び直す」(`request-asset-value-update.yml`、Issue 経由)で動きます。
