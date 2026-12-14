"""企業分析レポートを作り、../data/reports/<コード>.json と ../data/index.json に書く。

使い方:
    python company-report/scripts/make_report.py 5949 3315 5304
    python company-report/scripts/make_report.py --no-llm 5949   # 数字だけ集めて試す(Claude を呼ばない)

GitHub Actions(.github/workflows/update-company-report.yml)から、ページの「作成指示」ボタン
(request-company-report.yml、Issue 経由)で起動される。

もとにしているのは投資本 PART5「企業分析レポートの書き方」の8項目
(1 会社名 / 2 沿革と事業内容 / 3 業績推移 / 4 財務諸表の要約 / 5 財務指標 / 6 企業価値 / 7 投資判断 / 8 総括)。
数字の表とグラフはこのスクリプトが集めたデータをそのまま使い(作り話の数字が入らないように)、
文章・評価・沿革の調べものは Claude(Anthropic API、Web 検索つき)が書く。
最後にシクリカルバリュー株投資(PART4)のチェックリストでも確かめ、3銘柄の選抜(select_picks.py)に使う。

材料:
- 株価・時価総額・信用残: sbi-screener/data/latest.json
- 10期の EPS・配当・BPS・自己資本比率・キャッシュフロー: float-screen/data/screen.json(有価証券報告書)
- 業種: cyclical-value/data/sectors.json
- 4期分の損益計算書・貸借対照表・キャッシュフロー計算書: yfinance(取れなければ省略)
- シクリカルバリューのふるいの結果: cyclical-value/data/latest.json

環境変数: ANTHROPIC_API_KEY(必須。--no-llm のときは不要)、REPORT_MODEL(省略時 claude-opus-5-5)
"""

import argparse
import importlib.util
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "company-report"
DATA = APP / "data"
REPORTS = DATA / "reports"
SBI = ROOT / "sbi-screener" / "data" / "latest.json"
SCREEN = ROOT / "float-screen" / "data" / "screen.json"
SECTORS = ROOT / "cyclical-value" / "data" / "sectors.json"
CYC = ROOT / "cyclical-value" / "data" / "latest.json"
JST = timezone(timedelta(hours=9))
NOW = datetime.now(JST)
MODEL = os.environ.get("REPORT_MODEL", "claude-opus-5-5")

# シクリカルバリュー株選出のふるい・チャートの作り方をそのまま使う
_spec = importlib.util.spec_from_file_location("select_cyclical", ROOT / "cyclical-value" / "scripts" / "select_cyclical.py")
cyc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cyc)


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def r2(v, n=2):
    return None if v is None else round(float(v), n)


# ---------------------------------------------------------------- 数字を集める

YF_ROWS = {
    "pl": {
        "sales": ["Total Revenue", "Operating Revenue"],
        "gross": ["Gross Profit"],
        "op": ["Operating Income", "Total Operating Income As Reported"],
        "pretax": ["Pretax Income"],
        "net": ["Net Income Common Stockholders", "Net Income"],
    },
    "bs": {
        "assets": ["Total Assets"],
        "equity": ["Stockholders Equity", "Common Stock Equity"],
        "cur_assets": ["Current Assets"],
        "cur_liab": ["Current Liabilities"],
        "cash": ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"],
        "debt": ["Total Debt"],
        "inventory": ["Inventory"],
        "receivables": ["Accounts Receivable", "Receivables"],
    },
    "cf": {
        "ocf": ["Operating Cash Flow"],
        "icf": ["Investing Cash Flow"],
        "fcf": ["Free Cash Flow"],
        "capex": ["Capital Expenditure"],
        "buyback": ["Repurchase Of Capital Stock"],
        "dividend": ["Cash Dividends Paid", "Common Stock Dividend Paid"],
    },
}


def fetch_statements(code):
    """yfinance から年次の損益計算書・貸借対照表・キャッシュフロー計算書(億円)。取れなければ空。"""
    if os.environ.get("SKIP_PRICES"):
        return {}
    try:
        import yfinance as yf

        t = yf.Ticker(f"{code}.T")
        frames = {"pl": t.income_stmt, "bs": t.balance_sheet, "cf": t.cashflow}
    except Exception as e:
        print(f"{code}: 財務諸表を取れませんでした ({e})", file=sys.stderr)
        return {}
    out = {}
    for key, df in frames.items():
        if df is None or df.empty:
            continue
        cols = sorted(df.columns)[-5:]
        rows = {}
        for name, cands in YF_ROWS[key].items():
            for cand in cands:
                if cand in df.index:
                    vals = [df.at[cand, c] for c in cols]
                    rows[name] = [None if v != v or v is None else round(float(v) / 1e8, 1) for v in vals]
                    break
        if rows:
            out[key] = {"years": [c.strftime("%Y-%m") for c in cols], "rows": rows}
    return out


