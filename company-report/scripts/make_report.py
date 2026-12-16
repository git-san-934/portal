"""企業分析レポートを作り、../data/reports/<コード>.json と ../data/index.json に書く。お金はかからない(有料APIを使わない)。

使い方:
    python company-report/scripts/make_report.py 5949 3315        # レポートを作る(作り直す)
    python company-report/scripts/make_report.py --refresh          # 作ったレポート全部の株価・チャートだけ新しくする

GitHub Actions(.github/workflows/update-company-report.yml)から、ページの「作成指示」ボタン
(request-company-report.yml、Issue 経由)と、平日の取引終了後(--refresh)に動く。

もとにしているのは投資本 PART5「企業分析レポートの書き方」の8項目
(1 会社名 / 2 沿革と事業内容 / 3 業績推移 / 4 財務諸表の要約 / 5 財務指標 / 6 企業価値 / 7 投資判断 / 8 総括)。
AI は使わず、数字を本の目安(チェック表)にあてはめて、決まった言い回しで文章をつくる。

材料(すべて無料。ポータルの中にすでにある有価証券報告書のデータを優先して使う):
- 10期の EPS・配当・BPS・自己資本比率・キャッシュフロー・自社株買い: float-screen/data/screen.json(有報から作ったデータ)
- 有報の書類ID: ad-watch/data/edinet_docs.json(広告費ウォッチが集めた控え。無ければ EDINET の書類一覧を直近400日さかのぼる)
- 沿革・事業の内容・事業等のリスク・主要な経営指標等の推移(5期)・貸借対照表・損益計算書:
  上の書類IDの有報を EDINET API の CSV で読む(キーはほかのアプリと共用の Secrets の EDINET_API_KEY)
- 株価・時価総額・PER・PBR・信用残: sbi-screener/data/latest.json(取引終了後は東証株価データベースの終値)
- 業種: cyclical-value/data/sectors.json
- チャートの年末株価: yfinance(Yahoo Finance)。チャートは資産バリュー株選出(asset-value/)と同じ形
"""

import argparse
import csv
import html
import importlib.util
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "company-report"
DATA = APP / "data"
REPORTS = DATA / "reports"
SECTORS = ROOT / "cyclical-value" / "data" / "sectors.json"
EDINET_DOCS = ROOT / "ad-watch" / "data" / "edinet_docs.json"
EDINET_API = "https://api.edinet-fsa.go.jp/api/v2"
JST = timezone(timedelta(hours=9))
NOW = datetime.now(JST)

# 資産バリュー株選出と同じチャート・株価の取り方を使う
_spec = importlib.util.spec_from_file_location("select_value", ROOT / "asset-value" / "scripts" / "select_value.py")
av = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(av)


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def r2(v, n=2):
    return None if v is None else round(float(v), n)


def log(*a):
    print(*a, file=sys.stderr, flush=True)


# ================================================================ EDINET(有価証券報告書)

def edinet_get(path, params):
    key = os.environ.get("EDINET_API_KEY")
    if not key:
        raise RuntimeError("EDINET_API_KEY がありません")
    q = urllib.parse.urlencode(dict(params, **{"Subscription-Key": key}))
    req = urllib.request.Request(f"{EDINET_API}/{path}?{q}", headers={"User-Agent": "portal-company-report"})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            if i == 2:
                raise
            log(f"EDINET {path}: {e}。やり直します")
            time.sleep(3 * (i + 1))


def find_doc(code):
    """いちばん新しい有価証券報告書の書類ID。広告費ウォッチの控えになければ書類一覧をさかのぼる。"""
    docs = (load(EDINET_DOCS, {}) or {}).get("docs", {}).get(code)
    if docs:
        return sorted(docs)[-1][2]
    log(f"{code}: 書類IDの控えが無いので、EDINET の書類一覧を探します")
    day = NOW.date()
    for _ in range(400):
        day -= timedelta(days=1)
        try:
            res = json.loads(edinet_get("documents.json", {"date": day.isoformat(), "type": 2}))
        except Exception as e:  # noqa: BLE001
            log(f"  {day}: {e}")
            continue
        for d in res.get("results") or []:
            if ((d.get("secCode") or "")[:4].upper() == code and d.get("docTypeCode") == "120"
                    and d.get("ordinanceCode") == "010" and d.get("formCode") == "030000"):
                return d["docID"]
        time.sleep(0.15)
    return None


def parse_csv_zip(raw):
    """CSV(type=5)の zip を (要素ID, コンテキストID, 値) の並びにする。"""
    z = zipfile.ZipFile(io.BytesIO(raw))
    rows = []
    for name in z.namelist():
        if not name.endswith(".csv") or "jpcrp" not in name:  # 本体だけ(監査報告書などは除く)
            continue
        text = z.read(name).decode("utf-16", "replace")
        for row in csv.DictReader(io.StringIO(text), delimiter="\t"):
            el, ctx, val = (row.get("要素ID") or "").strip(), (row.get("コンテキストID") or "").strip(), row.get("値") or ""
            if el:
                rows.append((el, ctx, val))
    return rows


