// 企業物価指数の内訳(cgpi.html)。pipeline/data/cgpi.json(pipeline/fetch_cgpi.py が作る)を読む
(() => {
  const $ = (x) => document.getElementById(x);
  const { el } = MultiLine;
  const fmtMonth = (d) => `${d.slice(0, 4)}年${+d.slice(5)}月`;
  const fmtDay = (d) => d.split("-").map(Number).join("/");
  const sgn = (x, dg = 1) => {
    if (x == null || !isFinite(x)) return "-";
    const r = +x.toFixed(dg);
    return `${r > 0 ? "+" : r < 0 ? "−" : "±"}${Math.abs(r).toFixed(dg)}`;
  };
  const pct = (x) => `${sgn(x)}%`;
  const pt = (x) => `${sgn(x, 2)}%pt`;
  const cls = (x, dg = 1) => (!isFinite(x) || +x.toFixed(dg) === 0 ? "" : x > 0 ? "up" : "down");

  // 寄与度のグラフで使う7つのまとまり(色は分類の固定順。並びは積み上げの順)
  const BUNDLES = [
    { name: "食料品・農林水産物", color: "var(--s4)", members: ["飲食料品", "農林水産物"] },
    { name: "電力・都市ガス・水道", color: "var(--s5)", members: ["電力・都市ガス・水道"] },
    { name: "石油・石炭製品", color: "var(--s2)", members: ["石油・石炭製品"] },
    { name: "化学・プラスチック", color: "var(--s6)", members: ["化学製品", "プラスチック製品"] },
    { name: "鉄鋼・非鉄・金属製品", color: "var(--s3)", members: ["鉄鋼", "非鉄金属", "金属製品"] },
    { name: "機械類", color: "var(--s1)", members: ["はん用機器", "生産用機器", "業務用機器", "電子部品・デバイス", "電気機器", "情報通信機器", "輸送用機器"] },
    { name: "その他", color: "var(--s-other)", members: null },
  ];
  const RANGES = { 3: "直近3年", 10: "直近10年", 20: "直近20年", all: "全期間" };
  const CON_RANGES = { 2: "直近2年", all: "2021年〜" };
  const params = new URLSearchParams(location.search);
  const state = {
    kind: params.get("k") === "yoy" ? "yoy" : "idx",
    range: RANGES[params.get("r")] ? params.get("r") : "10",
    con: params.get("cr") === "all" ? "all" : "2",
    pick: params.get("c") || null,
  };
  let D, I, T, months, latest, groups, sumW;

  function saveUrl() {
    const p = new URLSearchParams();
    if (state.kind !== "idx") p.set("k", state.kind);
    if (state.range !== "10") p.set("r", state.range);
    if (state.con !== "2") p.set("cr", state.con);
    if (state.pick && state.pick !== D.total) p.set("c", state.pick);
    const q = p.toString();
    history.replaceState(null, "", (q ? `?${q}` : location.pathname) + location.hash);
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

  const prevYear = (d) => `${+d.slice(0, 4) - 1}${d.slice(4)}`;
  const val = (code, d) => {
    const x = (I[code] || {})[d];
    return x == null ? NaN : x;
  };
  const yoy = (code, d) => (val(code, d) / val(code, prevYear(d)) - 1) * 100;
  const mom = (code, d) => {
    const i = months.indexOf(d);
    return i > 0 ? (val(code, d) / val(code, months[i - 1]) - 1) * 100 : NaN;
  };
  // 総平均の前年比への寄与度(%pt)。前年同月が2020年1月より前なら出さない
  const contrib = (g, d) =>
    prevYear(d) < "2020-01" ? NaN : (g.weight * (val(g.code, d) - val(g.code, prevYear(d)))) / (sumW * val(T, prevYear(d))) * 100;
  const nameOf = (code) => (code === T ? "総平均" : (groups.find((g) => g.code === code) || {}).name || code);

  function inRange(xs, range) {
    if (range === "all") return xs;
    const from = `${+latest.slice(0, 4) - +range}${latest.slice(4)}`;
    return xs.filter((d) => d > from);
  }

  function yearTicks(xs) {
    const span = +xs[xs.length - 1].slice(0, 4) - +xs[0].slice(0, 4);
    const step = span > 40 ? 10 : span > 20 ? 5 : span > 8 ? 2 : 1;
    return xs.filter((d) => d.endsWith("-01") && +d.slice(0, 4) % step === 0).map((d) => ({ at: d, text: d.slice(0, 4) }));
  }

  // ---- 最新月のようす ----
  function renderSummary() {
    const d = latest;
    const items = [];
    items.push(
      `総平均は <b>${val(T, d).toFixed(1)}</b>(2020年=100)。前年同月比 <b>${pct(yoy(T, d))}</b>、前月比 ${pct(mom(T, d))}。`
    );
    const cs = groups.map((g) => [g, contrib(g, d)]).filter(([, c]) => isFinite(c));
    const ups = cs.filter(([, c]) => c > 0.005).sort((a, b) => b[1] - a[1]).slice(0, 3);
    const dns = cs.filter(([, c]) => c < -0.005).sort((a, b) => a[1] - b[1]).slice(0, 3);
    const lst = (xs) => xs.map(([g, c]) => `${g.name}(前年比 ${pct(yoy(g.code, d))}、寄与 ${pt(c)})`).join("、");
    if (ups.length) items.push(`押し上げたのは ${lst(ups)}。`);
    if (dns.length) items.push(`押し下げたのは ${lst(dns)}。`);
    const ms = groups.map((g) => [g, mom(g.code, d)]).filter(([, x]) => isFinite(x)).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 3);
    items.push(`前月から大きく動いたのは ${ms.map(([g, x]) => `${g.name} ${pct(x)}`).join("、")}。`);
    const n = cs.filter(([g]) => yoy(g.code, d) > 0).length;
    items.push(`23類別のうち、前年より値上がりは ${n}、値下がり・横ばいは ${groups.length - n}。`);
    $("sum-month").textContent = fmtMonth(d);
    $("summary").replaceChildren(
      ...items.map((h) => {
        const li = el("li");
        li.innerHTML = h;
        return li;
      })
    );
  }

  // ---- 寄与度の積み上げ棒と総平均の前年比の点 ----
  function renderContrib() {
    buttons($("con-range"), Object.entries(CON_RANGES), state.con, (k) => {
      state.con = k;
      saveUrl();
      renderContrib();
    });
    const named = new Set(BUNDLES.flatMap((b) => b.members || []));
    const parts = BUNDLES.map((b) => {
      const gs = groups.filter((g) => (b.members ? b.members.includes(g.name) : !named.has(g.name)));
      return { ...b, gs, val: (d) => gs.reduce((t, g) => t + contrib(g, d), 0) };
    });
    let xs = months.filter((d) => d >= D.contrib_from);
    if (state.con !== "all") xs = xs.slice(-24);
    const legend = $("con-legend");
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
        sp.append(el("i", "kk-dot"), "総平均の前年比");
        return sp;
      })()
    );
    const W = 440, H = 280, L = 40, R = 10, T0 = 10, B = 26;
    const rows = xs.map((d) => ({ d, vals: parts.map((p) => p.val(d)), net: yoy(T, d) }));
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
    const sy = (x) => T0 + ((hi - x) / (hi - lo)) * (H - T0 - B);
    const n = rows.length;
    const bw = (W - L - R) / n;
    const sx = (i) => L + i * bw;
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "国内企業物価指数の前年比の類別寄与度");
    const add = (tag, attrs, text) => {
      const e = document.createElementNS(ns, tag);
      for (const k in attrs) e.setAttribute(k, attrs[k]);
      if (text != null) e.textContent = text;
      svg.append(e);
      return e;
    };
    const dg = step < 1 ? 1 : 0;
    for (let t = lo; t <= hi + step / 2; t += step) {
      add("line", { class: "grid", x1: L, x2: W - R, y1: sy(t), y2: sy(t) });
      add("text", { x: L - 6, y: sy(t) + 4, "text-anchor": "end" }, `${t.toFixed(dg)}`);
    }
    add("line", { class: "kk-zero", x1: L, x2: W - R, y1: sy(0), y2: sy(0) });
    const gap = n > 40 ? 0.15 : 0.22;
    rows.forEach((r, i) => {
      let up = 0, dn = 0;
      r.vals.forEach((x, k) => {
        if (!x || !isFinite(x)) return;
        const a = x > 0 ? up : dn, b = a + x;
        if (x > 0) up = b; else dn = b;
        const y1 = sy(Math.max(a, b)), y2 = sy(Math.min(a, b));
        const rect = add("rect", {
          x: sx(i) + (bw * gap) / 2, y: y1, width: Math.max(0.8, bw * (1 - gap)),
          height: Math.max(0, y2 - y1 - (y2 - y1 > 3 ? 1 : 0)), rx: bw > 6 ? 1.5 : 0,
        });
        rect.style.fill = parts[k].color;
      });
      add("circle", { class: "kk-net", cx: sx(i) + bw / 2, cy: sy(r.net), r: Math.min(3.4, Math.max(2, bw * 0.3)) });
    });
    const ticks = xs.filter((d, i) => d.endsWith("-01") || i === 0).map((d) => ({ at: d, text: d.endsWith("-01") ? d.slice(0, 4) : `${+d.slice(5)}月` }));
    ticks.forEach((t, k) => {
      const i = xs.indexOf(t.at);
      if (k === 0 && ticks[1] && xs.indexOf(ticks[1].at) < 4) return;
      add("text", { x: sx(i) + bw / 2, y: H - 6, "text-anchor": i < 2 ? "start" : i > n - 3 ? "end" : "middle" }, t.text);
    });
    const cross = add("rect", { class: "kk-hover", x: 0, y: T0, width: bw, height: H - T0 - B, visibility: "hidden" });
    svg.insertBefore(cross, svg.firstChild);
    const hit = add("rect", { x: L, y: T0, width: W - L - R, height: H - T0 - B, fill: "transparent" });
    const tip = el("div", "tip");
    tip.hidden = true;
    const move = (ev) => {
      const rc = svg.getBoundingClientRect();
      const px = ((ev.clientX - rc.left) / rc.width) * W;
      const i = Math.max(0, Math.min(n - 1, Math.floor((px - L) / bw)));
      const r = rows[i];
      cross.setAttribute("x", sx(i));
      cross.setAttribute("visibility", "visible");
      tip.replaceChildren(el("b", null, fmtMonth(r.d)), el("div", null, `総平均 前年比 ${pct(r.net)}`));
      parts
        .map((p, k) => [p, r.vals[k]])
        .sort((a, b) => b[1] - a[1])
        .forEach(([p, x]) => {
          const row = el("div");
          const sw = el("i");
          sw.style.background = p.color;
          row.append(sw, `${p.name} ${pt(x)}`);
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
    $("con-chart").replaceChildren(svg, tip);
  }

  // ---- 一覧の表 ----
  function renderTable() {
    const d = latest;
    $("tbl-month").textContent = fmtMonth(d);
    const rows = groups.map((g) => ({ g, c: contrib(g, d), y: yoy(g.code, d), m: mom(g.code, d) })).sort((a, b) => b.c - a.c);
    const maxY = Math.max(...rows.map((r) => Math.abs(r.y)).filter(isFinite), 1);
    const head = el("tr");
    head.append(el("th", null, "類別"), el("th", "num", "前年比 %"), el("th", "num", "寄与度 %pt"), el("th", "num", "前月比 %"));
    const num = (x, dg = 1) => sgn(x, dg);
    const trs = rows.map((r) => {
      const tr = el("tr");
      const td = el("td", "cg-name");
      const a = el("a", null, r.g.name);
      a.href = "#detail-panel";
      a.onclick = () => pick(r.g.code);
      td.append(a, el("span", "sub", `指数 ${val(r.g.code, d).toFixed(1)}`), el("span", "sub", `ウエイト ${r.g.weight.toFixed(1)}`));
      const ty = el("td", "num cg-yoy");
      const track = el("span", "cg-track");
      const bar = el("span", `cg-bar ${r.y >= 0 ? "pos" : "neg"}`);
      bar.style.width = `${(Math.abs(r.y) / maxY) * 50}%`;
      track.append(bar);
      ty.append(el("span", `cg-v ${cls(r.y)}`, num(r.y)), track);
      tr.append(td, ty, el("td", `num ${cls(r.c, 2)}`, num(r.c, 2)), el("td", `num ${cls(r.m)}`, num(r.m)));
      return tr;
    });
    const tot = el("tr", "kk-top");
    const sumC = rows.reduce((t, r) => t + r.c, 0);
    tot.append(
      el("td", "cg-name", "総平均"),
      el("td", `num ${cls(yoy(T, d))}`, num(yoy(T, d))),
      el("td", "num", `計 ${num(sumC, 2)}`),
      el("td", `num ${cls(mom(T, d))}`, num(mom(T, d)))
    );
    $("table").replaceChildren(head, ...trs, tot);
  }

  // ---- くわしく見る ----
  function pick(code) {
    state.pick = code;
    saveUrl();
    renderDetail();
  }

  function renderDetail() {
    const sel = $("pick");
    if (!sel.options.length) {
      sel.append(el("option", null, "総平均"));
      sel.options[0].value = T;
      for (const g of groups) {
        const o = el("option", null, g.name);
        o.value = g.code;
        sel.append(o);
      }
      sel.onchange = () => pick(sel.value);
    }
    const code = I[state.pick] ? state.pick : T;
    sel.value = code;
    buttons($("det-range"), Object.entries(RANGES), state.range, (k) => {
      state.range = k;
      saveUrl();
      renderDetail();
      renderGrid();
    });
    const xs = inRange(months, state.range);
    const lines = [{ name: nameOf(code), color: "var(--s1)", val: (d) => val(code, d) }];
    if (code !== T) lines.push({ name: "総平均", color: "var(--s-other)", dash: true, val: (d) => val(T, d) });
    const fmt1 = (x) => (isFinite(x) ? x.toFixed(1) : "-");
    MultiLine.draw($("det-chart"), $("det-legend"), {
      months: xs, lines, zero: false, nice: true, fmt: fmt1, tick: (v, dg) => v.toFixed(dg || 0),
      xTicks: yearTicks(xs), label: `${nameOf(code)}の指数`,
    });
    const ys = xs.filter((d) => isFinite(yoy(code, d)));
    MultiLine.draw($("yoy-chart"), $("yoy-legend"), {
      months: ys,
      lines: lines.map((l) => ({ ...l, val: (d) => yoy(l === lines[0] ? code : T, d) })),
      yoy: true, trim: false, nice: true, fmt: pct, tick: (v, dg) => `${v.toFixed(dg || 0)}%`,
      xTicks: yearTicks(ys), label: `${nameOf(code)}の前年比`,
    });
  }

  // ---- 小さなグラフの一覧 ----
  function spark(code, xs, kind) {
    const W = 200, H = 84, P = 3;
    const f = kind === "yoy" ? (c, d) => yoy(c, d) : (c, d) => val(c, d);
    const a = xs.map((d) => f(code, d)), t = xs.map((d) => f(T, d));
    const all = a.concat(t).filter(isFinite);
    let lo = Math.min(...all), hi = Math.max(...all);
    if (kind === "yoy") { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    if (hi - lo < 1e-9) { hi += 1; lo -= 1; }
    const sx = (i) => P + (i / Math.max(1, xs.length - 1)) * (W - 2 * P);
    const sy = (v) => P + ((hi - v) / (hi - lo)) * (H - 2 * P);
    const path = (vs) => {
      let s = "", pen = false;
      vs.forEach((v, i) => {
        if (!isFinite(v)) { pen = false; return; }
        s += `${pen ? "L" : "M"}${sx(i).toFixed(1)},${sy(v).toFixed(1)}`;
        pen = true;
      });
      return s;
    };
    const ref = kind === "yoy" ? 0 : 100;
    const refLine = ref >= lo && ref <= hi ? `<line class="cg-ref" x1="${P}" x2="${W - P}" y1="${sy(ref)}" y2="${sy(ref)}"/>` : "";
    return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">${refLine}` +
      `<path class="cg-tot" d="${path(t)}"/><path class="cg-line" d="${path(a)}"/></svg>`;
  }

  function renderGrid() {
    buttons($("sm-kind"), [["idx", "指数(2020年=100)"], ["yoy", "前年比"]], state.kind, (k) => {
      state.kind = k;
      saveUrl();
      renderGrid();
    });
    buttons($("sm-range"), Object.entries(RANGES), state.range, (k) => {
      state.range = k;
      saveUrl();
      renderGrid();
      renderDetail();
    });
    let xs = inRange(months, state.range);
    if (state.kind === "yoy") xs = xs.filter((d) => isFinite(yoy(T, d)));
    const lo = (c, d) => (state.kind === "yoy" ? yoy(c, d) : val(c, d));
    $("grid").replaceChildren(
      ...groups.map((g) => {
        const card = el("button", "cg-card");
        card.type = "button";
        const v = lo(g.code, latest);
        const head = el("div", "cg-head");
        head.append(el("span", "cg-t", g.name), el("span", `cg-n ${state.kind === "yoy" ? cls(v) : ""}`, state.kind === "yoy" ? pct(v) : v.toFixed(1)));
        const box = el("div", "cg-spark");
        box.innerHTML = spark(g.code, xs, state.kind);
        const lab = el("div", "cg-x");
        lab.append(el("span", null, `${xs[0].slice(0, 4)}`), el("span", null, `${latest.slice(0, 4)}`));
        card.append(head, box, lab);
        card.onclick = () => {
          pick(g.code);
          $("detail-panel").scrollIntoView({ behavior: "smooth", block: "start" });
        };
        return card;
      })
    );
  }

  fetch(`pipeline/data/cgpi.json?t=${Date.now()}`)
    .then((r) => {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    })
    .then((d) => {
      D = d;
      I = d.idx;
      T = d.total;
      groups = d.groups;
      sumW = groups.reduce((t, g) => t + g.weight, 0);
      months = Object.keys(I[T]).sort().filter((m) => m <= d.latest);
      latest = d.latest;
      $("title-date").textContent = `(${fmtMonth(latest)}分まで${d.updated ? `・${fmtDay(d.updated)} 更新` : ""})`;
      $("status").textContent = `${fmtMonth(latest)}分まで(日本銀行、${fmtMonth(months[0])}〜)`;
      renderSummary();
      renderContrib();
      renderTable();
      renderDetail();
      renderGrid();
    })
    .catch((e) => {
      console.error(e);
      $("status").textContent = "まだデータがありません。最初の更新をお待ちください。";
    });
})();
