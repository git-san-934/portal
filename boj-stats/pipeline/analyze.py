#!/usr/bin/env python3
"""蓄積した日銀統計から変化（急変・トレンド転換・高値/安値更新）を検知し、レポートを書く。

使い方:
  python3 analyze.py            # reports/YYYY-MM-DD.md と reports/latest.json を出力
  python3 analyze.py --days 5   # 直近5観測以内に起きた変化も拾う（週次でまとめて見るとき）

検知ルール（系列の kind と頻度で切替）:
  急変      : 前回比の変化が過去の変化の標準偏差の2.5倍超（zスコア）。金利系は変化幅(bp)で判定し、
              0.05%pt以上の動きも急変扱い（政策金利の変更を確実に拾うため）
  トレンド転換: 短期移動平均が長期移動平均を上抜け/下抜け（日次 20/60、旬次 6/18、月次 3/12）
  高値/安値更新: 過去1年（日次250観測、月次12観測）の最高値・最安値を更新
資産クラスとの関係は一般的な傾向の整理であり、個別の売買推奨ではない。
"""
import csv, datetime as dt, json, math, os, statistics, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
REPORTS = os.path.join(ROOT, "reports")

PARAMS = {
    "D": {"short": 20, "long": 60, "vol_win": 60, "year": 250},
    "J": {"short": 6, "long": 18, "vol_win": 36, "year": 36},  # 旬次（営業毎旬報告）: 2か月/6か月の移動平均
    "M": {"short": 3, "long": 12, "vol_win": 24, "year": 12},
    "Q": {"short": 2, "long": 4, "vol_win": 12, "year": 4},
}
Z_THRESHOLD = 2.5
RATE_STEP = 0.05  # 日次の金利系で急変とみなす最小変化幅（%pt）

