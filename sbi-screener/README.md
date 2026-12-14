# SBIスクリーナー 共通データ

SBI証券のスクリーナーで書き出した CSV を、git-san-934.github.io のすべてのアプリから
同じ形で読めるようにする仕組みです。ページ: https://git-san-934.github.io/portal/sbi-screener/

## 毎日の更新(手動)

1. SBI証券のスクリーナーで CSV をダウンロードする(ファイル名はそのままでよい)
2. https://github.com/git-san-934/portal/upload/main/sbi-screener/inbox を開き、CSV をドラッグして「Commit changes」
3. GitHub Actions「SBIスクリーナー データ取り込み」(`.github/workflows/update-sbi-screener.yml`)が
   JSON に変換して `data/` を更新し、inbox の CSV を消して、Pages を再デプロイする(1〜2分)

項目の違う CSV(株価指標・信用残・時価総額など)は、何種類でも同じフォルダに入れて大丈夫です(まとめて1回でも、別々でも)。
同じ日のデータは銘柄コードで1つの表に重ねていくので、後から入れた CSV が前の CSV を消すことはありません。
同じ項目が複数の CSV にあるとき(株価など)は、後から入れたほうの値になります(空欄では上書きしません)。

その日に入れなかった種類の項目は、7日以内の前の日の値で補います(株価・前日比・当日の売買代金は補いません)。
項目ごとのデータの日付は `field_as_of` に入っています。

データの日付は、ファイル名に日付(`2026-12-14.csv` / `20261214.csv`)があればその日、
無ければアップロードした時刻(日本時間)で決めます。9:00 より前・土日に入れたものは前の平日のデータとみなします。

## ファイル

| ファイル | 中身 |
|---|---|
| `data/latest.json` | 最新日のデータ。アプリはふつうこれを読む。`sources` に取り込んだ CSV の一覧 |
| `data/latest.csv` | latest.json の全項目を1つにまとめた CSV(UTF-8。Excel で開ける。inbox に入れ直しても読める) |
| `data/history/YYYY-MM-DD.json` | 日ごとのデータ(信用残や PER の推移を見る用) |
| `data/index.json` | history にある日付の一覧 |
| `sbi-screener.js` | アプリから読むための部品 |
| `scripts/build.py` | CSV → JSON の変換 |

JSON は容量を減らすため列ごとの形(`cols` と `rows` の配列)です。`sbi-screener.js` を使うと
`{code, name, market, price, ...}` のオブジェクトに戻ります。

## アプリから使う

```html
<script src="https://git-san-934.github.io/portal/sbi-screener/sbi-screener.js"></script>
<script>
  SbiScreener.load().then(function (sbi) {
    sbi.asOf;          // データの日付
    sbi.get("7203");   // {code:"7203", name:"トヨタ自動車", price:3454, per:11.7, ...}
    sbi.rows;          // 全銘柄
  });
</script>
```

portal 以外のリポジトリ(tse-price-db など)も同じ git-san-934.github.io なので、そのまま読めます。

## 項目

| キー | 内容 | 元の列 |
|---|---|---|
| code / name / market | コード・銘柄名・市場(東P/東S/東G/東REIT など) | コード・銘柄名・市場 |
| price | 株価(円) | 現在値 |
| chg / chg_pct | 前日比(円)・(%) | 前日比(%) |
| per / pbr / eps / bps | PER・PBR・EPS・BPS | 同名の列 |
| value / value_avg | 当日・平均の売買代金(千円) | 日中売買代金・平均売買代金 |
| margin_buy / margin_sell | 信用買い残・売り残(株) | 信用残(買)・(売) |
| fy_month | 決算月 | 決算月 |
| mcap | 時価総額(百万円) | 時価総額(百万円) |
| div_yield | 配当利回り(%) | 配当利回り(%) |
| roe | ROE(%)。列が無いときは EPS÷BPS で計算 | (計算) |
| earn_yield | 益利回り(%)= EPS÷株価 | (計算) |
| margin_ratio | 信用倍率 = 買い残÷売り残 | (計算) |

SBI 側で列を増やしたときは、`scripts/build.py` の `COLUMNS` に1行足すと決まったキーで入ります。
足していない列も `extra` にそのまま入るので、取りこぼしはありません。