def gather(code):
    """レポートの材料になる数字をまとめる。"""
    sbi_doc = load(SBI, {})
    sbi = cyc.sbi_rows(sbi_doc) if sbi_doc else {}
    scr = {r["c"]: r for r in (load(SCREEN, {}) or {}).get("rows", [])}
    sectors = (load(SECTORS, {}) or {}).get("map", {})
    b, r = sbi.get(code) or {}, scr.get(code) or {}
    if not b and not r:
        raise SystemExit(f"{code}: SBIスクリーナーにも有報データにも見つかりません")
    price = b.get("price")
    mc = round(b["mcap"] / 100, 1) if b.get("mcap") else (round(r["mc"] / 100, 1) if r.get("mc") else None)
    dt = r.get("dt") or {}
    ten = {
        "years": dt.get("y") or [],
        "eps": dt.get("e") or [],
        "dps": dt.get("d") or [],
        "bps": dt.get("b") or [],
        "payout": dt.get("p") or [],
    }
    # シクリカルバリューのふるい(ふるいに残らなくても A/B/C のチェックは計算する)
    cyc_doc = load(CYC, {}) or {}
    cyc_row = next((x for x in cyc_doc.get("rows", []) if x["c"] == code), None)
    e = ten["eps"]
    cyc_calc = None
    if e and all(v is not None for v in e) and price:
        mx = cyc.best_eps(e)
        tgt = mx * cyc.TARGET_PER if mx > 0 else None
        cyc_calc = {
            "sector_ok": sectors.get(code) in cyc.OLD_SECTORS,
            "loss": sum(v < 0 for v in e), "profit": sum(v > 0 for v in e),
            "eps_last": r2(e[-1], 1), "eps_max": r2(mx, 1),
            "trough": bool(mx > 0 and e[-1] <= mx * cyc.TROUGH),
            "target": round(tgt) if tgt else None, "up": r2(tgt / price) if tgt else None,
            "A": e[-1] < 0, "B": bool(tgt and tgt / price >= cyc.UPSIDE_OK),
            "C": r.get("er") is not None and r["er"] >= cyc.ER_OK,
        }
        cyc_calc["screen"] = bool(cyc_calc["sector_ok"] and cyc_calc["loss"] >= cyc.LOSS_MIN
                                  and cyc_calc["profit"] >= cyc.PROFIT_MIN and cyc_calc["trough"])
        cyc_calc["score"] = int(cyc_calc["A"]) + int(cyc_calc["B"]) + int(cyc_calc["C"])
    return {
        "c": code,
        "n": b.get("name") or r.get("n") or code,
        "market": b.get("market") or r.get("m") or "",
        "sector": sectors.get(code, ""),
        "price": price, "price_date": sbi_doc.get("as_of"), "mc": mc,
        "per": b.get("per") or r.get("pe"), "pbr": b.get("pbr") or r.get("pb"),
        "div_yield": b.get("div_yield"), "roe": r.get("roe"), "er": r.get("er"),
        "bps": r.get("bps"), "eps": r.get("eps"), "fy": r.get("fy"),
        "cash": r2(r["cash"] / 100, 1) if r.get("cash") is not None else None,  # 億円(有報、百万円→億円)
        "ocf": r2(r["oc"] / 100, 1) if r.get("oc") is not None else None,
        "icf": r2(r["ic"] / 100, 1) if r.get("ic") is not None else None,
        "fcf": r2(r["fc"] / 100, 1) if r.get("fc") is not None else None,
        "capex": r2(r["cx"] / 100, 1) if r.get("cx") is not None else None,
        "op_margin": r.get("om"), "sales_growth": r.get("sg"), "top_holder": r.get("top1"),
        "float_ratio": r.get("f"),
        "ten": ten,
        "statements": fetch_statements(code),
        "cyclical": {"calc": cyc_calc, "rank": cyc_row["rank"] if cyc_row else None, "n_pass": cyc_doc.get("n_pass")},
    }


# ---------------------------------------------------------------- Claude に書いてもらう