# 系列ごとの「上昇したとき」に一般に言われる資産クラスへの影響。下落時は逆方向。
IMPLICATIONS = {
    "STRDCLUCON": "短期金利の上昇は利上げ・引締め方向のシグナル。一般に債券（特に短中期）価格には下押し、円には上昇（円高）圧力、"
                  "銀行株には利ざや改善期待でプラス、REIT・不動産や高PERのグロース株には逆風とされる。",
    "MADR1Z@D":   "基準貸付利率は政策金利の変更に連動しやすい。上昇なら利上げ局面入り/継続を示し、影響はコールレート上昇時と同方向でより強い。",
    "STRDCLUCV":  "出来高の増加は短期金融市場の取引活発化（金利がつく環境への移行、市場機能の回復）を示すことが多い。直接の価格シグナルではなく、金利変化の裏付けとして見る。",
    "FXERD04":    "ドル円の上昇（円安）は一般に輸出関連株や外貨建て資産の円換算額にプラス、輸入物価経由で物価上昇圧力となり、日銀の引締め観測を強めることがある。",
    "FXERD31":    "ユーロドルの上昇はドル全面安を示す。ドル円と合わせて見ると、円安/円高がドル要因か円要因かの切り分けに使える。",
    "MABS1AN11":  "マネタリーベースの伸び鈍化・減少は量的引締め（QT）の進行を示し、長期金利の上昇圧力、債券には逆風、利ざや面で銀行株には相対的にプラスとされる。拡大はその逆。",
    "MABS1AN11@": "前年比の低下は資金供給の縮小ペース加速を示す（マネタリーベース残高と同じ解釈）。",
    "MABS1AN113": "日銀当座預金の減少は資金供給の縮小（国債買入減額や償還）を反映。長期金利上昇・円高方向の圧力とされる。",
    "MASDM@07":   "日銀当座預金の減少は資金供給の縮小を反映。長期金利上昇・円高方向の圧力とされる。",
    "MASDM58":    "国債買入の減少は日銀の国債需要の後退を意味し、長期金利の上昇（債券価格の下落）圧力となりやすい。",
    "JGB10Y":     "10年債利回りの上昇は債券価格の下落を意味し、住宅ローン固定金利や企業の借入コストの上昇、REIT・高PER株には逆風、利ざや面で銀行・保険株には追い風とされる。日米金利差が縮めば円高要因にもなりうる。",
    "JGB2Y":      "2年債利回りは今後1〜2年の政策金利予想をよく映す。上昇は追加利上げ観測の強まりを示す。",
    "JGB30Y":     "超長期金利の上昇は財政や物価への懸念（タームプレミアム）の高まりを映すことが多く、生保・年金の需要動向にも左右される。",
    "PRCG20_2200000000%": "企業物価の上昇率の高まりは、川下の消費者物価への転嫁を通じて日銀の利上げ観測を強めやすい。一般に債券には逆風、価格転嫁力のある企業には相対的にプラスとされる。",
    "PRCG20_2200000000": "企業物価指数の上昇は仕入れコストの上昇を示す（前年比の説明を参照）。",
    "PRCG20_2600000000%": "円ベースの輸入物価の上昇は、円安や資源高による輸入インフレを示す。数か月遅れで企業物価・消費者物価に波及しやすい。",
    "PRCG20_2400000000%": "円ベースの輸出物価の上昇は、円安や海外価格の上昇で輸出企業の円建て手取りが増えていることを示し、輸出関連企業の収益に追い風とされる。輸入物価との差は交易条件の目安になる。",
    "PRCS20_5200000000%": "企業向けサービス価格は人件費の比率が高く、賃金上昇の価格転嫁を映す。上昇が続けば物価の基調の強さを示し、利上げ観測につながりやすい。",
    "MAM1YAM2M2MO": "マネーストック（M2）の伸びは世の中に出回るお金の増え方。伸びの鈍化は金融引き締めや貸出の減速を映しやすい。",
    "MAM1YAM3M3MO": "M3の伸び鈍化は預金の増え方が弱まっていることを示し、金融環境の引き締まりの目安になる。",
    "FAAPOBAL1@": "銀行貸出の伸びは企業・家計の資金需要を映す。金利上昇局面でも伸びが続けば景気の底堅さ、急減速なら引き締め効果の表れとされる。",
    "DLLR2CIDBNL1": "新規貸出金利の上昇は政策金利の引き上げが企業・家計の借入コストに波及していることを示す。銀行の利ざや改善にはプラス、借り手には負担増。",
    "DLLR2CIDBST1": "貸出残高全体の平均金利。新規金利より遅れて動き、銀行収益の改善ペースの目安になる。",
    "STTACLUTS1": "無担保コールの残高増加は、金利のある世界への移行で短期市場の取引が戻っていることを示す。",
    "DLLSDLPB": "企業の資金需要DIの上昇は設備投資・運転資金の需要増を示し、景気の強さの目安。",
    "DLLSDLPH": "個人の資金需要DI（住宅ローン等）。金利上昇で低下しやすく、住宅関連の需要の目安。",
    "TK99F1000601GCQ01000": "短観の大企業製造業の業況判断DI。上昇は景況感の改善を示し、一般に株式にはプラス、日銀の利上げを後押しする材料とされる。",
    "TK99F2000601GCQ01000": "大企業非製造業の業況判断DI。内需・サービス業の景況感の目安。",
    "TK99F0000204HCQ00000": "企業が予想する1年後の物価上昇率。高止まりはインフレ期待の定着を示し、日銀の利上げ判断に影響しやすい。",
    "FOF_FFAS430A900": "家計の金融資産残高。株価や預金の動きで増減する。",
    "FOF_FFAS430A100": "家計の現金・預金。金利上昇で預金の魅力が増すかどうかの目安。",
    "FOF_FFAS430A334": "家計が持つ株式・投資信託。株価と家計の投資行動（貯蓄から投資へ）を映す。",
    "BPBP6JYNCB": "経常収支の黒字拡大は海外から稼ぐ力の強さを示し、中長期的には円高要因とされる。ただし黒字の中心が第一次所得（海外で再投資されやすい）だと円買いにつながりにくい。",
    "BPBP6JYNTB": "貿易収支の悪化（赤字拡大）は円を売ってドルを買う実需が増えることを意味し、円安要因とされる。資源価格や円安で輸入額が膨らむと悪化しやすい。",
    "BPBP6JYNSN": "サービス収支。旅行（インバウンド）の黒字とデジタル関連の赤字の差し引き。",
    "BPBP6JYNPIN": "第一次所得収支は海外投資からの利子・配当。日本の経常黒字の柱だが、多くは海外に再投資され円買いにつながりにくいとされる。",
    "BPBP6JYNFB": "金融収支のプラスは日本からの資金流出（対外資産の増加）を示す。",
    "BPBP6JYNFB1": "直接投資のプラスは日本企業の海外投資（M&A・工場など）が海外からの投資を上回っていることを示し、円売り要因になりやすい。",
    "BPBP6JYNFB2": "証券投資のプラスは日本からの外国証券購入（対外証券投資）が多いことを示す。国内金利の上昇で国内回帰が進むと縮小しやすい。",
    "BPBP6JYNSN2": "旅行収支の黒字はインバウンド消費。円安で拡大しやすく、観光・小売株の業績に関係する。",
    "BPBP6JYNSN906": "知的財産権等使用料。海外子会社からのロイヤルティ受取が中心で黒字になりやすい。",
    "BPBP6JYNSN907": "通信・コンピュータ・情報サービスの赤字は、クラウドなど海外デジタルサービスへの支払い（いわゆるデジタル赤字）を映す。",
    "CPI_ALL_YOY": "消費者物価の上昇率。2%を上回る状態が続くと日銀の利上げ継続の根拠になりやすく、債券には逆風、実質金利の低下を通じて円安要因にもなりうる。",
    "CPI_CORE_YOY": "日銀が物価目標で重視する「生鮮食品を除く総合（コアCPI）」。2%目標との距離が利上げ判断の中心になる。",
    "CPI_CORECORE_YOY": "エネルギーも除いた「コアコアCPI」は物価の基調（賃金・サービス価格の転嫁）を映す。これが2%を超えて続くかが利上げ継続の鍵とされる。",
    "CPI_TKY_CORE_YOY": "東京都区部のコアCPIは全国より約1か月早く公表され、全国の先行指標として市場が注目する。",
    "CPI_TKY_ALL_YOY": "東京都区部の総合。全国の先行指標。",
    "CPI_TKY_CORECORE_YOY": "東京都区部のコアコア。物価の基調を早めに確認できる。",
    "CTI_TOTAL_REAL_YOY": "総消費動向指数（実質）は家計消費全体の動き。伸びがプラスなら個人消費が物価上昇を上回って増えていることを示し、景気や利上げ継続の支えになる。",
    "CTI_TOTAL_REAL": "総消費動向指数（実質）の水準。",
    "LFS_UNEMP_RATE": "完全失業率の上昇は労働需給の緩みを示し、賃金上昇の勢いが弱まる要因。利上げ観測の後退につながりやすく、債券にはプラス、円安方向とされる。",
    "LFS_EMPLOYED": "就業者数の増加は雇用の底堅さを示し、個人消費や賃金の下支えになる。",
    "JUCHU_CORE": "設備投資の先行指標。民需(船舶・電力を除く)の増加は数か月先の設備投資の強さを示し、景気の底堅さとして株式(特に機械・資本財)にプラス、日銀の利上げ判断を後押ししやすい。月々の振れが大きいので3か月移動平均で見る。",
    "JUCHU_MFG": "製造業からの機械受注。製造業の設備投資意欲を示し、輸出・生産の先行きとあわせて見る。",
    "JUCHU_NONMFG": "非製造業(船舶・電力を除く)からの機械受注。人手不足対応のソフトウェア・省力化投資などサービス業の設備投資を映す。",
    "JUCHU_FOREIGN": "海外からの機械受注。海外の設備投資需要を示し、輸出や円相場の影響を受けやすい。",
    "CI_LEADING": "景気の数か月先を示す指数。上昇は景気拡大の継続を示唆し株式にプラス、金利上昇・円高方向の材料とされる。",
    "CI_COINCIDENT": "景気の現状を示す指数。内閣府の基調判断(改善・足踏み・悪化など)はこの指数の動きで機械的に決まる。上昇は景気拡大で、株式にプラス、日銀の利上げ判断を後押ししやすい。",
    "CI_LAGGING": "景気に遅れて動く指数(雇用・在庫・物価など)。景気の転換点を後から確認するのに使う。",
    "IIP_PROD": "鉱工業(製造業など)の生産量。上昇は景気拡大を示し、輸出・設備投資とあわせて景気の現状を見る中心指標。GDPの財の部分の動きを先取りする。",
    "IIP_SHIP": "鉱工業の出荷量。需要の強さを示す。出荷が生産より強ければ在庫が減り、増産につながりやすい。",
    "IIP_INV": "鉱工業の在庫量。出荷が弱いまま在庫が増えると減産(在庫調整)の前触れとされる。",
    "IIP_INV_RATIO": "在庫÷出荷の比率。上昇は需要に比べて在庫がだぶつき始めたことを示し、生産の下押し要因とされる。",
    "MK_WAGE_YOY": "名目賃金(現金給与総額)の伸び。賃金上昇の持続は日銀が利上げの条件とする「賃金と物価の好循環」の中心指標で、上振れは利上げ観測を強め、債券には逆風、円高方向とされる。",
    "MK_SCHED_YOY": "基本給にあたる所定内給与の伸び。賞与や残業に左右されず、賃金の基調(ベースアップの浸透)を見るのに使う。",
    "MK_REAL_YOY": "物価上昇を差し引いた実質賃金の伸び。プラスが定着すると消費の回復が見込まれ、景気・物価の持続性を示す材料になる。",
    "SVC_SALES_YOY": "サービス産業の売上高の伸び。個人・企業のサービス需要の強さを示し、物価（サービス価格）の上昇とあわせて見ると実質的な需要の強さがわかる。",
    "SVC_ICT_YOY": "情報通信業の売上高。IT・通信投資の強さの目安。",
    "SVC_HOTEL_FOOD_YOY": "宿泊・飲食の売上高。インバウンドや外食需要を映し、旅行・外食関連株に関係する。",
    "POP_TOTAL": "総人口の減少は長期的な内需の縮小要因。",
    "POP_NET_MIGRATION": "社会増減（入国−出国）のプラスは外国人の流入超を示し、人手不足の緩和や住宅需要の下支えになりうる。",
    "KAKEI_CONS_REAL_YOY": "家計の実質消費の伸び。マイナスが続くと物価上昇に消費が追いついていないことを示し、日銀の利上げ判断を慎重にさせやすい。月ごとの振れが大きい点に注意。",
    "KAKEI_GOODS_REAL_YOY": "モノへの実質支出。物価高の影響を受けやすく、小売関連の需要の目安。",
    "KAKEI_SVC_REAL_YOY": "サービスへの実質支出。外食・旅行・娯楽などの需要の強さの目安。",
    "KAKEI_CONS_AMOUNT": "1世帯当たりの名目の消費支出額。季節性が大きいので前年同月と比べて見る。",
    "KOURI_TKY_RICE": "コメ5kgの店頭価格。消費者物価の食料を左右し、家計の体感物価に影響する。",
    "KOURI_TKY_EGG": "鶏卵の店頭価格。鳥インフルエンザなど供給要因で動きやすい。",
    "KOURI_TKY_GASOLINE": "ガソリンの店頭価格。原油価格・為替・補助金の影響を受け、消費者物価のエネルギーを左右する。",
    "IDOU_TOKYO_AREA_NET": "東京圏への人口の流入超過。首都圏の住宅需要や不動産（REIT）の下支え要因。3〜4月の転勤・進学期に大きく膨らむ季節性がある。",
    "IDOU_TOKYO_NET": "東京都への流入超過。都心の住宅・オフィス需要の目安。3〜4月に大きい季節性がある。",
    "TRADE_EXPORTS": "通関ベースの輸出額。国際収支より約1か月半早く出る。海外景気と円安の影響を受け、製造業・輸出関連株の業績の先行指標。",
    "TRADE_IMPORTS": "通関ベースの輸入額。原油・LNGなど資源価格と円安で膨らみやすい。",
    "TRADE_BALANCE": "貿易収支（通関ベース、原数値）の赤字拡大は円売りの実需を示し、円安要因とされる。1月は赤字、3月は黒字に振れやすい季節性があるので前年同月と比べる。",
    "TRADE_EXPORTS_YOY": "輸出の伸び。数量の増減に加え円安による円建て金額の膨らみも含む点に注意。",
    "TRADE_IMPORTS_YOY": "輸入の伸び。資源価格・為替の動きを強く映す。",
    "TRADE_EX_USA": "米国向け輸出。自動車が中心で、米国の景気と関税の影響を受けやすい。",
    "TRADE_EX_CHINA": "中国向け輸出。半導体製造装置・電子部品・化学品が多く、中国の景気と輸出規制の影響を受ける。",
    "TRADE_EX_TAIWAN": "台湾向け輸出。半導体の受託製造（TSMCなど）向けの装置・材料・部品が多く、AI・半導体の設備投資の目安。",
    "TRADE_EX_TW_NAND": "台湾向けのフラッシュメモリ（組立済み）。NAND の需要と価格の動きを映す。",
    "TRADE_EX_TW_DRAM": "台湾向けの DRAM（組立済み）。日本からの出荷は小さく、月ごとの振れが大きい。",
    "TRADE_EX_TW_MEM_DIE": "台湾向けのメモリのウエハー・チップ（未組立）。台湾で組み立てるNANDなどの素材で、メモリ需要の先行指標。",
    "TRADE_EX_TW_MLCC": "台湾向けの積層セラミックコンデンサ。スマホ・PC・AIサーバーの部品需要を映し、村田製作所など電子部品株に関係する。",
    "TRADE_EX_TW_IC": "台湾向けの集積回路の合計（メモリ・ロジックなど）。",
    "TRADE_EX_TW_SEMI_EQUIP": "台湾向けの半導体製造装置。TSMCなどの設備投資の動きを映し、東京エレクトロンなど装置株に関係する。",
    "TOTAL":      "日銀の総資産。縮小は量的引き締め（QT）の進み具合を示し、長期金利の上昇圧力・円の下支え要因とされる。",
    "JGB":        "日銀の国債保有残高。減少は買入れ減額と償還による QT。国債の需給が緩み長期金利の上昇要因になりうる。",
    "ETF":        "日銀のETF保有（簿価）。処分が進むと株式需給の重しになりうるが、処分は極めて緩やかな計画。",
    "CURRENT_DEP": "日銀当座預金。市場に供給された資金量の目安。減少は資金供給の縮小で、短期金利の上振れ要因になりうる。",
    "LOANS":      "日銀の貸付金（共通担保オペ・貸出支援基金など）。増加は資金供給の拡大。",
    "MASDM4":     "資金過不足は財政・銀行券要因による市場資金の過不足。大きな不足は短期金利の上振れ要因になりうる。",
}
DISCLAIMER = "※資産クラスとの関係は過去に一般的に観察されてきた傾向の整理で、将来の値動きや個別銘柄の売買を示すものではありません。"