class _Text(HTMLParser):
    """HTML の断片を、表の行は「セル | セル」、段落は改行にしたテキストにする。表の行も返す。"""

    def __init__(self):
        super().__init__()
        self.out, self.rows, self.row, self.cell = [], [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            self.cell = []
        elif tag in ("p", "br", "div") and self.cell is None:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(re.sub(r"\s+", " ", "".join(self.cell)).strip())
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if any(self.row):
                self.rows.append(self.row)
                self.out.append("\n" + " | ".join(c for c in self.row if c) + "\n")
            self.row = None

    def handle_data(self, data):
        (self.cell if self.cell is not None else self.out).append(data)


def html_text(s):
    p = _Text()
    p.feed(s if "<" in s else html.escape(s))
    text = re.sub(r"[ \t　]+", " ", html.unescape("".join(p.out)))
    return re.sub(r"\n\s*\n+", "\n", text).strip(), p.rows


DATE_RE = re.compile(r"((?:18|19|20)\d{2}年\s*[0-9０-９]{1,2}月|(?:明治|大正|昭和|平成|令和)\s*[0-9０-９元]{1,2}年\s*[0-9０-９]{1,2}月)")


def split_history(text):
    """「1961年 ７月 設立1968年 ５月 移転…」のように改行のない沿革を、年月ごとの [年月, できごと] に分ける。"""
    text = re.sub(r"^.*?【沿革】", "", text)
    ms = list(DATE_RE.finditer(text))
    out = []
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        ev = text[m.end():end].strip(" 　|、")
        if ev:
            out.append([re.sub(r"\s+", "", m.group(1)), ev])
    return out


def fix_history(history):
    """前の版で1行にまとまってしまった沿革を分け直す。"""
    if len(history) == 1 and len(DATE_RE.findall(history[0][1])) >= 2:
        return split_history(history[0][0] + " " + history[0][1])
    return history


# 有報の「事業の内容」を中学生向けにまとめるための言い換え(AI は使わない)
EASY_WORDS = [
    ("子会社", "親の会社が株の半分以上を持っていて、実質的に動かしている会社"),
    ("関連会社", "株を2〜5割くらい持っていて、関係の深い会社"),
    ("連結", "親の会社と子会社をまとめて1つのグループとして数えること"),
    ("持分法", "関連会社のもうけのうち、持っている株の割合だけを自分のもうけに足す数え方"),
    ("セグメント", "会社の仕事を、事業の種類ごとに分けたまとまり"),
    ("企業集団", "親の会社と子会社・関連会社をあわせたグループ"),
    ("当社グループ", "この会社と子会社・関連会社をあわせたグループ"),
    ("工作機械", "金属をけずったり穴をあけたりして、機械の部品をつくる機械（機械をつくる機械）"),
    ("旋盤", "材料をくるくる回しながら刃物でけずる工作機械"),
    ("CNC", "コンピューターで動きを細かく決められること"),
    ("プレス", "金属の板を型ではさんで、強い力で押して形をつくる加工"),
    ("金型", "同じ形の部品をたくさんつくるための「型」"),
    ("加工委託", "仕事の一部を、ほかの会社にお願いしてやってもらうこと"),
    ("委託", "仕事をほかの会社にお願いすること"),
    ("受託", "ほかの会社から仕事を引き受けること"),
    ("製造販売", "自分でつくって、自分で売ること"),
    ("卸売", "メーカーから仕入れて、お店などにまとめて売ること"),
    ("小売", "お店でお客さんに直接売ること"),
    ("フランチャイズ", "看板やつくり方を貸して、ほかの人にお店を開いてもらうしくみ"),
    ("賃貸", "建物や土地を貸して、家賃をもらうこと"),
    ("不動産", "土地や建物のこと"),
    ("リース", "機械などを長い期間貸して、使用料をもらうこと"),
    ("メンテナンス", "売った機械などの点検や修理"),
    ("OEM", "ほかの会社のブランド名で売られる商品をつくること"),
    ("半導体", "スマホやパソコンの頭脳になる小さな電子部品"),
    ("素材", "ものをつくるもとになる材料"),
    ("ソリューション", "お客さんの困りごとを解決するしくみやサービス"),
    ("プラットフォーム", "たくさんの人や会社が使う「場」やしくみ"),
    ("物流", "ものを運んだり、倉庫で預かったりする仕事"),
    ("統括会社", "その地域のグループ会社をまとめて管理する会社"),
    ("清算", "会社をたたむための手続き"),
]

# どうやってお金をかせいでいるか(言葉があれば、やさしい言い方で書く)
EASY_WAYS = [
    (r"製造(?:、|及び|・)?販売|製造・販売|製造及び販売", "ものを自分たちでつくって売る"),
    (r"(?<!製造、)(?<!製造)販売(?!.*製造)", "商品を仕入れたりつくったりして売る"),
    (r"加工", "ほかの会社からたのまれた部品や材料を加工する"),
    (r"サービス・メンテナンス|メンテナンス|保守", "売った機械などの点検・修理でもかせぐ"),
    (r"卸売|卸販売", "メーカーから仕入れてお店などにまとめて売る"),
    (r"小売|店舗", "お店でお客さんに直接売る"),
    (r"フランチャイズ", "お店の看板を貸して使用料をもらう"),
    (r"賃貸|不動産", "土地や建物を貸して家賃をもらう"),
    (r"リース", "機械などを貸して使用料をもらう"),
    (r"建設|(?<!加)工事", "建物や道路などをつくる工事を請け負う"),
    (r"運送|輸送|物流", "ものを運ぶ・預かる"),
    (r"ソフトウェア|システム開発|情報処理", "コンピューターのしくみ（システム）をつくる"),
    (r"広告", "広告をのせる場所や広告づくりでかせぐ"),
    (r"保険", "保険でお金をあずかり、いざというときに払う"),
    (r"貸付|融資|銀行", "お金を貸して利息をもらう"),
]

COUNTRIES = ["アメリカ", "米国", "U.S.A", "USA", "メキシコ", "ブラジル", "カナダ", "イギリス", "英国", "ドイツ", "フランス",
             "オランダ", "イタリア", "スペイン", "ヨーロッパ", "欧州", "EUROPE", "中国", "上海", "広州", "杭州", "大連", "香港",
             "台湾", "韓国", "タイ", "THAILAND", "ベトナム", "VIETNAM", "インドネシア", "INDONESIA", "マレーシア", "シンガポール",
             "フィリピン", "インド", "INDIA", "オーストラリア", "MEXICO"]
COUNTRY_JA = {"米国": "アメリカ", "U.S.A": "アメリカ", "USA": "アメリカ", "MEXICO": "メキシコ", "英国": "イギリス",
              "EUROPE": "ヨーロッパ", "欧州": "ヨーロッパ", "上海": "中国", "広州": "中国", "杭州": "中国", "大連": "中国",
              "THAILAND": "タイ", "VIETNAM": "ベトナム", "INDONESIA": "インドネシア", "INDIA": "インド"}
_ZEN = str.maketrans("０１２３４５６７８９", "0123456789")


def easy_business(text, sales=None, employees=None, name=""):
    """有報の「事業の内容」から、中学生にもわかる「ひとことで言うと」と、仕事の柱・かせぎ方・言葉の説明をつくる。"""
    if not text:
        return None
    t = re.sub(r"^.*?【事業の内容】", "", text).translate(_ZEN)
    # 1) 何をしている会社か(有報の決まった言い回しから取り出す)
    main = None
    for pat in (r"主な事業(?:内容)?として(?!お)、?([^。]{4,80}?)(?:等)?を(?:営んで|行って|展開して)",
                r"([^。、]{4,60}?)(?:等)?を主な事業(?:内容)?と",
                r"([^。、]{4,60}?)(?:等)?を主たる事業(?:内容)?と",
                r"主として([^。]{4,80}?)(?:等)?を(?:営んで|行って)",
                r"(?:営んで|行って)いる事業は、?([^。]{4,80}?)(?:です|であります)"):
        m = re.search(pat, t)
        if m:
            main = m.group(1).strip("、。 ")
            break
    # 2) 仕事の柱(○○事業)
    pillars = []
    for m in re.finditer(r"([一-龥ァ-ヶーA-Za-zＡ-Ｚａ-ｚ・]{2,18}?事業)", t):
        w = re.split(r"会社名|事業内容|内容|名称|及び|並びに|当社|及|並", m.group(1))[-1]
        w = w.lstrip("・")
        if len(w) < 4 or "提供" in w:
            continue
        if re.match(r"^(当該|主な|主たる|各|同|本|両|全|当|上記|下記|次の|以下|関連する|その他の|こ)", w) or w in pillars:
            continue
        if re.search(r"(当社|グループ|会社|子会社|関係)", w):
            continue
        pillars.append(w)
    pillars = [p for p in pillars if not re.search(r"有限公司|LIMITED|Limited|株式会社|Inc|CO\.", p)]
    short = []
    for p in pillars:  # 表がつながって長くなった名前は、後ろに同じ名前があれば短いほうにそろえる
        q = next((x for x in pillars if x != p and p.endswith(x)), p)
        if q not in short:
            short.append(q)
    pillars = short[:6]
    # 3) グループの大きさ
    sub = re.search(r"子会社\s*(\d+)\s*社", t)
    aff = re.search(r"関連会社\s*(\d+)\s*社", t)
    # 4) 海外
    seen = []
    for c in COUNTRIES:
        if c in t:
            ja = COUNTRY_JA.get(c, c)
            if ja not in seen:
                seen.append(ja)
    # 5) かせぎ方
    ways = []
    scope = (main or "") + " " + " ".join(pillars) if (main or pillars) else t[:400]
    for pat, say in EASY_WAYS:
        if re.search(pat, scope) and say not in ways:
            ways.append(say)
    if ways and ways[0] == "ものを自分たちでつくって売る" and "商品を仕入れたりつくったりして売る" in ways:
        ways.remove("商品を仕入れたりつくったりして売る")
    if main:
        for a, b in (("の製造販売", "をつくって売ること"), ("の製造・販売", "をつくって売ること"), ("の製造、販売", "をつくって売ること"), ("及び", "と"), ("並びに", "と"), ("等", "など"), ("同周辺", "そのまわりの"), ("当社グループ", "この会社のグループ"),
                     ("製造、販売", "製造・販売"), ("当社", "この会社"), ("および", "と"), ("ならびに", "と"), ("の製造", "をつくること"), ("の販売", "を売ること"), ("の加工", "の加工")):
            main = main.replace(a, b)
    one = f"{name}は、" + (f"{main}をしている会社です。" if main else ("、".join(pillars[:3]) + "をしている会社です。" if pillars else "どんな仕事をしているかは下の原文を見てください。"))
    points = []
    if pillars:
        points.append(f"仕事の柱は {len(pillars)}つ：" + "・".join(pillars) + "。")
    if ways:
        points.append("お金のかせぎ方：" + "、".join(ways[:4]) + "。")
    if sub or aff:
        points.append("グループの会社：" + "・".join(x for x in [f"子会社 {sub.group(1)}社" if sub else "", f"関連会社 {aff.group(1)}社" if aff else ""] if x)
                      + "。親の会社だけでなく、グループみんなで仕事をしています。")
    if seen:
        points.append("海外にも拠点があります（" + "・".join(seen[:8]) + "）。外国の景気や、円高・円安の影響も受けます。")
    if sales:
        s = f"1年間の売上は約{sales:,.0f}億円"
        if employees:
            s += f"、グループで働く人は約{employees:,.0f}人"
        points.append(s + "です。")
    words = [[w, m] for w, m in EASY_WORDS if w in t][:10]
    return {"one": one, "points": points, "words": words}


CTX_RE = re.compile(r"^(CurrentYear|Prior([1-4])Year)(Duration|Instant)$")


def series(rows, pattern, exclude=None):
    """要素名が pattern にあう値を {何期前: 値} で返す(連結だけ。期の数が多く当期の値が大きい要素を使う)。"""
    found = {}
    for el, ctx, val in rows:
        name = el.split(":")[-1]
        if not re.search(pattern, name) or (exclude and re.search(exclude, name)):
            continue
        m = CTX_RE.match(ctx)
        if not m:
            continue
        try:
            v = float(val.replace(",", ""))
        except ValueError:
            continue
        found.setdefault(name, {})[int(m.group(2) or 0)] = v
    if not found:
        return {}
    return max(found.values(), key=lambda d: (len(d), abs(d.get(0, 0))))


def text_block(rows, name):
    for el, _ctx, val in rows:
        if el.split(":")[-1] == name and val.strip():
            return html_text(val)
    return "", []


def read_yuho_rows(code, rows, doc_id):
    """有報の CSV の行から、沿革・事業の内容・リスクと、5期の経営指標・貸借対照表・損益計算書を取り出す。"""
    meta = {el.split(":")[-1]: val for el, _c, val in rows if el.startswith("jpdei_cor:")}
    hist_text, hist_rows = text_block(rows, "CompanyHistoryTextBlock")
    history = []
    for r in hist_rows:
        cells = [c for c in r if c]
        if len(cells) >= 2 and re.search(r"\d{4}年|[昭平令]和|大正|明治", cells[0]):
            history.append([cells[0], " ".join(cells[1:])])
    if not history and hist_text:
        history = split_history(hist_text)
    business, _ = text_block(rows, "DescriptionOfBusinessTextBlock")
    risks, _ = text_block(rows, "BusinessRisksTextBlock")
    policy, _ = text_block(rows, "BusinessPolicyBusinessEnvironmentIssuesToAddressEtcTextBlock")

    def oku(d):  # 円 → 億円
        return {k: round(v / 1e8, 1) for k, v in d.items()}

    S = "SummaryOfBusinessResults$"
    summary = {
        "sales": oku(series(rows, r"^(NetSales|Revenue|OperatingRevenue|NetSalesOfCompletedConstructionContracts)\w*" + S, r"Cost|Ratio|Per|Growth|Profit|Loss")),
        "ordinary": oku(series(rows, r"^(OrdinaryIncome|ProfitLossBeforeTax|IncomeBeforeIncomeTaxes)\w*" + S, r"Ratio|Per")),
        "net": oku(series(rows, r"^(ProfitLossAttributableToOwnersOfParent|NetIncomeLoss)\w*" + S, r"Ratio|Per|Comprehensive")),
        "net_assets": oku(series(rows, r"^(NetAssets|EquityAttributableToOwnersOfParent)\w*" + S, r"PerShare|Ratio")),
        "assets": oku(series(rows, r"^(TotalAssets)\w*" + S)),
        "er": series(rows, r"^(EquityToAssetRatio|RatioOfOwnersEquityToGrossAssets)\w*" + S),
        "roe": series(rows, r"^(RateOfReturnOnEquity)\w*" + S),
        "ocf": oku(series(rows, r"OperatingActivities\w*" + S)),
        "icf": oku(series(rows, r"InvestingActivities\w*" + S)),
        "fincf": oku(series(rows, r"FinancingActivities\w*" + S)),
        "cash": oku(series(rows, r"^CashAndCashEquivalents\w*" + S)),
        "employees": series(rows, r"^NumberOfEmployees$"),
    }
    bs = {
        "cur_assets": oku(series(rows, r"^(CurrentAssets|TotalCurrentAssetsIFRS)$")),
        "cur_liab": oku(series(rows, r"^(CurrentLiabilities|TotalCurrentLiabilitiesIFRS)$")),
        "liabilities": oku(series(rows, r"^(Liabilities|LiabilitiesIFRS)$")),
        "inventory": oku(series(rows, r"^(Inventories|InventoriesCAIFRS|MerchandiseAndFinishedGoods)$")),
        "receivables": oku(series(rows, r"^(NotesAndAccountsReceivableTrade\w*|TradeAndOtherReceivablesCAIFRS)$")),
    }
    debt = {}
    for pat in (r"^ShortTermLoansPayable$", r"^LongTermLoansPayable$", r"^CurrentPortionOfLongTermLoansPayable$",
                r"^BondsPayable$", r"^CurrentPortionOfBonds$", r"^CommercialPapersLiabilities$",
                r"^(Borrowings|BondsAndBorrowings)(CL|NCL)IFRS$"):
        for k, v in series(rows, pat).items():
            debt[k] = debt.get(k, 0) + v
    bs["debt"] = oku(debt)
    pl = {
        "op": oku(series(rows, r"^(OperatingIncome|OperatingProfitLoss|OperatingIncomeLoss)(IFRS|USGAAP)?$")),
        "gross": oku(series(rows, r"^GrossProfit(IFRS)?$")),
    }
    shares = series(rows, r"^(TotalNumberOfIssuedSharesSummaryOfBusinessResults|NumberOfIssuedSharesAsOfFiscalYearEndIssuedSharesTotalNumberOfSharesEtc)$")
    return {
        "doc_id": doc_id, "period_end": meta.get("CurrentFiscalYearEndDateDEI"),
        "name": meta.get("FilerNameInJapaneseDEI"), "accounting": meta.get("AccountingStandardsDEI"),
        "history": history[:60], "business": business[:6000], "risks": risks[:3000], "policy": policy[:3000],
        "summary": summary, "bs": bs, "pl": pl, "shares": shares,
    }


def read_yuho(code):
    doc_id = find_doc(code)
    if not doc_id:
        raise RuntimeError("有価証券報告書が見つかりません")
    return read_yuho_rows(code, parse_csv_zip(edinet_get(f"documents/{doc_id}", {"type": 5})), doc_id)


# ================================================================ 数字を集める

def gather(code, sbi, sbi_date, scr, tse, sectors):
    b, r = sbi.get(code) or {}, scr.get(code) or {}
    if not b and not r:
        raise SystemExit(f"{code}: SBIスクリーナーにも有報データにも見つかりません")
    price, pdate = (float(b["price"]), sbi_date) if b.get("price") else (None, None)
    t = tse.get(code)
    if t and (not pdate or t[0] >= pdate):
        pdate, price = t
    k = price / float(b["price"]) if price and b.get("price") else 1
    mc = round(b["mcap"] * k / 100, 1) if b.get("mcap") else (round(r["mc"] / 100, 1) if r.get("mc") else None)
    dt = r.get("dt") or {}
    yuho, err = None, None
    try:
        yuho = read_yuho(code)
    except Exception as e:  # noqa: BLE001
        err = str(e)
        log(f"{code}: 有価証券報告書を読めませんでした ({e})")
    return {
        "c": code, "n": b.get("name") or r.get("n") or code, "market": b.get("market") or r.get("m") or "",
        "sector": sectors.get(code, ""), "price": price, "price_date": pdate, "mc": mc,
        "per": r2(b.get("per")), "pbr": r2(b.get("pbr") or r.get("pb")), "bps": b.get("bps") or r.get("bps"),
        "div_yield": b.get("div_yield"), "roe": r.get("roe"), "er": r.get("er"), "fy": r.get("fy"),
        "op_margin": r.get("om"), "sales_growth": r.get("sg"), "top_holder": r.get("top1"), "float_ratio": r.get("f"),
        "cash": r2(r["cash"] / 100, 1) if r.get("cash") is not None else None,
        "ocf": r2(r["oc"] / 100, 1) if r.get("oc") is not None else None,
        "icf": r2(r["ic"] / 100, 1) if r.get("ic") is not None else None,
        "fcf": r2(r["fc"] / 100, 1) if r.get("fc") is not None else None,
        "buyback": [[y, round((v or 0) / 100, 1)] for y, v in zip(dt.get("y") or [], dt.get("k") or [])],
        "ten": {k2: dt.get(k1) or [] for k1, k2 in (("y", "years"), ("e", "eps"), ("d", "dps"), ("b", "bps"), ("p", "payout"))},
        "yuho": yuho, "yuho_error": err,
    }


def rivals(code, scr, sbi, sectors, mc):
    """同じ東証33業種で、時価総額の近い会社を4社(数字の比較用)。"""
    sec = sectors.get(code)
    if not sec or not mc:
        return []
    out = []
    for c, r in scr.items():
        if c == code or sectors.get(c) != sec or not r.get("mc"):
            continue
        b = sbi.get(c) or {}
        m = (b.get("mcap") or r["mc"]) / 100
        out.append((max(m, mc) / min(m, mc), {
            "c": c, "n": b.get("name") or r["n"], "mc": round(m, 1), "per": r2(b.get("per") or r.get("pe")),
            "pbr": r2(b.get("pbr") or r.get("pb")), "er": r.get("er"), "om": r.get("om"), "roe": r.get("roe"),
            "dy": r2(b.get("div_yield")),
        }))
    return [x for _, x in sorted(out, key=lambda z: z[0])[:4]]


# ================================================================ 本の目安で文章をつくる

def grade(v, cuts, reverse=False):
    """cuts = A,B,C,D の境目。v がない → None。reverse=True は小さいほど良い。"""
    if v is None:
        return None
    for g, c in zip("ABCD", cuts):
        if (v <= c) if reverse else (v >= c):
            return g
    return "E"


def pct(v, d=1):
    return "—" if v is None else f"{v * 100:.{d}f}%"


def num(v, d=1):
    return "—" if v is None else f"{v:,.{d}f}"


def yrs(d, n=5):
    """{何期前: 値} → 古い順の値のリスト。"""
    return [d.get(i) for i in range(n - 1, -1, -1)]


def cagr(vals):
    v = [x for x in vals if x is not None]
    if len(v) < 2 or v[0] <= 0 or v[-1] <= 0:
        return None
    return (v[-1] / v[0]) ** (1 / (len(v) - 1)) - 1


def ratio(v):
    """有報の比率は % のことも小数のこともあるので小数にそろえる。"""
    if v is None:
        return None
    return v / 100 if abs(v) > 1.5 else v


def write(d, riv):
    """8項目の文章と評価を、本の目安にあてはめてつくる。"""
    y = d.get("yuho") or {}
    S, BS, PL = y.get("summary") or {}, y.get("bs") or {}, y.get("pl") or {}
    ten = d["ten"]
    eps = [v for v in ten["eps"] if v is not None]
    sales5, net5, ocf5 = yrs(S.get("sales", {})), yrs(S.get("net", {})), yrs(S.get("ocf", {}))
    if not any(v is not None for v in ocf5) and d.get("ocf") is not None:
        ocf5 = [None, None, None, None, d["ocf"]]  # 有報を読めなければ銘柄スクリーニングの直近の値
    op2 = yrs(PL.get("op", {}), 2)
    sales_last, net_last, op_last = sales5[-1], net5[-1], op2[-1]
    om = (op_last / sales_last) if op_last is not None and sales_last else d.get("op_margin")
    er = ratio(S.get("er", {}).get(0)) if S.get("er", {}).get(0) is not None else d.get("er")
    roe = ratio(S.get("roe", {}).get(0)) if S.get("roe", {}).get(0) is not None else d.get("roe")
    ca, cl = BS.get("cur_assets", {}).get(0), BS.get("cur_liab", {}).get(0)
    cur_ratio = ca / cl if ca and cl else None
    na, assets = S.get("net_assets", {}).get(0), S.get("assets", {}).get(0)
    roa = net_last / assets if net_last is not None and assets else None
    g_sales = cagr(sales5)
    if g_sales is None and d.get("sales_growth") is not None:
        g_sales = d["sales_growth"]
    cash = S.get("cash", {}).get(0)
    if cash is None:
        cash = d.get("cash")
    debt = BS.get("debt", {}).get(0) or 0
    net_cash = round(cash - debt, 1) if cash is not None else None
    mc, per, pbr, price = d.get("mc"), d.get("per"), d.get("pbr"), d.get("price")
    if per is None and price and eps and eps[-1] > 0:
        per = round(price / eps[-1], 2)
    dy = d["div_yield"] / 100 if d.get("div_yield") else (ten["dps"][-1] / price if ten["dps"] and ten["dps"][-1] and price else None)
    bb = [v for _, v in d.get("buyback", [])[-3:]]
    bb_yield = (sum(bb) / len(bb)) / mc if bb and mc else 0
    total_yield = (dy or 0) + bb_yield
    losses = sum(v < 0 for v in eps)
    name = y.get("name") or d["n"]
    sector = d.get("sector") or ""

    # ---- 1 会社名
    catch = f"{sector or '業種不明'}の会社。時価総額 約{num(mc, 0)}億円"
    if om is not None:
        catch += f"・営業利益率 {pct(om)}"
    if er is not None:
        catch += f"・自己資本比率 {pct(er, 0)}"

    # ---- 3 業績推移
    perf = []
    first_sales = next((v for v in sales5 if v is not None), None)
    if sales_last is not None:
        perf.append(f"売上高は直近5期で {num(first_sales)}億円 → {num(sales_last)}億円"
                    + (f"（1年あたり {pct(g_sales)} のペース）。" if g_sales is not None else "。"))
        perf.append("本の目安では売上が毎年10%以上のびていれば「成長企業」です。" + (
            "この会社はその目安を満たしています。" if g_sales is not None and g_sales >= 0.10 else
            "この会社はそこまでのびていません。" if g_sales is not None else ""))
    if any(v is not None for v in net5):
        neg = sum(1 for v in net5 if v is not None and v < 0)
        perf.append(f"最後に残るもうけ（純利益）は直近5期で {'・'.join(num(v) for v in net5)}億円。" + (f"赤字の年が{neg}回あります。" if neg else "5期とも黒字です。"))
    if eps:
        perf.append(f"1株利益（EPS）は{len(eps)}期のうち赤字が{losses}回" + (
            "。景気や事業の波で利益が大きく上下する会社です。" if losses >= 2 else "。" if losses else "で、安定して稼いでいます。"))

    # ---- 4 財務諸表の要約(急に変わった年)
    notes = []
    for label, vals in (("売上高", sales5), ("純利益", net5), ("営業キャッシュフロー", ocf5)):
        for i in range(1, len(vals)):
            a, b = vals[i - 1], vals[i]
            if a and b is not None and a > 0 and abs(b / a - 1) >= 0.3:
                when = f"{5 - i}期前→{f'{4 - i}期前' if i < 4 else '当期'}"
                if b < 0:
                    notes.append(f"{label}が{when}で黒字から赤字（{num(b)}億円）になっています。")
                else:
                    notes.append(f"{label}が{when}で{(b / a - 1) * 100:+.0f}%と大きく変わっています。")
    if notes:
        notes.append("大きく変わった年は、理由を有報の「経営者による財政状態、経営成績及びキャッシュ・フローの状況の分析」や決算短信で確かめましょう（本のアドバイス）。")
    elif sales_last is not None:
        notes.append("直近5期で、売上高・純利益・営業キャッシュフローが1年で3割以上動いた年はありません。")

    # ---- 5 財務指標
    ind = {
        "health": [
            ["自己資本比率", pct(er), "40%以上で安心・20%以下は危険" + ("（安心）" if er is not None and er >= 0.4 else "（危険）" if er is not None and er <= 0.2 else "")],
            ["流動比率", pct(cur_ratio, 0), "100%以上なら1年以内の支払いに困らない" + ("（OK）" if cur_ratio and cur_ratio >= 1 else "（注意）" if cur_ratio else "")],
            ["ネットキャッシュ（現金−借金）", f"{num(net_cash)}億円", "プラスなら実質無借金"],
        ],
        "profit": [
            ["営業利益率", pct(om), "5%以上で健全・10%以上で高収益"],
            ["ROE（自己資本利益率）", pct(roe), "10%以上が目安"],
            ["ROA（総資産利益率）", pct(roa), "5%以上が目安"],
        ],
        "growth": [
            ["売上高の成長率（年あたり）", pct(g_sales), "10%以上で成長企業"],
            ["EPS の赤字回数", f"{losses}回（{len(eps)}期）" if eps else "—", "少ないほど安定"],
        ],
    }

    # ---- 6 企業価値(厳しめ=清算価値の目安、強気=ふつうの PER で見た価値)
    sh = mc * 1e8 / price if mc and price else None
    if na is None and d.get("bps") and sh:
        na = round(d["bps"] * sh / 1e8, 1)
    low = None
    if na is not None:
        low = round(max(net_cash or 0, 0) + max(na - max(cash or 0, 0), 0) * 0.5, 1) if cash is not None else round(na * 0.6, 1)
    pos = [v for v in eps[-5:] if v > 0]
    high = round(sum(pos) / len(pos) * 15 * sh / 1e8 + max(net_cash or 0, 0), 1) if pos and sh else None
    val_comment = []
    if mc:
        if low is not None:
            val_comment.append(f"厳しめに見た価値 {num(low)}億円は、時価総額 {num(mc)}億円の{low / mc:.1f}倍。" + ("会社の財産より安く売られています。" if low > mc else ""))
        if high is not None:
            val_comment.append(f"ふつうの評価（PER15倍）なら {num(high)}億円で、時価総額の{high / mc:.1f}倍。")
        if low is not None and high is not None:
            val_comment.append("本の例（かつや）は「悪くても2倍、よければ6倍以上」でした。2倍以上の余地があるかが目安です。")

    # ---- 7 投資判断(本の7項目を数字で A〜E)
    ratings = [
        ["収益力から見た割安性", grade(per if per and per > 0 else None, (8, 12, 16, 25), reverse=True) or ("E" if eps and eps[-1] < 0 else "—"), (f"PER {num(per)}倍（低いほど割安。ふつうは15倍前後）" if per and per > 0 else "いまは赤字のため PER で測れない")],
        ["資産から見た割安性", grade(pbr, (0.5, 0.8, 1.0, 1.5), reverse=True) or "—", f"PBR {num(pbr, 2)}倍（1倍未満なら財産より安い）"],
        ["成長性", grade(g_sales, (0.15, 0.10, 0.05, 0.0)) or "—", f"売上の成長率 年{pct(g_sales)}（10%以上で成長企業）"],
        ["財務健全性", grade(er, (0.6, 0.4, 0.3, 0.2)) or "—", f"自己資本比率 {pct(er)}・流動比率 {pct(cur_ratio, 0)}"],
        ["収益性", grade(om, (0.15, 0.10, 0.05, 0.0)) or "—", f"営業利益率 {pct(om)}・ROE {pct(roe)}"],
        ["事業素質", ("A" if losses == 0 and om and om >= 0.10 else "B" if losses == 0 else "C" if losses == 1 else "D" if losses <= 3 else "E") if eps else "—", f"EPS の赤字 {losses}回・利益の安定さ"],
        ["株主重視姿勢", (grade(total_yield, (0.06, 0.04, 0.025, 0.01)) if mc else None) or "—", f"配当利回り {pct(dy)}＋自社株買い（3期平均）{pct(bb_yield)}"],
    ]
    if ratings[3][1] in "ABCD" and ratings[3][1] != "—" and cur_ratio is not None and cur_ratio < 1:
        ratings[3][1] = chr(ord(ratings[3][1]) + 1)  # 流動比率100%未満は1段下げる

    # ---- 危ない会社のサイン(○ = 当てはまらない、× = 当てはまる)
    def sig(safe, label, memo):
        return [label, "—" if safe is None else ("○" if safe else "×"), memo]

    inv, rec = yrs(BS.get("inventory", {}), 2), yrs(BS.get("receivables", {}), 2)
    grow = sales_last / sales5[-2] if sales_last and sales5[-2] else None
    inv_ok = None if not (inv[0] and inv[1] and grow) else inv[1] / inv[0] <= grow * 1.2
    rec_ok = None if not (rec[0] and rec[1] and grow) else rec[1] / rec[0] <= grow * 1.2
    shv = [v for v in yrs(y.get("shares") or {}) if v]
    danger = [
        sig(None if cur_ratio is None else cur_ratio >= 0.8, "流動負債が流動資産よりずっと多い", f"流動比率 {pct(cur_ratio, 0)}"),
        sig(None if er is None else er > 0.2, "自己資本比率が20%以下", pct(er)),
        sig(None if na is None else na > 0, "純資産がマイナス（債務超過）", f"純資産 {num(na)}億円"),
        sig(inv_ok, "在庫が売上よりずっと速く増えている", "前期→当期" if inv_ok is not None else "データなし"),
        sig(rec_ok, "売掛金が売上よりずっと速く増えている", "前期→当期" if rec_ok is not None else "データなし"),
        sig(None if not any(v is not None for v in ocf5) else all(v is None or v >= 0 for v in ocf5),
            "営業キャッシュフローがマイナスの年がある", "直近5期: " + "・".join(num(v) for v in ocf5) + "億円"),
        sig(None if len(shv) < 2 else shv[-1] <= shv[0] * 1.05, "増資で株の数が増えている",
            f"直近5期で {(shv[-1] / shv[0] - 1) * 100:+.1f}%" if len(shv) >= 2 else "データなし"),
    ]

    good = [f"{x[0]}（{x[1]}）" for x in ratings if x[1] in ("A", "B")]
    bad = [f"{x[0]}（{x[1]}）" for x in ratings if x[1] in ("D", "E")]
    strengths = [f"{x[0]}が{x[1]}：{x[2]}" for x in ratings if x[1] in ("A", "B")]
    if net_cash is not None and mc and net_cash > mc * 0.5:
        strengths.append(f"ネットキャッシュ {num(net_cash)}億円が時価総額の半分以上ある")
    weaknesses = [f"{x[0]}が{x[1]}：{x[2]}" for x in ratings if x[1] in ("D", "E")]
    weaknesses += [f"危ない会社のサイン「{x[0]}」に当てはまる（{x[2]}）" for x in danger if x[1] == "×"]
    if d.get("top_holder") and (d.get("float_ratio") or 1) < 0.3:
        weaknesses.append(f"自由に売買される株が少ない（筆頭株主 {d['top_holder']}）。大事なことを大株主が決められる会社です。")

    # ---- 8 総括(90秒で話せる長さ)
    summ = [f"{name}は、{sector + 'の' if sector else ''}会社です。"]
    if sales_last is not None:
        summ.append(f"売上は約{num(sales_last, 0)}億円" + (f"で、本業のもうけは売上の{pct(om, 0)}" if om is not None else "") + "。")
    if good:
        summ.append("本の通信簿で良いのは " + "・".join(good) + "。")
    if bad:
        summ.append("弱いのは " + "・".join(bad) + "。")
    if any(x[1] == "×" for x in danger):
        summ.append("危ない会社のサインに当てはまるものがあるので、理由を必ず確かめましょう。")
    if any(x[1] == "A" for x in ratings):
        summ.append("著者は「どれか1つでもAがあれば良い材料」と言っています。あとは、なぜ安いのか・これからのびるのかを、決算資料や実際のお店・商品を見て自分の言葉で説明できるかがポイントです。")
    else:
        summ.append("Aの項目がないので、買う理由は数字の外（新しい商品・出店の余地・業界の変化など）で見つける必要があります。")

    return {
        "name": name, "catch": catch, "history": fix_history(y.get("history") or []),
        "business": y.get("business") or "", "policy": y.get("policy") or "", "risks": y.get("risks") or "",
        "business_easy": easy_business(y.get("business") or "", sales_last, S.get("employees", {}).get(0), name),
        "performance": "".join(perf), "statements": "".join(notes),
        "indicators": ind,
        "valuation": {"low": low, "high": high,
                      "method": "厳しめ＝清算価値の目安（ネットキャッシュ＋現金以外の純資産の半分。急いで財産を売ると安くなるため）。強気＝直近5期の黒字の年の平均EPS×PER15倍（ふつうの評価）×株数＋ネットキャッシュ。",
                      "comment": "".join(val_comment)},
        "ratings": ratings, "strengths": strengths, "weaknesses": weaknesses, "danger": danger,
        "rivals": riv, "summary": "".join(summ),
        "sources": [x for x in [
            ["有価証券報告書（EDINET）" + (f" 書類ID {y['doc_id']}" if y.get("doc_id") else ""), "https://disclosure2.edinet-fsa.go.jp/"] if y.get("doc_id") else None,
            ["株探（決算・キャッシュフローの推移）", f"https://kabutan.jp/stock/finance?code={d['c']}"],
            ["IR BANK（長期の業績）", f"https://irbank.net/{d['c']}"],
        ] if x],
    }


# ================================================================ チャート(資産バリュー株選出と同じ)

def make_chart(d, r, sbi, sbi_date, monthly):
    if not r or not d.get("price"):
        return None
    x = {"c": d["c"], "n": d["n"], "mc": d["mc"], "pdate": d["price_date"], "price": round(d["price"], 1)}
    bps = d.get("bps") or ((r.get("dt") or {}).get("b") or [None])[-1]
    ch = av.build_chart(x, r, monthly, bps or 0, av.margin_of(d["c"], sbi, sbi_date))
    if not bps:
        ch["bps"] = ch["bps"][:-1]
    return ch


# ================================================================ 書き出す

def update_index():
    items = []
    for f in sorted(REPORTS.glob("*.json")):
        rep = load(f)
        if not rep:
            continue
        w = rep.get("writeup") or {}
        items.append({"c": rep["c"], "n": rep["n"], "sector": rep["data"].get("sector", ""), "date": rep["date"],
                      "catch": w.get("catch", ""), "ratings": [x[1] for x in w.get("ratings", [])],
                      "price_at": rep.get("price_at"), "price": rep["data"].get("price")})
    items.sort(key=lambda x: (x["date"], x["c"]), reverse=True)
    doc = {"updated": NOW.strftime("%Y-%m-%d %H:%M"), "reports": items}
    (DATA / "index.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def refresh(rep, sbi, sbi_date, scr, tse, monthly):
    """文章はそのまま、株価とチャートだけ新しくする。"""
    code, d = rep["c"], rep["data"]
    b = sbi.get(code) or {}
    if b.get("price"):
        price, pdate = float(b["price"]), sbi_date
        t = tse.get(code)
        if t and t[0] >= pdate:
            pdate, price = t
        d.update(price=price, price_date=pdate,
                 mc=round(b["mcap"] * price / float(b["price"]) / 100, 1) if b.get("mcap") else d.get("mc"))
    m = monthly.get(code)
    if m or not rep.get("chart"):
        rep["chart"] = make_chart(d, scr.get(code), sbi, sbi_date, m or [])
    elif d.get("price"):  # 年末株価を取れなければ、前のチャートに現在値だけ差し替える
        rep["chart"]["p"] = rep["chart"]["p"][:-1] + [[d["price_date"], round(d["price"], 1)]]
        rep["chart"]["cur"] = round(d["price"], 1)
    rep["refreshed"] = NOW.strftime("%Y-%m-%d %H:%M")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("codes", nargs="*")
    ap.add_argument("--refresh", action="store_true", help="作ったレポート全部の株価とチャートだけ新しくする")
    ap.add_argument("--rewrite", action="store_true", help="作ったレポート全部の文章だけ、保存してある数字から作り直す")
    a = ap.parse_args()
    REPORTS.mkdir(parents=True, exist_ok=True)
    sbi_doc = av.load_json(av.SBI)
    sbi, sbi_date = av.sbi_rows(sbi_doc), sbi_doc["as_of"]
    scr = {r["c"]: r for r in av.load_json(av.SCREEN)["rows"]}
    tse = av.load_tse()
    sectors = (load(SECTORS, {}) or {}).get("map", {})

    codes = []
    for c in a.codes:
        c = c.strip().upper().removesuffix(".T")
        if re.fullmatch(r"[0-9][0-9A-Z]{3}", c):
            codes.append(c)
        else:
            log(f"{c}: 4けたの証券コードではないのでとばします")
    if a.rewrite:
        for f in sorted(REPORTS.glob("*.json")):
            rep = load(f)
            if rep:
                rep["writeup"] = write(rep["data"], rep["writeup"].get("rivals") or [])
                f.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
                print(f"{rep['c']} {rep['n']}: 文章を作り直しました")
        update_index()
        Path("summary.txt").write_text("文章の作り直し", encoding="utf-8")
        return
    if a.refresh:
        codes = [f.stem for f in sorted(REPORTS.glob("*.json"))]
    done = []
    monthly = av.fetch_year_prices(codes) if codes else {}
    for code in codes:
        path = REPORTS / f"{code}.json"
        if a.refresh:
            rep = load(path)
            if rep:
                refresh(rep, sbi, sbi_date, scr, tse, monthly)
                path.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
            continue
        d = gather(code, sbi, sbi_date, scr, tse, sectors)
        rep = {
            "c": code, "n": d["n"], "date": NOW.strftime("%Y-%m-%d"), "made": NOW.strftime("%Y-%m-%d %H:%M"),
            "price_at": d.get("price"), "data": d, "writeup": write(d, rivals(code, scr, sbi, sectors, d.get("mc"))),
            "chart": make_chart(d, scr.get(code), sbi, sbi_date, monthly.get(code, [])),
        }
        path.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        done.append(f"{code} {d['n']}")
        print(f"{code} {d['n']}: レポートを作りました(有報 {'OK' if d.get('yuho') else 'なし: ' + str(d.get('yuho_error'))})")
    update_index()
    Path("summary.txt").write_text("・".join(done) or "株価・チャート更新", encoding="utf-8")
    if a.codes and not a.refresh and not done:
        raise SystemExit("レポートを1つも作れませんでした")


if __name__ == "__main__":
    main()
