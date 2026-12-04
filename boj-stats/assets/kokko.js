// 国庫の状況(kokko.html)。pipeline/data/kokko.json(pipeline/fetch_kokko.py が作る)を読む
(() => {
  const $ = (x) => document.getElementById(x);
  const { el } = MultiLine;
  const C = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)"];
  const fmtMonth = (d) => `${d.slice(0, 4)}年${+d.slice(5)}月`;
  const fmtDay = (d) => d.split("-").map(Number).join("/");
  const cho = (v) => v / 10000; // 億円 → 兆円
  const fmtCho = (v, sign) =>
    v == null || !isFinite(v) ? "-" : `${sign && v > 0 ? "+" : ""}${v.toLocaleString("ja-JP", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}兆円`;
  const tickCho = (v, dg) => v.toLocaleString("ja-JP", { maximumFractionDigits: dg || 0 });
  const RANGES = { 5: "直近5年", 10: "直近10年", all: "全期間" };
  const params = new URLSearchParams(location.search);
  const state = {
    flow: params.get("f") === "fy" ? "fy" : "m",
    range: RANGES[params.get("r")] ? params.get("r") : "10",
  };
  let K, B, months, latest;

  function saveUrl() {
    const p = new URLSearchParams();
    if (state.flow !== "m") p.set("f", state.flow);
    if (state.range !== "10") p.set("r", state.range);
    const q = p.toString();
    history.replaceState(null, "", q ? `?${q}` : location.pathname);
  }

  function buttons(box, entries, current, onPick) {
    box.replaceChildren(
      ...entries.map(([k, text]) => {
        const b = el("button", null, text);
        b.type = "button";
        b.setAttribute("aria-pressed", k === current);
        b.onclick = () => onPick(k);
        return b;
      })
    );
  }

  const v = (key, d) => {
    const x = (B[key] || {})[d];
    return x == null ? NaN : x;
  };
  const z = (key, d) => (B[key] || {})[d] || 0;
  // 民間との収支の内訳(億円): 一般財政・外国為替資金・国債と短期証券(=全体−一般財政−外為)
  const PARTS = [
    { name: "一般財政(税金・社会保障・交付金・年金など)", short: "一般財政", color: C[0], val: (d) => z("net_general", d) },
    { name: "外国為替資金(為替介入など)", short: "外国為替資金", color: C[3], val: (d) => z("net_fx", d) },
    { name: "国債・短期証券の発行と償還", short: "国債・短期証券", color: C[2], val: (d) => z("net", d) - z("net_general", d) - z("net_fx", d) },
  ];
  const fyOf = (d) => (+d.slice(5) >= 4 ? +d.slice(0, 4) : +d.slice(0, 4) - 1);

  // 12か月合計(億円)。12か月そろわなければ NaN
  function sum12(key, d, sign = 1) {
    const i = months.indexOf(d);
    if (i < 11) return NaN;
    let t = 0;
    for (let k = i - 11; k <= i; k++) {
      const x = (B[key] || {})[months[k]];
      if (x == null) return NaN;
      t += x;
    }
    return t * sign;
  }

  function inRange(xs, range) {
    if (range === "all") return xs;
    const from = `${+latest.slice(0, 4) - +range}${latest.slice(4)}`;
    return xs.filter((d) => d > from);
  }

  function yearTicks(xs) {
    const span = +xs[xs.length - 1].slice(0, 4) - +xs[0].slice(0, 4);
    const step = span > 25 ? 10 : span > 12 ? 5 : span > 6 ? 2 : 1;
    return xs.filter((d) => d.endsWith("-01") && +d.slice(0, 4) % step === 0).map((d) => ({ at: d, text: d.slice(0, 4) }));
  }

  // ---- 最新月のようす ----
  function renderSummary() {
    const d = latest;
    const prev = months[months.indexOf(d) - 1];
    const net = v("net", d);
    const items = [];
    const dir = (x) => (x >= 0 ? "受取超過" : "支払超過");
    const abs = (x) => fmtCho(Math.abs(cho(x)));
    items.push(
      `民間とのやりとりは <b>${abs(net)}の${dir(net)}</b>。${net >= 0 ? "民間から国へお金が移りました" : "国から民間へお金が出ました"}(受け取り ${fmtCho(cho(v("in", d)))}、支払い ${fmtCho(cho(v("out", d)))})。`
    );
    const parts = PARTS.map((p) => [p, p.val(d)]).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
    items.push(`内訳: ${parts.map(([p, x]) => `${p.short} ${fmtCho(cho(x), true)}`).join("、")}。`);
    const fx = z("net_fx", d);
    if (fx > 10000) items.push(`外国為替資金が ${fmtCho(cho(fx))}の受取超過です。円買い・ドル売りの為替介入で、民間から円を受け取ったとみられます。`);
    if (fx < -10000) items.push(`外国為替資金が ${fmtCho(cho(-fx))}の支払超過です。円売り・ドル買いの為替介入で、民間へ円を支払ったとみられます。`);
    const dep = v("deposit", d), dp = v("deposit", prev);
    items.push(`政府預金の月末残高は <b>${fmtCho(cho(dep))}</b>(前月末から ${fmtCho(cho(dep - dp), true)})。`);
    // 年度の累計と前年同期
    const fy = fyOf(d);
    const fyMonths = (y) => {
      const out = [];
      for (const m of months) {
        if (fyOf(m) !== y) continue;
        out.push(m);
        if (m.slice(5) === d.slice(5)) break;
      }
      return out;
    };
    const cur = fyMonths(fy), last = fyMonths(fy - 1);
    const s = (ms) => ms.reduce((t, m) => t + z("net", m), 0);
    const taxS = (ms) => ms.reduce((t, m) => t + z("tax", m), 0);
    const span = `${fy}年度(${+cur[0].slice(5)}〜${+d.slice(5)}月)`;
    items.push(
      `${span}の累計は ${abs(s(cur))}の${dir(s(cur))}(前年度の同じ時期は ${abs(s(last))}の${dir(s(last))})。うち税金の受け取りは ${fmtCho(cho(taxS(cur)))}で、前年度同期比 ${(((taxS(cur) / taxS(last)) - 1) * 100).toFixed(1)}%。`
    );
    $("sum-month").textContent = fmtMonth(d);
    $("summary").replaceChildren(
      ...items.map((h) => {
        const li = el("li");
        li.innerHTML = h;
        return li;
      })
    );
  }

  // ---- 積み上げ棒(プラス・マイナス)と差引きの点 ----
  function stackBars(box, legend, xs, parts, opts) {
    legend.replaceChildren(
      ...parts.map((p) => {
        const sp = el("span");
        const i = el("i");
        i.style.background = p.color;
        i.style.height = "0.6rem";
        sp.append(i, p.name);
        return sp;
      }),
      (() => {
        const sp = el("span");
        const i = el("i", "kk-dot");
        sp.append(i, "差引き(合計)");
        return sp;
      })()
    );
    const W = 440, H = 260, L = 46, R = 10, T = 10, B = 26;
    const rows = xs.map((d) => {
      const vals = parts.map((p) => p.val(d));
      return { d, vals, net: vals.reduce((a, b) => a + b, 0) };
    });
    let lo = 0, hi = 0;
    for (const r of rows) {
      lo = Math.min(lo, r.vals.filter((x) => x < 0).reduce((a, b) => a + b, 0), r.net);
      hi = Math.max(hi, r.vals.filter((x) => x > 0).reduce((a, b) => a + b, 0), r.net);
    }
    const raw = (hi - lo) / 5 || 1;
    const mag = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 2.5, 5, 10].find((k) => k * mag >= raw) * mag;
    lo = Math.floor(lo / step) * step;
    hi = Math.ceil(hi / step) * step;
    const sy = (x) => T + ((hi - x) / (hi - lo)) * (H - T - B);
    const n = rows.length;
    const bw = (W - L - R) / n;
    const sx = (i) => L + i * bw;
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", opts.label);
    const add = (tag, attrs, text) => {
      const e = document.createElementNS(ns, tag);
      for (const k in attrs) e.setAttribute(k, attrs[k]);
      if (text != null) e.textContent = text;
      svg.append(e);
      return e;
    };
    for (let t = lo; t <= hi + step / 2; t += step) {
      add("line", { class: "grid", x1: L, x2: W - R, y1: sy(t), y2: sy(t) });
      add("text", { x: L - 6, y: sy(t) + 4, "text-anchor": "end" }, tickCho(cho(t), step < 10000 ? 1 : 0));
    }
    add("line", { class: "kk-zero", x1: L, x2: W - R, y1: sy(0), y2: sy(0) });
    const gap = n > 60 ? 0.15 : 0.22;
    rows.forEach((r, i) => {
      let up = 0, dn = 0;
      r.vals.forEach((x, k) => {
        if (!x) return;
        const a = x > 0 ? up : dn, b = a + x;
        if (x > 0) up = b; else dn = b;
        const y1 = sy(Math.max(a, b)), y2 = sy(Math.min(a, b));
        const rect = add("rect", {
          x: sx(i) + bw * gap / 2, y: y1, width: Math.max(0.8, bw * (1 - gap)), height: Math.max(0, y2 - y1 - (y2 - y1 > 3 ? 1 : 0)),
          rx: bw > 6 ? 1.5 : 0,
        });
        rect.style.fill = parts[k].color;
      });
      if (n <= 80) add("circle", { class: "kk-net", cx: sx(i) + bw / 2, cy: sy(r.net), r: Math.min(3.2, Math.max(1.8, bw * 0.28)) });
    });
    for (const t of opts.xTicks) {
      const i = xs.indexOf(t.at);
      if (i < 0) continue;
      add("text", { x: sx(i) + bw / 2, y: H - 6, "text-anchor": i < 2 ? "start" : i > n - 3 ? "end" : "middle" }, t.text);
    }
    const cross = add("rect", { class: "kk-hover", x: 0, y: T, width: bw, height: H - T - B, visibility: "hidden" });
    svg.insertBefore(cross, svg.firstChild);
    const hit = add("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "transparent" });
    const tip = el("div", "tip");
    tip.hidden = true;
    const move = (ev) => {
      const rc = svg.getBoundingClientRect();
      const px = ((ev.clientX - rc.left) / rc.width) * W;
      const i = Math.max(0, Math.min(n - 1, Math.floor((px - L) / bw)));
      const r = rows[i];
      cross.setAttribute("x", sx(i));
      cross.setAttribute("visibility", "visible");
      tip.replaceChildren(el("b", null, opts.fmtX(r.d)));
      const head = el("div", null, `差引き ${fmtCho(cho(r.net), true)}(${r.net >= 0 ? "受取超過" : "支払超過"})`);
      tip.append(head);
      parts.forEach((p, k) => {
        const row = el("div");
        const sw = el("i");
        sw.style.background = p.color;
        row.append(sw, `${p.short} ${fmtCho(cho(r.vals[k]), true)}`);
        tip.append(row);
      });
      tip.hidden = false;
      const x = ((sx(i) + bw / 2) / W) * rc.width;
      tip.style.left = `${x > rc.width / 2 ? x - tip.offsetWidth - 10 : x + 10}px`;
      tip.style.top = "8px";
    };
    hit.addEventListener("pointermove", move);
    hit.addEventListener("pointerdown", move);
    hit.addEventListener("pointerleave", () => {
      tip.hidden = true;
      cross.setAttribute("visibility", "hidden");
    });
    box.replaceChildren(svg, tip);
  }

  function renderFlow() {
    buttons($("flow-views"), [["m", "月ごと(直近3年)"], ["fy", "年度ごと(1983年度〜)"]], state.flow, (k) => {
      state.flow = k;
      saveUrl();
      renderFlow();
    });
    if (state.flow === "m") {
      const xs = months.slice(-36);
      stackBars($("flow-chart"), $("flow-legend"), xs, PARTS, {
        label: "財政資金対民間収支の月ごとの内訳",
        fmtX: fmtMonth,
        xTicks: xs.filter((d) => d.endsWith("-01") || d === xs[0]).map((d) => ({ at: d, text: d === xs[0] && !d.endsWith("-01") ? `${+d.slice(5)}月` : d.slice(0, 4) })).filter((t, i, a) => !(i === 0 && a[1] && xs.indexOf(a[1].at) < 3)),
      });
      $("flow-note").textContent = "毎年、3月・6月・12月などは交付金や年金の支払い、国債の償還で支払超過になりやすく、税金の納期(5月・7月・8月・11月など)は受取超過になりやすい、という季節の波があります。";
    } else {
      const fys = [...new Set(months.map(fyOf))];
      const last = months[months.length - 1];
      const partial = +last.slice(5) !== 3;
      const sumFy = (f, fn) => months.filter((m) => fyOf(m) === f).reduce((t, m) => t + fn(m), 0);
      const xs = fys.map(String);
      const parts = PARTS.map((p) => ({ ...p, val: (y) => sumFy(+y, p.val) }));
      stackBars($("flow-chart"), $("flow-legend"), xs, parts, {
        label: "財政資金対民間収支の年度ごとの内訳",
        fmtX: (y) => `${y}年度${partial && +y === fyOf(last) ? `(4〜${+last.slice(5)}月)` : ""}`,
        xTicks: xs.filter((y) => +y % 10 === 0 || y === xs[0]).map((y) => ({ at: y, text: `${y}` })),
      });
      $("flow-note").textContent = `年度(4月〜翌年3月)ごとの合計。${partial ? `いちばん右の${fyOf(last)}年度は${+last.slice(5)}月までの途中の値です。` : ""}国債を多く発行した年度は「国債・短期証券」が大きなプラス(民間からの借り入れ)、一般財政のマイナスはその分を年金・社会保障などで民間に払ったことを示します。`;
    }
  }

  function rangeButtons(box) {
    buttons(box, Object.entries(RANGES), state.range, (k) => {
      state.range = k;
      saveUrl();
      renderAllRanged();
    });
  }

  function renderDeposit() {
    rangeButtons($("dep-range"));
    const xs = inRange(months, state.range).filter((d) => isFinite(v("deposit", d)));
    MultiLine.draw($("dep-chart"), null, {
      months: xs,
      lines: [{ name: "政府預金", color: C[0], val: (d) => cho(v("deposit", d)) }],
      fmt: (x) => fmtCho(x), tick: tickCho, nice: true, xTicks: yearTicks(xs), label: "政府預金の月末残高",
    });
  }

  function renderGeneral() {
    rangeButtons($("gen-range"));
    const xs = inRange(months, state.range).filter((d) => isFinite(sum12("tax", d)));
    const L = [
      ["税金(租税)", "tax", C[0]],
      ["社会保障", "social", C[1]],
      ["地方への交付金", "grants", C[2]],
      ["公共事業", "public_works", C[3]],
      ["防衛", "defense", C[4]],
    ];
    MultiLine.draw($("gen-chart"), $("gen-legend"), {
      months: xs,
      lines: L.map(([name, key, color]) => ({ name, color, val: (d) => cho(sum12(key, d)) })),
      fmt: (x) => fmtCho(x), tick: tickCho, nice: true, xTicks: yearTicks(xs), label: "税収と主な支出の12か月合計",
    });
  }

  function renderJgb() {
    rangeButtons($("jgb-range"));
    const xs = inRange(months, state.range).filter((d) => isFinite(sum12("jgb_in", d)));
    MultiLine.draw($("jgb-chart"), $("jgb-legend"), {
      months: xs,
      lines: [
        { name: "国債の発行(受け取り)", color: C[0], val: (d) => cho(sum12("jgb_in", d)) },
        { name: "国債の償還(支払い)", color: C[1], val: (d) => cho(sum12("jgb_out", d)) },
        { name: "国債の純増(発行−償還)", color: C[2], val: (d) => cho(sum12("jgb_in", d) - sum12("jgb_out", d)) },
        { name: "国庫短期証券の純増減", color: C[5], dash: true, val: (d) => cho(sum12("tb_in", d) - sum12("tb_out", d)) },
      ],
      signed: true, trim: false,
      fmt: (x) => fmtCho(x, true), tick: tickCho, nice: true, xTicks: yearTicks(xs), label: "国債の発行と償還の12か月合計",
    });
  }

  function renderAllRanged() {
    renderDeposit();
    renderGeneral();
    renderJgb();
  }

  // ---- 国庫の状況報告書 ----
  function renderReport() {
    const R = K.report;
    if (!R) return;
    const qs = Object.keys(R.quarters).sort();
    const rms = qs.flatMap((q) => R.quarters[q].months);
    const qLabel = (q) => {
      const fy = +q.slice(0, 4);
      return `令和${fy - 2018}年度第${q.slice(5)}・四半期`;
    };
    $("rep-span").textContent = `${qLabel(qs[0])}〜${qLabel(qs[qs.length - 1])}`;
    const lineSet = (obj, names, box, legend, label) => {
      const keys = names.filter((n) => obj[n] && Object.values(obj[n]).some((x) => x));
      const xs = [...new Set([...rms, ...Object.keys(obj["合計"] || {})])].sort().filter((d) => (obj["合計"] || {})[d] != null);
      MultiLine.draw(box, legend, {
        months: xs,
        lines: keys.map((n, i) => ({ name: n, color: C[i % C.length], dash: n === "合計", val: (d) => ((obj[n] || {})[d] == null ? NaN : cho(obj[n][d])) })),
        fmt: (x) => fmtCho(x), tick: tickCho, nice: true, dots: true,
        xTicks: xs.filter((d) => d.endsWith("-04")).map((d) => ({ at: d, text: `${d.slice(0, 4)}年度` })),
        label,
      });
    };
    lineSet(R.fb, ["合計", "外国為替資金証券", "財務省証券", "石油証券", "原子力損害賠償支援証券"], $("fb-chart"), $("fb-legend"), "政府短期証券の月末残高");
    lineSet(R.deposit, ["合計", "指定預金", "別口預金", "当座預金"], $("dep2-chart"), $("dep2-legend"), "政府預金の内訳");

    // 別表1 の最新四半期
    const q = qs[qs.length - 1];
    const ms = R.quarters[q].months;
    const tb = $("t1-table");
    const head = el("tr");
    head.append(el("th", null, "区分(差引き、億円)"), ...ms.map((m) => el("th", "num", `${+m.slice(5)}月`)));
    const rows = [head];
    for (const k of R.t1_order) {
      const e = R.t1[k];
      if (!ms.some((m) => e.v[m])) continue;
      const tr = el("tr", e.top ? "kk-top" : null);
      tr.append(el("td", "cname", e.top ? e.label : `　${e.label}`));
      for (const m of ms) {
        const x = e.v[m] ? e.v[m][2] : null;
        tr.append(el("td", `num ${x > 0 ? "" : x < 0 ? "kk-neg" : ""}`, x == null ? "-" : `${x > 0 ? "+" : ""}${Math.round(x).toLocaleString("ja-JP")}`));
      }
      rows.push(tr);
    }
    const cap = el("caption", "note", `${qLabel(q)}(${fmtMonth(ms[0])}〜${+ms[2].slice(5)}月)。+は受取超過、−は支払超過。`);
    tb.replaceChildren(cap, ...rows);
  }

  fetch(`pipeline/data/kokko.json?t=${Date.now()}`)
    .then((r) => {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    })
    .then((d) => {
      K = d;
      B = d.boj;
      months = Object.keys(B.deposit).sort();
      latest = months[months.length - 1];
      $("title-date").textContent = `(${fmtMonth(latest)}分まで${d.updated ? `・${fmtDay(d.updated)} 更新` : ""})`;
      const rq = d.report_latest;
      $("status").textContent = `月次は${fmtMonth(latest)}分まで(日本銀行)、国庫の状況報告書は${rq ? `令和${+rq.slice(0, 4) - 2018}年度第${rq.slice(5)}・四半期` : "-"}まで(財務省)`;
      renderSummary();
      renderFlow();
      renderAllRanged();
      renderReport();
    })
    .catch((e) => {
      console.error(e);
      $("status").textContent = "まだデータがありません。最初の更新をお待ちください。";
    });
})();