SYSTEM = """あなたは日本株の企業分析レポートを書くアナリストです。読み手は中学生でもわかるように、やさしい日本語で書きます。

レポートは投資本 PART5「企業分析レポートの書き方」の8項目の順に書きます。
1. 会社名: 正式名と証券コード
2. 沿革と事業内容: いつ・どんな考えで・何をしてきたか。「他人に説明できる」くらい具体的に。お金の入り口(セグメント)も
3. 業績推移: 5年分(できれば10年分)の売上高と利益の流れ。事業が複数あればセグメントごと
4. 財務諸表の要約: 貸借対照表・損益計算書・キャッシュフロー計算書で、急に大きく変わった年があればその理由
5. 財務指標: 健全性(自己資本比率40%以上で安心・20%以下は危険、流動比率100%以上)、収益性(営業利益率5%以上で健全・10%以上で高収益、ROE10%以上、ROA5%以上)、成長性(売上成長率10%以上で成長企業)
6. 企業価値: 会社の本当の価値(清算価値、または将来かせぐお金から見た価値)を、厳しめと強気の2つで出し、時価総額と比べる
7. 投資判断: 次の7項目を A〜E の5段階で評価(Aが最高)。収益力から見た割安性 / 資産から見た割安性 / 成長性 / 財務健全性 / 収益性 / 事業素質 / 株主重視姿勢
8. 総括: 90秒以内で説明できる短さで、中学生にもわかる言葉で

本が教える「危ない会社」のサインも必ず確かめます: 流動負債が流動資産よりずっと多い / 自己資本比率20%以下 / 債務超過 / 在庫や売掛金が増え続けている / 営業キャッシュフローがマイナス / よく増資をする。
同業のライバル(できれば数社)と比べ、仕入れ先・売り先が1社や1つの国に偏っていないかも見ます。「買う理由」だけでなく「買わない理由」も正直に書きます。

最後に、シクリカルバリュー株投資(PART4「赤字の会社こそ大儲けできる」)のチェックリストでも確かめます。
- 業界を選ぶ: 昔からある業界で業界ごと消えそうにないか / 値段と景気でもうけが決まる業界か / 「いま好調」と話題になっていないか
- 会社を確かめる: 10年で赤字と黒字をくり返しているか / 同業も同じ時期に赤字・黒字か / いま赤字か(理想は2年連続) / 元に戻ればいくら稼げるか
- 黒字に戻る根拠: 売れる数が増え始めているか / 値段が上がりそうか / 赤字の原因が消えそうか(工場整理・減損ずみなど) / 赤字中の設備投資や自社株買いなど底打ちのサイン / 理由を人に説明できるか
- 値段と出口: PSR(時価総額÷売上高)が安いか(目安0.5倍以下) / 目標株価(10年の最高EPS×PER8倍)と「こうなったら売る」を決めたか
シクリカル株にあたらない会社(景気で赤字と黒字をくり返していない会社)は verdict を「対象外」にします。

ルール:
- 渡された数字(DATA)は有価証券報告書・SBI証券・Yahoo Finance から機械で集めたものです。数字はこれを優先し、勝手に作らないこと。
- 足りないこと(沿革、セグメント、最新の決算短信・会社予想、ニュース、同業比較)は web_search で調べ、使った資料は sources に URL を残すこと。最新の決算資料を必ず1つは確かめること。
- わからないことは「わからない」と書くこと。
- 最後の返答は、説明なしで JSON だけを ```json ... ``` で1つ返すこと。"""

SCHEMA = """{
  "name": "正式な会社名",
  "catch": "どんな会社かを1文で",
  "history": [["年", "できごと"]],
  "business": "事業内容の説明(中学生向け、数段落可)",
  "segments": [["事業(セグメント)名", "売上の割合や規模", "中身"]],
  "performance": "業績推移の説明",
  "statements": "財務諸表の要約で気づいたこと(急に変わった年とその理由)",
  "indicators": {
    "health": [["指標名", "値", "ひとこと"]],
    "profit": [["指標名", "値", "ひとこと"]],
    "growth": [["指標名", "値", "ひとこと"]]
  },
  "valuation": {"low": 億円の数値, "high": 億円の数値, "method": "どう計算したか", "comment": "時価総額と比べてどうか"},
  "ratings": [["収益力から見た割安性", "A〜E", "ひとこと"], ["資産から見た割安性", "", ""], ["成長性", "", ""], ["財務健全性", "", ""], ["収益性", "", ""], ["事業素質", "", ""], ["株主重視姿勢", "", ""]],
  "strengths": ["強み"],
  "weaknesses": ["弱み・心配な点"],
  "danger": [["危ない会社のサイン", "○(当てはまらない)/△/×(当てはまる)", "メモ"]],
  "rivals": [["ライバル会社", "くらべたこと"]],
  "summary": "総括(90秒で話せる長さ)",
  "cyclical": {
    "verdict": "候補 / 見送り / 対象外",
    "why": "そう判断した理由を1〜2文",
    "checks": [["まとまり", "質問", "○/△/×", "メモ"]],
    "reasons": ["黒字に戻る根拠"],
    "risks": ["気をつけること"],
    "sell": ["売る条件"],
    "sales": 今期の会社予想の売上高(億円の数値、わからなければ null)
  },
  "sources": [["資料名", "URL"]]
}"""


