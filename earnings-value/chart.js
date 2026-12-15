// 収益バリュー株選出(earnings-value/)の年足チャート。資産バリュー株選出(asset-value/)と同じ形。
// 年末株価・EPS×最高/最低PER・1株あたり純資産・自社株買い(棒・右軸)・配当を描く。
// earnings-value/index.html と cyclical-value/index.html から使う。
// 線の色や太さは読み込む側の CSS(svg .price / .hi / .lo / .bpsl / .bar など)で決める。
//
// 使い方: const c = EarningsValueChart.chart(r, pre); c.svg が <svg> の文字列、c.clipped は PER の線が枠外に出たか。
//   r   = select_earnings.py の build_chart() が作るデータ(p, b, hi, lo, bps, k, dps, cur, n, c)
//   pre = 同じページに同じ銘柄のチャートを何度も描くときの clipPath の id の区別
(function () {
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const yen = (v) => Math.round(v).toLocaleString("ja-JP");
  const W = 820, H = 320, L = 72, R = 150, T = 34, B = 74;
  const X0 = Date.UTC(2016, 5, 1), X1 = Date.UTC(2027, 1, 1);
  const t = (s) => { const [y, m, d] = s.split("-").map(Number); return Date.UTC(y, m - 1, d); };
  const xs = (s) => L + (t(s) - X0) / (X1 - X0) * (W - L - R);

  function niceMax(v) {
    if (!(v > 0)) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v))), n = v / p;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p;
  }

  function chart(r, pre = "") {
    const prices = r.p.map((x) => x[1]);
    const pmax = Math.max(...prices);
    const bandHi = (r.b || []).map((x) => x[1]).filter((v) => v != null);
    const bandLo = (r.b || []).map((x) => x[2]).filter((v) => v != null);
    const bpsV = (r.bps || []).map((x) => x[1]).filter((v) => v != null);
    const top = niceMax(Math.max(pmax * 1.15, ...bpsV.map((v) => v * 1.05),
      Math.min(Math.max(...bandHi, ...bandLo, 0) * 1.05, Math.max(pmax, ...bpsV) * 1.8)));
    const ys = (v) => T + (1 - v / top) * (H - T - B);
    const cid = "c" + pre + r.c;
    const x0 = Math.min(t(r.p[0][0]), t((r.bps && r.bps[0] || r.p[0])[0])) - 200 * 864e5;
    let g = `<defs><clipPath id="${cid}"><rect x="${L - 4}" y="${T - 4}" width="${W - L - R + 8}" height="${H - T - B + 8}"/></clipPath></defs>`;
    for (let i = 0; i <= 4; i++) {
      const v = top * i / 4, y = ys(v);
      g += `<line class="grid" x1="${L}" x2="${W - R}" y1="${y}" y2="${y}"/><text x="${L - 6}" y="${y + 4}" text-anchor="end">${yen(v)}</text>`;
    }
    const kmax = Math.max(...(r.k || []).map((x) => x[1]), 0);
    if (kmax > 0) {
      const ktop = niceMax(kmax * 1.1);
      const yk = (v) => T + (1 - v / ktop) * (H - T - B);
      const bw = (W - L - R) / 11 * 0.42;
      r.k.forEach((x) => {
        if (!x[1] || t(x[0]) < X0) return;
        const cx = xs(x[0]);
        g += `<rect class="bar" x="${(cx - bw / 2).toFixed(1)}" y="${yk(x[1]).toFixed(1)}" width="${bw.toFixed(1)}" height="${(H - B - yk(x[1])).toFixed(1)}" rx="2"><title>${x[0].slice(0, 7)}期 自社株買い ${x[1].toLocaleString("ja-JP", { maximumFractionDigits: 2 })}億円</title></rect>`;
      });
      for (let i = 0; i <= 4; i++) {
        const v = ktop * i / 4;
        g += `<text class="rax" x="${W - 4}" y="${yk(v) + 7}" text-anchor="end">${v.toLocaleString("ja-JP", { maximumFractionDigits: Number.isInteger(v) ? 0 : 2 })}</text>`;
      }
      g += `<text class="rax" x="${W - 4}" y="${T - 14}" text-anchor="end">億円</text>`;
    }
    for (let y = 2016; y <= 2025; y++) {
      g += `<text class="xax" x="${xs(y + "-12-31")}" y="${H - B + 26}" text-anchor="middle">${String(y).slice(2)}末</text>`;
    }
    g += `<text class="dps-h" x="${L - 6}" y="${H - 10}" text-anchor="end">配当(円)</text>`;
    (r.dps || []).forEach((x) => {
      if (t(x[0]) < X0) return;
      const v = x[1] == null ? "—" : x[1].toLocaleString("ja-JP", { maximumFractionDigits: 2 });
      g += `<text class="dps" x="${xs(x[0])}" y="${H - 8}" text-anchor="middle"><title>${x[0].slice(0, 7)}期 1株配当 ${v}円</title>${v}</text>`;
    });
    const segs = (arr, k) => {
      const out = []; let cur = [];
      arr.forEach((x) => {
        if (t(x[0]) < x0) return;
        if (x[k] == null) { if (cur.length) out.push(cur); cur = []; return; }
        cur.push(`${xs(x[0]).toFixed(1)},${ys(x[k]).toFixed(1)}`);
      });
      if (cur.length) out.push(cur);
      return out.map((s) => s.length > 1 ? `M${s.join("L")}` : "").join("");
    };
    g += `<g clip-path="url(#${cid})">`;
    if (r.hi != null) {
      g += `<path class="hi" d="${segs(r.b, 1)}"><title>EPS×最高PER ${r.hi}倍</title></path>`;
      g += `<path class="lo" d="${segs(r.b, 2)}"><title>EPS×最低PER ${r.lo}倍</title></path>`;
    }
    if (r.bps) g += `<path class="bpsl" d="${segs(r.bps, 1)}"><title>1株あたり純資産</title></path>`;
    g += `</g>`;
    if (r.p.length > 1) g += `<path class="price" d="M${r.p.map((x) => `${xs(x[0]).toFixed(1)},${ys(x[1]).toFixed(1)}`).join("L")}"/>`;
    r.p.forEach((x, i) => {
      const last = i === r.p.length - 1;
      g += `<circle class="${last ? "now" : "dot"}" cx="${xs(x[0])}" cy="${ys(x[1])}" r="${last ? 5 : 3.5}"><title>${last ? "現在" : x[0].slice(0, 4) + "年末"} ${yen(x[1])}円</title></circle>`;
    });
    const lx = xs(r.p[r.p.length - 1][0]) + 9;
    g += `<text class="lbl" x="${lx}" y="${ys(r.cur) + 4}">現在 ${yen(r.cur)}円</text>`;
    const used = [ys(r.cur)];
    const side = (v, color, label) => {
      if (v == null || v > top) return;
      const y = ys(v);
      if (used.some((u) => Math.abs(u - y) <= 13)) return;
      used.push(y);
      g += `<text x="${lx}" y="${y + 4}" style="fill:var(${color})">${label}${yen(v)}円</text>`;
    };
    const lastBps = r.bps && r.bps.length ? r.bps[r.bps.length - 1][1] : null;
    side(lastBps, "--bps", "純資産 ");
    const lastB = r.b && r.b.length ? r.b[r.b.length - 1] : [null, null, null];
    side(lastB[2], "--lo", "");
    side(lastB[1], "--hi", "");
    const clipped = Math.max(...bandHi, ...bandLo, 0) > top;
    return { svg: `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(r.n)}の年足チャート">${g}</svg>`, clipped };
  }

  // 凡例(earnings-value/index.html の「今回の3銘柄」の上と同じ並び)
  const LEGEND = '<span class="lp">株価（年末終値・右端は現在値）</span><span class="lv">1株あたり純資産</span>' +
    '<span class="lh">EPS×最高PER</span><span class="ll">EPS×最低PER</span><span class="lb">自社株買い額（決算期ごと・右軸、億円）</span>';

  window.EarningsValueChart = { chart, LEGEND };
})();
