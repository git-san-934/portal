(() => {
  "use strict";

  // チャートの作りは lev3watch(3倍ブル見張り台)に合わせている。x 軸だけ日付の間隔どおり(月次と日次が混ざるため)
  const DATA_URL = "data/analysis.json";
  const NS = "http://www.w3.org/2000/svg";
  const DAY = 86400000;
  const RANGES = [
    { key: "3m", label: "3か月", years: 0.25 },
    { key: "6m", label: "6か月", years: 0.5 },
    { key: "1y", label: "1年", years: 1 },
    { key: "3y", label: "3年", years: 3 },
    { key: "10y", label: "10年", years: 10 },
    { key: "all", label: "全期間", years: 0 },
  ];
  const STORE = "nikkei-per-settings";
  const state = { data: null, t: [], settings: { range: "3y", method: "fixed" } };
  try { Object.assign(state.settings, JSON.parse(localStorage.getItem(STORE) || "{}")); } catch (_) { /* 既定値のまま */ }
  const save = () => { try { localStorage.setItem(STORE, JSON.stringify(state.settings)); } catch (_) { /* noop */ } };

  const $ = (id) => document.getElementById(id);
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const el = (t, a = {}, p) => { const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); if (p) p.appendChild(e); return e; };
  const fmtD = (s) => s.replace(/-/g, "/");
  const pct = (v, d = 1) => (v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v * 100).toFixed(d) + "%");
  const yen = (v) => (v == null ? "—" : Math.round(v).toLocaleString("ja-JP") + "円");
  const times = (v) => (v == null ? "—" : v.toFixed(2) + "倍");
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const ZONE = { b: "買い時の検討", s: "売り時の検討", m: "中立(何もしない)" };

  // ---------- 判定の方法 ----------
  function methods() {
    const d = state.data;
    const out = [{ key: "fixed", label: "固定 14/16倍", test: "fixed_all" }];
    d.settings.rel_years.forEach((n) => out.push({ key: "rel" + n, label: `相対 過去${n}年`, test: "rel" + n, n }));
    return out;
  }
  const method = () => methods().find((m) => m.key === state.settings.method) || methods()[0];

  // その日の買いの線・売りの線(PER)
  function bands() {
    const S = state.data.series, m = method();
    if (!m.n) return { lo: S.per.map(() => 14), hi: S.per.map(() => 16), mean: null };
    const mean = S["m" + m.n], sd = S["s" + m.n];
    return {
      lo: mean.map((v, i) => (v == null ? null : v - sd[i])),
      hi: mean.map((v, i) => (v == null ? null : v + sd[i])),
      mean,
    };
  }
  const zoneAt = (per, lo, hi) => (lo == null ? null : per < lo ? "b" : per > hi ? "s" : "m");

  // ---------- チャート(lev3watch の lineChart を時間軸にしたもの) ----------
  function niceStep(x) { const p = Math.pow(10, Math.floor(Math.log10(x))), f = x / p; return (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * p; }

  function lineChart(host, o) {
    host.innerHTML = "";
    const W = host.clientWidth || 640, H = o.h || 260, m = { l: 52, r: o.right ? 50 : 12, t: 10, b: 24 };
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": o.label || "" }, host);
    const t = o.t, n = t.length, iw = W - m.l - m.r, ih = H - m.t - m.b;
    const t0 = t[0], t1 = t[n - 1];
    const X = (i) => m.l + (t1 === t0 ? 0 : ((t[i] - t0) / (t1 - t0)) * iw);
    let lo = Infinity, hi = -Infinity;
    for (const s of o.series.concat(o.extent || [])) for (const v of s.v) if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    const pad = (hi - lo) * 0.05; lo -= pad; hi += pad;
    if (o.ymin != null) lo = Math.max(lo, o.ymin);
    // 上限を超える値(2009年春の PER 100倍超など)は上端に貼りつけて描く
    const clipped = o.ymax != null && hi > o.ymax;
    if (clipped) hi = o.ymax;
    const Y = (v) => Math.max(m.t, m.t + ih - ((v - lo) / (hi - lo)) * ih);
    // 右軸(主の線の背景として、日経平均などを細く重ねる)
    let Y2 = Y, rlo = 0, rhi = 1;
    const R = o.right ? { ...o.right, r: true } : null;
    if (R) {
      rlo = Infinity; rhi = -Infinity;
      for (const v of R.v) if (v != null) { rlo = Math.min(rlo, v); rhi = Math.max(rhi, v); }
      if (rlo === Infinity) { rlo = 0; rhi = 1; }
      const rp = (rhi - rlo) * 0.05 || 1; rlo -= rp; rhi += rp;
      Y2 = (v) => m.t + ih - ((v - rlo) / (rhi - rlo)) * ih;
    }
    const all = R ? [R, ...o.series] : o.series; // 右軸の線は先に描いて、主の線の下にする
    const YY = (s) => (s.r ? Y2 : Y);
    // 買い時・売り時の期間の塗り
    if (o.zones) {
      let s = -1, z = null;
      const flush = (end) => {
        if (s >= 0 && z !== "m" && z != null) {
          const x1 = X(s), x2 = end < n ? X(end) : X(n - 1);
          el("rect", { x: x1, y: m.t, width: Math.max(1, x2 - x1), height: ih, fill: css(z === "b" ? "--shade-b" : z === "h" ? "--heat" : "--shade-s") }, svg);
        }
      };
      for (let i = 0; i <= n; i++) { const zi = i < n ? o.zones[i] : "end"; if (zi !== z) { flush(i); s = i; z = zi; } }
    }
    // 値の範囲ごとの横の帯(信用評価損益率の「過熱」「底の目安」など)。名前は帯の左上に書く
    const bandLabels = [];
    for (const b of o.hbands || []) {
      const yTop = Y(Math.min(b.hi, hi)), yBot = Y(Math.max(b.lo, lo));
      if (yBot - yTop < 1) continue;
      el("rect", { x: m.l, y: yTop, width: iw, height: yBot - yTop, fill: css(b.c) }, svg);
      if (b.label && yBot - yTop >= 14) bandLabels.push([b, b.top ? yTop + 13 : yBot - 5]);
    }
    // 目盛り
    const st = niceStep((hi - lo) / 4);
    for (let v = Math.ceil(lo / st) * st; v <= hi; v += st) {
      el("line", { x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v), stroke: css("--grid"), "stroke-width": 1 }, svg);
      el("text", { x: m.l - 6, y: Y(v) + 4, "text-anchor": "end" }, svg).textContent = o.yfmt(v);
    }
    if (R) {
      const st2 = niceStep((rhi - rlo) / 4);
      for (let v = Math.ceil(rlo / st2) * st2; v <= rhi; v += st2) {
        el("line", { x1: W - m.r, x2: W - m.r + 4, y1: Y2(v), y2: Y2(v), stroke: css(R.c) }, svg);
        el("text", { x: W - m.r + 6, y: Y2(v) + 4, "text-anchor": "start", style: `fill:${css(R.c)}` }, svg).textContent = R.yfmt(v);
      }
      el("line", { x1: W - m.r, x2: W - m.r, y1: m.t, y2: m.t + ih, stroke: css(R.c), "stroke-width": 1, opacity: 0.5 }, svg);
    }
    // x の目盛り
    const span = (t1 - t0) / (365.25 * DAY);
    const xk = span > 2.5 ? (i) => o.d[i].slice(0, 4) : (i) => o.d[i].slice(0, 7);
    const xf = span > 2.5 ? (i) => o.d[i].slice(0, 4) : (i) => (+o.d[i].slice(5, 7) === 1 ? o.d[i].slice(0, 4) : +o.d[i].slice(5, 7) + "月");
    let last = xk(0), lastX = -1e9;
    for (let i = 1; i < n; i++) {
      const k = xk(i); if (k === last) continue; last = k;
      if (X(i) - lastX < 46) continue; lastX = X(i);
      el("line", { x1: X(i), x2: X(i), y1: m.t + ih, y2: m.t + ih + 4, stroke: css("--border") }, svg);
      el("text", { x: X(i), y: H - 6, "text-anchor": "middle" }, svg).textContent = xf(i);
    }
    // 中立のあいだ(買いの線〜売りの線)の帯
    if (o.band) {
      let seg = [];
      const flush = () => {
        if (seg.length > 1) {
          let p = seg.map((i, k) => (k ? "L" : "M") + X(i).toFixed(1) + "," + Y(o.band.hi[i]).toFixed(1)).join("");
          for (let k = seg.length - 1; k >= 0; k--) p += "L" + X(seg[k]).toFixed(1) + "," + Y(o.band.lo[seg[k]]).toFixed(1);
          el("path", { d: p + "Z", fill: css("--neutral") }, svg);
        }
        seg = [];
      };
      for (let i = 0; i < n; i++) (o.band.hi[i] == null ? flush() : seg.push(i));
      flush();
    }
    // 線
    for (const s of all) {
      if (s.zc) {
        // 値によって線の色を変える(点と点のあいだは、あとの点の色)
        let pi = -1;
        s.v.forEach((v, i) => {
          if (v == null) { pi = -1; return; }
          if (pi >= 0) el("line", { x1: X(pi), y1: Y(s.v[pi]), x2: X(i), y2: Y(v), stroke: css(s.zc(v)), "stroke-width": s.w || 2, "stroke-linecap": "round" }, svg);
          pi = i;
        });
        continue;
      }
      let p = "", pen = false;
      const Ys = YY(s);
      s.v.forEach((v, i) => { if (v == null) { pen = false; return; } p += (pen ? "L" : "M") + X(i).toFixed(1) + "," + Ys(v).toFixed(1); pen = true; });
      el("path", { d: p, fill: "none", stroke: css(s.c), "stroke-width": s.w || 2, "stroke-linejoin": "round", "stroke-linecap": "round", "stroke-dasharray": s.dash || "", opacity: s.op || 1 }, svg);
    }
    // 帯の名前は線の上に、縁取りをつけて書く(線と重なっても読めるように)
    for (const [b, y] of bandLabels) el("text", { x: m.l + 6, y, stroke: css("--card"), "stroke-width": 3, "paint-order": "stroke", style: `fill:${css(b.tc || "--sub")};font-weight:600;font-size:11px` }, svg).textContent = b.label;
    // 線の名前(右端)
    for (const s of o.series) {
      if (!s.end) continue;
      let i = n - 1; while (i > 0 && s.v[i] == null) i--;
      if (s.v[i] == null) continue;
      el("text", { x: W - m.r, y: Y(s.v[i]) + (s.dy || -5), "text-anchor": "end", style: `fill:${css(s.c)};font-weight:600` }, svg).textContent = s.end;
    }
    // 買・売の印
    const markAt = {};
    for (const mk of o.marks || []) {
      markAt[mk.i] = mk;
      const x = X(mk.i), y = Y(mk.y), b = mk.k === "b", col = css(mk.c || (b ? "--in" : "--out"));
      if (mk.tri || (o.marks.length > 24 && !mk.big)) {
        // 合図が多いときは lev3watch の答え合わせのチャートと同じ小さな ▲▼ にする(重なって読めなくなるため)
        const sz = 5, ty = b ? y + 5 : y - 5, dir = b ? 1 : -1;
        el("path", { d: `M${x},${ty} L${x - sz},${ty + dir * sz * 1.6} L${x + sz},${ty + dir * sz * 1.6} Z`, fill: col, stroke: css("--card"), "stroke-width": 1, "stroke-linejoin": "round" }, svg);
        continue;
      }
      const cy = Math.min(m.t + ih - 10, Math.max(m.t + 10, b ? y + 20 : y - 20));
      el("line", { x1: x, x2: x, y1: y, y2: cy, stroke: col, "stroke-width": 1.5 }, svg);
      el("circle", { cx: x, cy: y, r: 3.5, fill: col, stroke: css("--card"), "stroke-width": 1.5 }, svg);
      if (mk.sq) el("rect", { x: x - 10, y: cy - 10, width: 20, height: 20, rx: 3, fill: col, stroke: css("--card"), "stroke-width": 2 }, svg);
      else el("circle", { cx: x, cy, r: 10, fill: col, stroke: css("--card"), "stroke-width": 2 }, svg);
      el("text", { x, y: cy + 4, "text-anchor": "middle", style: `fill:${mk.tc || "#fff"};font-weight:700;font-size:11px` }, svg).textContent = b ? "買" : "売";
    }
    // ホバー
    const cross = el("line", { y1: m.t, y2: m.t + ih, stroke: css("--sub"), "stroke-width": 1, opacity: 0 }, svg);
    const dots = all.map((s) => el("circle", { r: 4, fill: css(s.c), stroke: css("--card"), "stroke-width": 2, opacity: 0 }, svg));
    const tip = document.createElement("div"); tip.className = "tip"; tip.hidden = true; host.appendChild(tip);
    const hit = el("rect", { x: m.l, y: m.t, width: iw, height: ih, fill: "transparent" }, svg);
    const move = (ev) => {
      const r = svg.getBoundingClientRect(), sx = ((ev.clientX - r.left) * W) / r.width;
      const tt = t0 + ((sx - m.l) / iw) * (t1 - t0);
      let a = 0, b = n - 1;
      while (a < b) { const c = (a + b) >> 1; if (t[c] < tt) a = c + 1; else b = c; }
      if (a > 0 && tt - t[a - 1] < t[a] - tt) a--;
      const i = a;
      cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("opacity", 0.5);
      all.forEach((s, k) => { const v = s.v[i]; if (v == null) { dots[k].setAttribute("opacity", 0); return; } dots[k].setAttribute("cx", X(i)); dots[k].setAttribute("cy", YY(s)(v)); dots[k].setAttribute("opacity", 1); });
      const mk = markAt[i];
      tip.innerHTML = `<div class="d">${fmtD(o.d[i])}${o.tipExtra ? " · " + o.tipExtra(i) : ""}</div>` +
        (mk ? `<div><b style="color:${css(mk.c || (mk.k === "b" ? "--in" : "--out"))}">${mk.k === "b" ? "▲ " : "▼ "}${esc(mk.t)}</b></div>` : "") +
        o.series.concat(R ? [R] : []).filter((s) => !s.noTip).map((s) => `<div><i style="background:${css(s.c)}"></i>${s.n}　<b>${s.v[i] == null ? "—" : (s.tfmt || o.tfmt)(s.v[i])}</b></div>`).join("");
      tip.hidden = false;
      const px = (X(i) * r.width) / W, hw = r.width;
      tip.style.left = Math.min(Math.max(0, px + 12), hw - tip.offsetWidth) + "px";
      if (px + 12 + tip.offsetWidth > hw) tip.style.left = Math.max(0, px - 12 - tip.offsetWidth) + "px";
      tip.style.top = "8px";
    };
    hit.addEventListener("pointermove", move);
    hit.addEventListener("pointerdown", move);
    if (clipped) el("text", { x: m.l + 4, y: m.t + 12, style: "font-size:10px" }, svg).textContent = `${o.yfmt(o.ymax)}より上は上端に表示`;
    hit.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("opacity", 0); dots.forEach((d) => d.setAttribute("opacity", 0)); });
  }

  // ---------- 買いの合図(PER・PBR) ----------
  // 売りの合図は出さない(売り時は見ない)。買いの合図だけを出し、そのあとの値動きを確かめる
  const toT = (s) => Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10));
  const PER_LO = 14, PER_RE = 16, PBR_RE = 1.3;
  // PBR: 買いの線を下回ったあと、下から上に抜けた日が買い。次の合図は PBR が一度 1.3倍を超えてから(線の近くで何度も出ないように)
  // PER: 14倍を上から下に割った日が買い。次の合図は PER が一度 16倍を超えてから
  function buySignals(S, from, buyPbr) {
    const pbr = [], per = [];
    let armed = false, okB = true, okE = true, prev = null;
    for (let i = 0; i < S.date.length; i++) {
      if (S.date[i] < from || S.pbr[i] == null) continue;
      const b = S.pbr[i], e = S.per[i];
      if (b > PBR_RE) okB = true;
      if (b < buyPbr && okB) armed = true;
      else if (armed && b >= buyPbr) { pbr.push({ i, date: S.date[i], close: S.close[i], pbr: b, per: e }); armed = false; okB = false; }
      if (e > PER_RE) okE = true;
      if (okE && prev != null && prev >= PER_LO && e < PER_LO) { per.push({ i, date: S.date[i], close: S.close[i], pbr: b, per: e }); okE = false; }
      prev = e;
    }
    return { pbr, per, armed, okB, okE };
  }
  const sigs = () => { const T = state.data.trade; return buySignals(state.data.series, T.from, T.rule.buy_pbr); };

  function heatStat() {
    const H = state.data.heat;
    if (!H || !H.now) return "";
    const n = H.now, on = !!n[4];
    let since = null;
    for (let k = H.weeks.length - 1; k >= 0 && !!H.weeks[k][4] === on; k--) since = H.weeks[k][0];
    return `<div class="stat"><div class="k">過熱のサイン(信用の買い残)</div><div class="v ${on ? "zone-h" : ""}">${on ? "点灯中" : "消えている"}</div><div class="s">買い残が1年前より ${pct(n[2], 0)}(過去${H.rule.years}年で上位${Math.max(1, Math.round((1 - n[3]) * 100))}%)・${fmtD(n[0])}の週${since && since !== n[0] ? `・${fmtD(since)}の週から` : ""}</div></div>`;
  }

  function pcrStat() {
    const P = state.data.pcr;
    if (!P || !P.now || P.now.ma == null) return "";
    const n = P.now, r = n.rank;
    const lv = r == null ? "" : r >= 0.8 ? "いつもより高い(下落への備えが多い)" : r <= 0.2 ? "いつもより低い(楽観ぎみ)" : "いつもどおり";
    return `<div class="stat"><div class="k">プットコールレシオ(${P.rule.ma}日平均)</div><div class="v">${n.ma.toFixed(2)}倍</div><div class="s">${fmtD(n.ma_date)}まで${r == null ? "" : `・過去約${Math.round(n.rank_days / 250)}年で高い方から${Math.max(1, Math.round((1 - r) * 100))}%・${lv}`}・最新 ${fmtD(n.date)} ${n.ratio.toFixed(2)}倍</div></div>`;
  }

  const cho = (v) => (v == null ? "—" : (v / 1e6).toFixed(2) + "兆円"); // 百万円 → 兆円
  function marginStat() {
    const M = state.data.margin;
    if (!M || !M.now) return "";
    const n = M.now, r = M.rank;
    return `<div class="stat"><div class="k">信用残・信用倍率</div><div class="v">${n[3] == null ? "—" : n[3].toFixed(2) + "倍"}</div><div class="s">買い残 ${cho(n[2])}・売り残 ${cho(n[1])}・${fmtD(n[0])}の週${r == null ? "" : `・信用倍率は過去${M.rank_years}年で高い方から${Math.max(1, Math.round((1 - r) * 100))}%`}</div></div>`;
  }

  // 信用評価損益率の状態(analyze.py の HYOKA_ZONES と同じ区切り)
  const HZ = { h: { c: "--hz-h", tc: "--hz-ht" }, m: { c: "--hz-m", tc: "--line" }, w: { c: "--hz-w", tc: "--muted" }, b: { c: "--hz-b", tc: "--hz-bt" } };
  function hyokaStat() {
    const H = state.data.hyoka;
    if (!H || !H.now) return "";
    const [d, x] = H.now, z = H.zones.find((q) => q[2] === H.zone);
    const msg = { h: "信用で買った人の多くが儲かっている状態。買いが行き過ぎ、天井が近いことが多い", m: "ふつうの範囲", w: "信用で買った人の含み損が多い状態。下げが続いている", b: "含み損に耐えられない人の投げ売りが出る水準。底になりやすい" }[H.zone];
    const r = H.rank, rk = r == null ? "" : r >= 0.5 ? `・過去${H.rank_years}年で高い方から${Math.max(1, Math.round((1 - r) * 100))}%` : `・過去${H.rank_years}年で低い方から${Math.max(1, Math.round(r * 100))}%`;
    return `<div class="stat"><div class="k">信用評価損益率</div><div class="v" style="color:var(${HZ[H.zone].tc})">${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toFixed(2)}%</div><div class="s"><b style="color:var(${HZ[H.zone].tc})">${z ? z[1] : ""}</b>・${msg}・${fmtD(d)}の週${H.since !== d ? `(${fmtD(H.since)}の週からこの状態)` : ""}${rk}</div></div>`;
  }

  function viStat() {
    const V = state.data.vi;
    if (!V || !V.now) return "";
    const [d, x] = V.now, r = V.rank;
    const lv = x >= 30 ? "不安が強い" : x >= 20 ? "ふだんどおり" : "落ち着いている";
    return `<div class="stat"><div class="k">日経平均VI(恐怖指数)</div><div class="v">${x.toFixed(1)}</div><div class="s">${lv}・${V.rank_days >= 500 ? "過去3年" : `${fmtD(V.days[0][0])}から`}で高い方から${Math.max(1, Math.round((1 - r) * 100))}%・${fmtD(d)}</div></div>`;
  }

  function renderTrade() {
    const T = state.data.trade;
    if (!T) return;
    const R = T.rule, now = T.now, S = state.data.series, G = sigs();
    $("t-lead").textContent = `売りの合図は出さず、買いの合図だけを出します。PBR は${R.buy_pbr.toFixed(1)}倍を下回ったあと、下から上に${R.buy_pbr.toFixed(1)}倍を抜けた日、PER は${PER_LO}倍を上から下に割った日が買いの合図です。合図は終値で判定します。`;
    const last = [...G.pbr.map((x) => ({ ...x, k: "PBR" })), ...G.per.map((x) => ({ ...x, k: "PER" }))].sort((a, b) => (a.date < b.date ? 1 : -1))[0];
    const end = S.date.length - 1, recent = last && end - last.i <= 5;
    const pill = $("t-pill");
    pill.classList.toggle("out", !recent);
    pill.classList.remove("mid");
    $("t-pillv").textContent = recent ? `買いの合図(${last.k})` : "合図はまだ";
    $("t-pills").textContent = last ? `最後の合図 ${fmtD(last.date)}(${last.k})` : "";
    const bp = now.buy_price;
    const pbrS = G.armed ? `線を割っています。${yen(bp)}を上に抜けたら買いの合図`
      : !G.okB ? `前の合図のあと PBR が${PBR_RE}倍を超えていないので、次の合図はまだ出ません`
      : `あと ${pct(1 - bp / now.close).replace("+", "")} 下がって線を割り、そのあと上に抜けたら買いの合図`;
    const perS = !G.okE ? `前の合図のあと PER が${PER_RE}倍を超えていないので、次の合図はまだ出ません`
      : now.per < PER_LO ? `いま${PER_LO}倍より下です。一度${PER_LO}倍を超えてから割ると合図`
      : `あと ${pct(1 - PER_LO / now.per).replace("+", "")} 下がって${PER_LO}倍を割ったら買いの合図(利益が同じなら)`;
    // 見出しの隣: 基準日・日経平均・前日比
    const ci = S.close.map((x, i) => i).filter((i) => S.close[i] != null);
    const i1 = ci[ci.length - 1], i0 = ci[ci.length - 2];
    if (i1 != null) {
      const c1 = S.close[i1], c0 = i0 != null ? S.close[i0] : null, dv = c0 == null ? null : c1 - c0;
      const cls = dv == null ? "" : dv > 0 ? "up" : dv < 0 ? "dn" : "";
      const n2 = (v) => v.toLocaleString("ja-JP", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      const wd = "日月火水木金土"[new Date(S.date[i1] + "T00:00:00").getDay()];
      const [yy, md] = [S.date[i1].slice(0, 4), fmtD(S.date[i1].slice(5))];
      $("t-nk").innerHTML = `
        <div class="nk-d"><span class="nk-y">${yy}/</span>${md}(${wd})<span class="nk-l"> 終値</span></div>
        <div class="nk-v"><span class="nk-l">日経平均 </span><b>${n2(c1)}</b>円</div>
        <div class="nk-c ${cls}"><span class="nk-l">前日比 </span><b>${dv == null ? "—" : (dv > 0 ? "+" : dv < 0 ? "−" : "±") + n2(Math.abs(dv))}</b><span class="nk-l">円</span>${dv == null ? "" : `(${dv === 0 ? "±0.00%" : pct(dv / c0, 2)})`}</div>`;
    }
    $("t-stats").innerHTML = `
      <div class="stat"><div class="k">PBR / PER</div><div class="v">${now.pbr.toFixed(2)}倍 / ${now.per.toFixed(1)}倍</div><div class="s">日経平均 ${yen(now.close)}(${fmtD(T.to)})</div></div>
      <div class="stat"><div class="k">PBR の買いの線の株価(${R.buy_pbr}倍)</div><div class="v zone-b">${yen(bp)}</div><div class="s">${pbrS}</div></div>
      ${heatStat()}
      ${marginStat()}
      ${hyokaStat()}
      ${viStat()}
      ${pcrStat()}
      <div class="stat"><div class="k">PER の買いの線(${PER_LO}倍)の株価</div><div class="v zone-b">${yen(now.close * PER_LO / now.per)}</div><div class="s">${perS}</div></div>`;

  }

  // ---------- 3つのチャート ----------
  function renderCharts() {
    const d = state.data, S = d.series, T = d.trade;
    if (!T) return;
    const R = T.rule, G = sigs();
    const all = S.date.map((x, i) => i).filter((i) => S.pbr[i] != null && S.date[i] >= T.from);
    const r = RANGES.find((x) => x.key === state.settings.range2) || RANGES[RANGES.length - 1];
    const tEnd = state.t[all[all.length - 1]];
    const idx = r.years ? all.filter((i) => state.t[i] >= tEnd - r.years * 365.25 * DAY) : all;
    const dd = idx.map((i) => S.date[i]), tt = idx.map((i) => state.t[i]);
    const pos = {}; dd.forEach((x, k) => (pos[x] = k));
    const v = (key, f = (x) => x) => idx.map((i) => (S[key][i] == null ? null : f(S[key][i])));
    const pbrT = G.pbr.filter((t) => pos[t.date] != null), perT = G.per.filter((t) => pos[t.date] != null);
    const pbrMark = (y) => (t) => ({ i: pos[t.date], y: y(t), k: "b", c: "--pbr-b", tc: "#1a1a1a", sq: true, big: true, t: `PBR の買いの合図(PBR ${t.pbr.toFixed(2)}倍)` });
    const perMark = (y) => (t) => ({ i: pos[t.date], y: y(t), k: "b", big: true, t: `PER の買いの合図(PER ${t.per.toFixed(1)}倍)` });
    const tip = (k) => `PER ${S.per[idx[k]].toFixed(1)}倍 · PBR ${S.pbr[idx[k]].toFixed(2)}倍`;
    const nk = { n: "日経平均(右軸)", v: v("close"), c: "--nk", w: 1.75, op: 0.9, yfmt: (x) => (x >= 10000 ? (x / 10000).toLocaleString("ja-JP") + "万" : x.toLocaleString("ja-JP")), tfmt: (x) => yen(x) };
    const yenAx = (x) => (x >= 10000 ? (x / 10000).toLocaleString("ja-JP") + "万" : x.toLocaleString("ja-JP"));
    // 過熱のサイン(信用取引の買い残)が点灯していた期間(⑤の塗りに使う)
    const H = d.heat;
    let zones = null;
    if (H && H.weeks.length) {
      let w = 0, on = 0;
      zones = dd.map((x) => { while (w < H.weeks.length && H.weeks[w][1] <= x) { on = H.weeks[w][4]; w++; } return on ? "h" : "m"; });
    }
    // ① 日経平均
    const perAt = (k, x) => { const i = idx[k], p = S.per[i], c = S.close[i]; return p && c ? Math.round((c / p) * x) : null; };
    lineChart($("ch-n"), {
      d: dd, t: tt, h: 300, label: "日経平均と買いの合図",
      // PER が20倍・14倍だったら日経平均はいくらか(その日の1株あたり利益 = 日経平均 ÷ PER に掛ける。PER は2004年9月から)
      series: [
        { n: "PER20倍の水準", v: dd.map((_, k) => perAt(k, 20)), c: "--c4", w: 1.5, dash: "5 4", end: "PER20倍" },
        { n: "PER14倍の水準", v: dd.map((_, k) => perAt(k, 14)), c: "--in", w: 1.5, dash: "5 4", end: "PER14倍", dy: 14 },
        { n: "日経平均", v: v("close"), c: "--line", w: 1.75 },
      ],
      marks: [...perT.map(perMark((t) => t.close)), ...pbrT.map(pbrMark((t) => t.close))],
      ymin: 0, yfmt: yenAx, tfmt: (x) => yen(x), tipExtra: tip,
    });
    // ② PER
    $("per-lo").textContent = `${PER_LO}倍`;
    lineChart($("ch-per"), {
      d: dd, t: tt, h: 220, label: "PER",
      series: [
        { n: "買いの線", v: dd.map(() => PER_LO), c: "--in", w: 1.5, dash: "5 4", noTip: true },
        { n: "PER", v: v("per"), c: "--line", w: 1.75 },
      ],
      marks: perT.map(perMark((t) => Math.min(t.per, 30))), ymin: 0, ymax: 30, right: nk,
      yfmt: (x) => x + "倍", tfmt: (x) => x.toFixed(2) + "倍",
    });
    // ③ PBR
    $("pbr-lo").textContent = `${R.buy_pbr}倍`;
    lineChart($("ch-pbr"), {
      d: dd, t: tt, h: 220, label: "PBR",
      series: [
        { n: "買いの線", v: dd.map(() => R.buy_pbr), c: "--in", w: 1.5, dash: "5 4", noTip: true },
        { n: "PBR", v: v("pbr"), c: "--line", w: 1.75 },
      ],
      marks: pbrT.map(pbrMark((t) => t.pbr)), ymin: 0, right: nk,
      yfmt: (x) => x.toFixed(1) + "倍", tfmt: (x) => x.toFixed(2) + "倍",
    });
    // ④ プットコールレシオ
    const P = d.pcr;
    $("pcr-box").hidden = !P;
    if (P) {
      const byD = {}, byM = {};
      P.days.forEach((x) => (byD[x[0]] = x));
      P.months.forEach((x) => (byM[x[0]] = x[1]));
      $("pcr-ma").textContent = P.rule.ma;
      lineChart($("ch-pcr"), {
        d: dd, t: tt, h: 220, label: "プットコールレシオ",
        series: [
          { n: "1倍", v: dd.map(() => 1), c: "--sub", w: 1, dash: "3 4", noTip: true },
          { n: "月ごと", v: dd.map((x) => byM[x.slice(0, 7)] ?? null), c: "--c2", w: 1.5, dash: "5 4" },
          { n: "日ごと", v: dd.map((x) => (byD[x] ? byD[x][3] : null)), c: "--muted", w: 1, op: 0.55 },
          { n: `${P.rule.ma}日平均`, v: dd.map((x) => (byD[x] ? byD[x][4] : null)), c: "--c1", w: 2 },
        ],
        ymin: 0, ymax: 3, right: nk,
        yfmt: (x) => x.toFixed(1) + "倍", tfmt: (x) => x.toFixed(2) + "倍",
        tipExtra: (k) => { const x = byD[dd[k]]; return x ? `プット ${x[1].toLocaleString("ja-JP")} · コール ${x[2].toLocaleString("ja-JP")}${x[5] === "d" ? "(概算)" : ""}` : ""; },
      });
    }
    // ⑤⑥ 信用残・信用倍率(週ごとの値を、次の週の値が出るまで続けて描く。最後の週から2週より先は描かない)
    const M = d.margin;
    $("margin-box").hidden = !M;
    if (M) {
      let w = -1;
      const at = dd.map((x) => {
        while (w + 1 < M.weeks.length && M.weeks[w + 1][0] <= x) w++;
        return w >= 0 && toT(x) - toT(M.weeks[w][0]) <= 14 * DAY ? M.weeks[w] : null;
      });
      const wk = (k) => (at[k] ? `${fmtD(at[k][0])}の週` : "");
      lineChart($("ch-mg"), {
        zones, d: dd, t: tt, h: 220, label: "信用残",
        series: [
          { n: "売り残", v: at.map((x) => (x ? x[1] / 1e6 : null)), c: "--c2", w: 1.75 },
          { n: "買い残", v: at.map((x) => (x ? x[2] / 1e6 : null)), c: "--c1", w: 2 },
        ],
        ymin: 0, right: nk, yfmt: (x) => x + "兆", tfmt: (x) => x.toFixed(2) + "兆円", tipExtra: wk,
      });
      lineChart($("ch-mr"), {
        d: dd, t: tt, h: 200, label: "信用倍率",
        series: [{ n: "信用倍率", v: at.map((x) => (x ? x[3] : null)), c: "--c4", w: 2 }],
        ymin: 0, right: nk, yfmt: (x) => x + "倍", tfmt: (x) => x.toFixed(2) + "倍", tipExtra: wk,
      });
    }
    // ⑦ 信用評価損益率(週ごとの値を、次の週まで続けて描く。最後の週から2週より先は描かない)
    const Hy = d.hyoka;
    $("hyoka-box").hidden = !Hy;
    if (Hy) {
      let w = -1;
      const at = dd.map((x) => {
        while (w + 1 < Hy.weeks.length && Hy.weeks[w + 1][0] <= x) w++;
        return w >= 0 && toT(x) - toT(Hy.weeks[w][0]) <= 14 * DAY ? Hy.weeks[w] : null;
      });
      const zk = (v) => Hy.zones.find((q) => v >= q[0])[2];
      const sgn = (x) => (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x);
      lineChart($("ch-hy"), {
        d: dd, t: tt, h: 240, label: "信用評価損益率",
        hbands: [
          { lo: -3, hi: 50, c: "--hz-h", label: "過熱(天井の目安) −3%より上", tc: "--hz-ht", top: true },
          { lo: -20, hi: -10, c: "--hz-w" },
          { lo: -80, hi: -20, c: "--hz-b", label: "底の目安(投げ売り) −20%より下", tc: "--hz-bt" },
        ],
        extent: [{ v: [0, -25] }],
        series: [
          { n: "0%", v: dd.map(() => 0), c: "--sub", w: 1, dash: "3 4", noTip: true },
          { n: "信用評価損益率", v: at.map((x) => (x ? x[1] : null)), c: "--line", w: 2.25, zc: (v) => HZ[zk(v)].tc },
        ],
        right: nk, yfmt: (x) => sgn(x) + "%", tfmt: (x) => sgn(x.toFixed(2)) + "%",
        tipExtra: (k) => (at[k] ? `${fmtD(at[k][0])}の週 · ${Hy.zones.find((q) => q[2] === zk(at[k][1]))[1]}` : ""),
      });
    }
    // ⑧ 日経平均VI
    const V = d.vi;
    $("vi-box").hidden = !V;
    if (V) {
      const byV = {};
      V.days.forEach((x) => (byV[x[0]] = x[1]));
      lineChart($("ch-vi"), {
        d: dd, t: tt, h: 220, label: "日経平均VI",
        series: [
          { n: "日経平均VI", v: dd.map((x) => byV[x] ?? null), c: "--c2", w: 1.75 },
        ],
        ymin: 0, ymax: 80, right: nk, yfmt: (x) => String(x), tfmt: (x) => x.toFixed(1),
      });
    }
    $("chnote").textContent = "①の点線は、その日の1株あたり利益(日経平均 ÷ PER)のままで PER が20倍・14倍だったら日経平均がいくらになるかを表します(PER は2004年9月からなので、それより前は線がありません)。PER は30倍より上を上端に貼りつけて表示しています(2009年春はリーマン・ショック後に利益が大きく減り、PER が100倍を超えました)。売りの合図は出していません。" +
      (zones ? ` ⑤の薄い色の期間は信用の買い残による「過熱のサイン」の点灯中です。信用取引の買い残(金額)が1年前からどれだけ増えたかが、過去${H.rule.years}年の中で上位${Math.round(H.rule.top * 100)}%に入った週(公表を待つため申込日の${H.rule.lag_days}日後から)に点灯します。` : "") +
      (P ? ` ④のプットコールレシオは、日経225オプションのプットの取引高をコールの取引高で割ったものです(JPX の統計)。高いほど下落に備える取引が多く、悲観が強いことを表します(日経225オプションはいつも1倍を超えがちです)。日ごとの値は${P.days.length ? fmtD(P.days[0][0]) : "—"}から、月ごとの値は${P.months.length ? P.months[0][0].replace("-", "/") : "—"}からです。前月までは月間統計資料の確定値、今月は毎日ためた概算値です。売買の合図ではなく目安です。` : "") +
      (M ? ` ⑤⑥の信用残は、信用取引の買い残・売り残の合計です(JPX の「信用取引現在高」、週ごと、申込日の数営業日後に公表)。買い残が多いほど、あとで売られる株が多いことを表します。信用倍率は買い残の株数を売り残の株数で割ったもので、高いほど買いに偏っています。売買の合図ではなく目安です。` : "") +
      (Hy ? ` ⑦の信用評価損益率は、信用取引で株を買った人の含み損益が、買った金額の何%かを表します(二市場、週ごと。トレーダーズ・ウェブの公表値、${fmtD(Hy.weeks[0][0])}から)。ふだんはマイナス(含み損)で、−3%より上は買った人の多くが儲かっていて買いが行き過ぎた状態(天井の目安)、−20%より下は含み損に耐えきれない投げ売りが出る状態(底の目安)とよく言われます。線の色は、オレンジ=過熱、黒=ふつう、灰=弱い(−10〜−20%)、赤=底の目安です。ただし2001〜2026年で確かめると、−3%より上だった週の1年後の日経平均は平均+15%(全部の週の平均は+10%)で、天井の目安としてはあまり当たっていません。−20%より下だった週の半年後は平均+7.6%(全部の週は+4.7%)でした。売買の合図ではなく目安です。` : "") +
      (V ? ` ⑧の日経平均VIは、日経225オプションから計算される「日本版の恐怖指数」で、市場が今後1か月に見込む値動きの大きさを表します(日経の公表値。日ごとの値は${fmtD(V.days[0][0])}から)。20前後が落ち着いた状態、30を超えると不安が強いとされます。80より上は上端に表示しています。売買の合図ではなく目安です。` : "");
  }

  function seg(box, options, key, onChange) {
    box.innerHTML = "";
    options.forEach((o) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = o.label;
      b.setAttribute("aria-pressed", String(state.settings[key] === o.key));
      b.onclick = () => { state.settings[key] = o.key; save(); seg(box, options, key, onChange); onChange(); };
      box.appendChild(b);
    });
  }

  function renderAll() {
    const d = state.data;
    state.t = d.series.date.map((x) => Date.UTC(+x.slice(0, 4), +x.slice(5, 7) - 1, +x.slice(8, 10)));
    if (!state.settings.range2) state.settings.range2 = "all";
    seg($("rng"), RANGES, "range2", renderCharts);
    renderTrade();
    renderCharts();
  }

  async function load(noCache) {
    const st = $("status");
    try {
      const r = await fetch(DATA_URL + (noCache ? `?t=${Date.now()}` : ""), { cache: noCache ? "no-store" : "default" });
      if (!r.ok) throw new Error(r.status);
      state.data = await r.json();
    } catch (e) {
      st.textContent = "データを読み込めませんでした。少し待ってから再読み込みしてください。";
      st.classList.add("error");
      return;
    }
    st.classList.remove("error");
    const d = state.data;
    const up = d.updated ? d.updated.replace("T", " ").slice(0, 16).replace(/-/g, "/") : "";
    if (!d.ready) {
      st.textContent = `${d.message}(確認 ${up})`;
      $("main").style.display = "none";
      return;
    }
    st.textContent = `最新データ ${fmtD(d.current.date)} ・ 分析 ${up}`;
    $("main").style.display = "contents";
    renderAll();
  }

  $("reload").onclick = async () => { $("reload").disabled = true; await load(true); $("reload").disabled = false; };
  // 「今すぐ更新」: 更新依頼の Issue を作る画面を開く。所有者が作ると Actions が PER を取り直して分析し直す
  // (.github/workflows/request-nikkei-per-update.yml)。トークンはページに置かない
  const q = new URLSearchParams({
    title: "日経平均PERを更新",
    body: "日経平均PER 買い時・売り時の「今すぐ更新」から作成。\n\nこのまま「Create」(または「Submit new issue」)を押すと、2〜5分で PER の取得・再分析とページの更新が行われます。反映後にページの「最新データを読み込む」を押してください。",
  });
  $("refresh").href = `https://github.com/git-san-934/portal/issues/new?${q}`;

  let rt;
  window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => state.data && state.data.ready && renderCharts(), 150); });
  load(false);
})();