def ask_claude(data):
    import anthropic

    client = anthropic.Anthropic()
    user = (f"次の会社の企業分析レポートを書いてください。今日は {NOW:%Y-%m-%d} です。\n\n"
            f"DATA(億円・円。ten は10期分の有報データ、statements は Yahoo Finance の年次財務諸表、"
            f"cyclical.calc はシクリカルバリューのふるいの計算結果):\n```json\n{json.dumps(data, ensure_ascii=False)}\n```\n\n"
            f"返す JSON の形:\n```json\n{SCHEMA}\n```")
    messages = [{"role": "user", "content": user}]
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 10, "user_location": {"type": "approximate", "country": "JP"}}]
    for _ in range(6):  # 検索が長いと pause_turn で止まるので、続きから再開する
        with client.beta.messages.stream(
            model=MODEL,
            max_tokens=64000,
            system=SYSTEM,
            thinking={"type": "adaptive"},
            output_config={"effort": "high"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            tools=tools,
            messages=messages,
        ) as stream:
            msg = stream.get_final_message()
        if msg.stop_reason == "pause_turn":
            done = messages[1]["content"] if len(messages) > 1 else []
            messages = [messages[0], {"role": "assistant", "content": list(done) + list(msg.content)}]
            continue
        if msg.stop_reason == "refusal":
            raise SystemExit("Claude がこの依頼を断りました")
        text = "".join(b.text for b in msg.content if b.type == "text")
        m = re.findall(r"```json\s*(\{.*?\})\s*```", text, re.S)
        raw = m[-1] if m else text[text.find("{"): text.rfind("}") + 1]
        print(f"トークン: 入力 {msg.usage.input_tokens} / 出力 {msg.usage.output_tokens}")
        return json.loads(raw)
    raise SystemExit("Claude の返事が終わりませんでした")


# ---------------------------------------------------------------- 書き出す

def update_index(rep):
    idx = load(DATA / "index.json", {"reports": []}) or {"reports": []}
    items = [x for x in idx.get("reports", []) if x["c"] != rep["c"]]
    w = rep.get("writeup") or {}
    items.append({
        "c": rep["c"], "n": rep["n"], "sector": rep["data"].get("sector", ""), "date": rep["date"],
        "catch": w.get("catch", ""),
        "ratings": [x[1] for x in w.get("ratings", [])],
        "verdict": (w.get("cyclical") or {}).get("verdict"),
    })
    items.sort(key=lambda x: x["date"], reverse=True)
    idx["reports"] = items
    idx["updated"] = NOW.strftime("%Y-%m-%d %H:%M")
    (DATA / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("codes", nargs="+")
    ap.add_argument("--no-llm", action="store_true", help="Claude を呼ばずに数字だけ集める(試すとき用)")
    a = ap.parse_args()
    REPORTS.mkdir(parents=True, exist_ok=True)
    done = []
    for code in a.codes:
        code = code.strip().upper().removesuffix(".T")
        if not re.fullmatch(r"[0-9][0-9A-Z]{3}", code):
            print(f"{code}: 4けたの証券コードではないのでとばします", file=sys.stderr)
            continue
        data = gather(code)
        print(f"{code} {data['n']}: 数字を集めました(財務諸表 {', '.join(data['statements']) or 'なし'})")
        writeup = None if a.no_llm else ask_claude(data)
        rep = {
            "c": code, "n": (writeup or {}).get("name") or data["n"], "date": NOW.strftime("%Y-%m-%d"),
            "made": NOW.strftime("%Y-%m-%d %H:%M"), "model": None if a.no_llm else MODEL,
            "data": data, "writeup": writeup,
        }
        (REPORTS / f"{code}.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        update_index(rep)
        done.append(f"{code} {rep['n']}")
    Path("summary.txt").write_text("・".join(done), encoding="utf-8")
    if not done:
        raise SystemExit("レポートを1つも作れませんでした")


if __name__ == "__main__":
    main()