def load(path):
    out = []
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                out.append((row["date"], float(row["value"])))
            except ValueError:
                pass
    return out


def sma(xs, n, end):
    if end + 1 < n:
        return None
    return sum(xs[end + 1 - n:end + 1]) / n


def changes(dates, xs, kind):
    """前回比の変化系列。金利系・比率系は差分、水準系は対数変化率(%)。"""
    ch = []
    for i in range(1, len(xs)):
        a, b = xs[i - 1], xs[i]
        if kind in ("rate", "flow") or a <= 0 or b <= 0:
            ch.append(b - a)
        else:
            ch.append(math.log(b / a) * 100)
    return ch


def detect(s, lookback):
    path = os.path.join(DATA, f"{s['db']}_{s['code'].replace('@', '_at_')}.csv")
    if not os.path.exists(path):
        return None, []
    obs = load(path)
    if len(obs) < 3:
        return None, []
    p = PARAMS.get(s["freq"], PARAMS["D"])
    dates = [d for d, _ in obs]
    xs = [v for _, v in obs]
    ch = changes(dates, xs, s["kind"])
    signals = []
    first = max(1, len(xs) - lookback)
    for i in range(first, len(xs)):
        c = ch[i - 1]
        hist = ch[max(0, i - 1 - p["vol_win"]):i - 1]
        # 急変
        z = None
        if len(hist) >= 10:
            sd = statistics.pstdev(hist)
            if sd > 0:
                z = c / sd
        big_rate = s["kind"] == "rate" and s["freq"] == "D" and abs(c) >= RATE_STEP - 1e-9  # 0.05%pt ルールは日次の金利だけ
        if (z is not None and abs(z) >= Z_THRESHOLD) or big_rate:
            signals.append({"type": "急変", "date": dates[i], "dir": "上昇" if c > 0 else "低下",
                            "detail": fmt_change(s, c) + (f"（z={z:+.1f}）" if z is not None else "")})
        # トレンド転換
        s0, l0 = sma(xs, p["short"], i - 1), sma(xs, p["long"], i - 1)
        s1, l1 = sma(xs, p["short"], i), sma(xs, p["long"], i)
        if None not in (s0, l0, s1, l1):
            if s0 <= l0 and s1 > l1:
                signals.append({"type": "トレンド転換", "date": dates[i], "dir": "上昇",
                                "detail": f"{p['short']}期移動平均が{p['long']}期移動平均を上抜け"})
            elif s0 >= l0 and s1 < l1:
                signals.append({"type": "トレンド転換", "date": dates[i], "dir": "低下",
                                "detail": f"{p['short']}期移動平均が{p['long']}期移動平均を下抜け"})
        # 1年高値/安値
        window = xs[max(0, i - p["year"]):i]
        if len(window) >= min(p["year"], 10):
            if xs[i] > max(window):
                signals.append({"type": "1年高値更新", "date": dates[i], "dir": "上昇", "detail": f"{num(xs[i])}{s['unit']}"})
            elif xs[i] < min(window):
                signals.append({"type": "1年安値更新", "date": dates[i], "dir": "低下", "detail": f"{num(xs[i])}{s['unit']}"})
    latest = {"date": dates[-1], "value": xs[-1], "prev": xs[-2], "change": fmt_change(s, ch[-1]), "n": len(xs)}
    return latest, signals


def num(x):
    """大きい値は桁区切りの整数、小さい値はそのまま（指数表記を避ける）。"""
    return f"{x:,.0f}" if abs(x) >= 1000 else f"{x:g}"


def fmt_change(s, c):
    if s["kind"] == "rate":
        return f"{c:+.3f}%pt"
    if s["kind"] == "flow":
        return f"{c:+,.0f}{s['unit']}"
    return f"{c:+.2f}%"


def main():
    lookback = int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else 1
    with open(os.path.join(ROOT, "series.json"), encoding="utf-8") as f:
        series = json.load(f)["series"]
    today = dt.date.today().isoformat()
    os.makedirs(REPORTS, exist_ok=True)

    rows, alerts, missing = [], [], []
    for s in series:
        latest, sig = detect(s, lookback)
        if latest is None:
            missing.append(s)
            continue
        rows.append((s, latest))
        for g in sig:
            alerts.append({**g, "db": s["db"], "code": s["code"], "name": s["name"],
                           "implication": IMPLICATIONS.get(s["code"], "")})

    md = [f"# 日銀統計 変化検知レポート {today}", ""]
    md.append(f"## 検知された変化（{len(alerts)}件）" if alerts else "## 検知された変化: なし")
    md.append("")
    by_series = {}
    for a in alerts:
        by_series.setdefault(a["code"], []).append(a)
    for group in by_series.values():
        md.append(f"- **{group[0]['name']}**")
        for a in group:
            md.append(f"  - {a['date']} {a['type']}・{a['dir']}: {a['detail']}")
        if group[0]["implication"]:
            down = group[-1]["dir"] == "低下"
            md.append(f"  - 一般的な関係: {group[0]['implication']}" + ("（上記は上昇時の説明。今回は低下なので逆方向）" if down else ""))
    if alerts:
        md += ["", DISCLAIMER]
    md += ["", "## 最新値", "", "| 系列 | 日付 | 値 | 前回比 | 蓄積数 |", "|---|---|---|---|---|"]
    for s, l in rows:
        md.append(f"| {s['name']} | {l['date']} | {num(l['value'])} {s['unit']} | {l['change']} | {l['n']} |")
    if missing:
        md += ["", "## データ未取得の系列", ""] + [f"- {s['name']}（{s['db']}/{s['code']}）" for s in missing]

    with open(os.path.join(REPORTS, f"{today}.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    with open(os.path.join(REPORTS, "latest.json"), "w", encoding="utf-8") as f:
        json.dump({"date": today, "alerts": alerts,
                   "latest": {s["code"]: l for s, l in rows},
                   "missing": [s["code"] for s in missing]}, f, ensure_ascii=False, indent=2)
    # 変化の履歴を追記（後でシグナルの当たり外れを検証できるように）
    log = os.path.join(REPORTS, "signals_log.csv")
    new = not os.path.exists(log)
    seen = set()
    if not new:
        with open(log, encoding="utf-8") as f:
            seen = {(r["obs_date"], r["db"], r["code"], r["type"]) for r in csv.DictReader(f)}
    fresh = [a for a in alerts if (a["date"], a["db"], a["code"], a["type"]) not in seen]
    # 新しく追加した系列（build_site.py の公表の記録にまだ無い系列）の初回の検知は、過去の公表分なので
    # 検知日を空にして記録し、新着には出さない（同じ検知は以後も記録済みとして扱われる）
    rel = os.path.join(REPORTS, "releases_log.csv")
    recorded = None
    if os.path.exists(rel):
        with open(rel, encoding="utf-8") as f:
            recorded = {(r["db"], r["code"]) for r in csv.DictReader(f)}
    with open(log, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["detected_on", "obs_date", "db", "code", "name", "type", "dir", "detail"])
        for a in fresh:  # 同じ観測日・系列・種類の検知は一度だけ記録する
            day = today if recorded is None or (a["db"], a["code"]) in recorded else ""
            w.writerow([day, a["date"], a["db"], a["code"], a["name"], a["type"], a["dir"], a["detail"]])
    print(f"新規の検知: {len(fresh)}件")
    print("\n".join(md))


if __name__ == "__main__":
    main()
