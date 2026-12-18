// ポータルのいちばん上「今日の株式市場」欄。market-today/data/summary.json を読んで描く。
// データは GitHub Actions(update-market-today.yml)が平日 15:30 の大引けのあとに作り直す。
(function () {
  "use strict";
  var root = document.getElementById("market-today");
  if (!root) return;
  var base = root.getAttribute("data-base") || "market-today/";
  var WD = "日月火水木金土";

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function md(iso) {
    var p = iso.split("-");
    return +p[1] + "/" + +p[2];
  }
  function longDate(iso) {
    var p = iso.split("-").map(Number);
    var wd = new Date(Date.UTC(p[0], p[1] - 1, p[2])).getUTCDay(); // 見る人の時間帯に左右されないように
    return p[0] + "年" + p[1] + "月" + p[2] + "日(" + WD[wd] + ")";
  }
  function ymd(iso) {
    var p = iso.split("-");
    return p[0] + "/" + +p[1] + "/" + +p[2];
  }
  function niceStep(range, n) {
    var raw = range / n;
    var mag = Math.pow(10, Math.floor(Math.log10(raw)));
    var f = raw / mag;
    return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * mag;
  }

  // 1本の折れ線グラフ(上=高い、右=新しい)。指で触ると、その日の値が出る
  // extras: 点線で重ねる線 [{values, label, cls, below}](below: 名前を線の下に置く)(日経平均の PER20倍・14倍など)
  // span: "3m" | "1y" | "10y"(目盛りの間かくと「○○でいちばん高い」の言葉が変わる)
  function lineChart(el, chart, fmt, unitWord, extras, span) {
    span = span || "1y";
    var spanWord = SPANS[span].word;
    var dates = chart.dates, vals = chart.values, n = vals.length;
    if (n < 2) { el.innerHTML = ""; return; }
    extras = (extras || []).filter(function (e) { return e.values && e.values.length === n; });
    var W = 340, H = extras.length ? 230 : 190, L = 6, R = 50, T = 22, B = 22;
    var all = vals.concat.apply(vals, extras.map(function (e) { return e.values; }));
    var max = Math.max.apply(null, vals);
    var lo = Math.min.apply(null, all), hi0 = Math.max.apply(null, all);
    var step = niceStep(hi0 - lo || 1, extras.length ? 5 : 4);
    var y0 = Math.floor(lo / step) * step, y1 = Math.ceil(hi0 / step) * step;
    var x = function (i) { return L + (W - L - R) * i / (n - 1); };
    var y = function (v) { return T + (H - T - B) * (1 - (v - y0) / (y1 - y0)); };
    var dec = step < 1 ? 1 : 0;
    var s = "";
    for (var g = y0; g <= y1 + step / 2; g += step) {
      s += '<line class="grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + y(g) + '" y2="' + y(g) + '"/>';
      s += '<text class="axis" x="' + (W - R + 6) + '" y="' + (y(g) + 4) + '">' +
        Number(g).toLocaleString("ja-JP", { minimumFractionDigits: dec, maximumFractionDigits: dec }) + "</text>";
    }
    // 下の目盛り: 3ヶ月=毎月、1年=3か月ごと、10年=2年ごと(1月)
    var lastM = dates[0].slice(0, 7);
    for (var i = 1; i < n; i++) {
      var m = dates[i].slice(0, 7);
      if (m !== lastM) {
        lastM = m;
        var mm = +m.slice(5), yy = +m.slice(0, 4), lab = null;
        if (span === "10y") { if (mm === 1 && yy % 2 === 0) lab = yy + "年"; }
        else if (span === "3m" || (mm - 1) % 3 === 0) lab = mm === 1 ? yy + "年1月" : mm + "月";
        if (lab && x(i) > L + 14 && x(i) < W - R - 14) {
          s += '<text class="axis" text-anchor="middle" x="' + x(i) + '" y="' + (H - 4) + '">' + lab + "</text>";
        }
      }
    }
    var pts = vals.map(function (v, i) { return x(i).toFixed(1) + "," + y(v).toFixed(1); });
    // 点線(名前は左はし、線の上に)
    extras.forEach(function (e) {
      var ep = e.values.map(function (v, i) { return x(i).toFixed(1) + "," + y(v).toFixed(1); });
      s += '<path class="extra ' + e.cls + '" d="M' + ep.join(" L") + '"/>';
      if (span === "10y") return; // 10年は線の名前が左はしで重なるので、名前は下の説明だけにする
      s += '<text class="mark extra-label ' + e.cls + '" x="' + (L + 2) + '" y="' + (y(e.values[0]) + (e.below ? 12 : -5)) + '">' + esc(e.label) + "</text>";
    });
    s += '<path class="area" d="M' + x(0) + "," + y(y0) + " L" + pts.join(" L") + " L" + x(n - 1) + "," + y(y0) + ' Z"/>';
    s += '<path class="line" d="M' + pts.join(" L") + '"/>';
    // いちばん高い日・今日に目じるし
    var hi = vals.indexOf(max);
    s += '<circle class="dot" r="4" cx="' + x(hi) + '" cy="' + y(max) + '"/>';
    var anchor = x(hi) > W * 0.7 ? "end" : x(hi) < W * 0.2 ? "start" : "middle";
    s += '<text class="mark" text-anchor="' + anchor + '" x="' + x(hi) + '" y="' + (y(max) - 8) + '">' + spanWord + "でいちばん高い " + fmt(max) + "</text>";
    s += '<circle class="dot" r="5" cx="' + x(n - 1) + '" cy="' + y(vals[n - 1]) + '"/>';
    var ty = y(vals[n - 1]) + (y(vals[n - 1]) > H - B - 24 ? -10 : 18);
    s += '<text class="mark" text-anchor="end" x="' + (x(n - 1) - 4) + '" y="' + ty + '">今日 ' + fmt(vals[n - 1]) + "</text>";
    s += '<line class="hair" visibility="hidden" y1="' + T + '" y2="' + (H - B) + '" x1="-10" x2="-10"/>';
    s += '<circle class="dot hdot" visibility="hidden" r="4" cx="-10" cy="-10"/>';
    s += '<rect x="' + L + '" y="0" width="' + (W - L - R) + '" height="' + H + '" fill="transparent"/>';

    el.innerHTML = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(unitWord) +
      'の過去' + spanWord + "の動き。いちばん高い " + esc(fmt(max)) + "、今日 " + esc(fmt(vals[n - 1])) + '">' + s +
      '</svg><div class="mt-tip" hidden></div>';
    var svg = el.querySelector("svg"), tip = el.querySelector(".mt-tip");
    var hair = svg.querySelector(".hair"), hdot = svg.querySelector(".hdot");
    function move(ev) {
      var r = svg.getBoundingClientRect();
      var px = (ev.clientX - r.left) * W / r.width;
      var i = Math.round((px - L) / (W - L - R) * (n - 1));
      i = Math.max(0, Math.min(n - 1, i));
      hair.setAttribute("x1", x(i)); hair.setAttribute("x2", x(i));
      hdot.setAttribute("cx", x(i)); hdot.setAttribute("cy", y(vals[i]));
      tip.hidden = false;
      hair.setAttribute("visibility", "visible"); hdot.setAttribute("visibility", "visible");
      tip.textContent = (span === "10y" ? ymd(dates[i]) + "の週" : md(dates[i])) + "  " + fmt(vals[i]) + extras.map(function (e) {
        return "\n" + e.label + " " + fmt(e.values[i]);
      }).join("");
      var left = x(i) * r.width / W;
      tip.style.left = Math.max(50, Math.min(r.width - 50, left)) + "px";
    }
    function leave() {
      tip.hidden = true;
      hair.setAttribute("visibility", "hidden"); hdot.setAttribute("visibility", "hidden");
    }
    svg.addEventListener("pointermove", move);
    svg.addEventListener("pointerdown", move);
    svg.addEventListener("pointerleave", leave);
  }

  // 「12/10 15:30の数字」。時刻のない数字(終値・週1回など)は「12/9 終値」のように出す
  function asOf(r) {
    if (r.time) return md(r.date) + " " + r.time + "の数字";
    if (r.asof) return md(r.date) + " " + r.asof;
    return md(r.date) + "の数字";
  }

  function arrow(dir) {
    return dir === "up" ? "▲" : dir === "down" ? "▼" : dir === "flat" ? "→" : "";
  }

  function table(rows) {
    var h = '<table class="mt-table"><thead><tr><th>項目</th><th class="num">今日の数字</th><th class="num">前とくらべて</th></tr></thead><tbody>';
    rows.forEach(function (r) {
      var cls = r.dir === "up" ? "mt-up" : r.dir === "down" ? "mt-down" : "mt-flat";
      var word = r.dir === "up" ? "上がった" : r.dir === "down" ? "下がった" : r.dir === "flat" ? "ほぼ同じ" : "";
      h += "<tr><td><span class=\"nm\">" + esc(r.name) + "</span></td>" +
        '<td class="num">' + esc(r.value) + '<span class="when">' + esc(asOf(r)) + "</span></td>" +
        '<td class="num"><span class="' + cls + '">' + arrow(r.dir) + " " + esc(r.change) + "</span>" +
        (r.change_pct ? '<span class="when">' + esc(r.change_pct) + "</span>" : "") +
        '<span class="when">' + esc(r.per) + (word ? " " + word : "") + "</span></td></tr>";
    });
    return h + "</tbody></table>";
  }

  function list(items) {
    if (!items.length) return "";
    return '<ul class="mt-summary">' + items.map(function (c) { return "<li>" + esc(c.text) + "</li>"; }).join("") + "</ul>";
  }

  // グラフの期間。3ヶ月と1年は日ごとの1年ぶん(charts.nikkei)から、10年は週ごと(charts.nikkei_10y)から
  var SPANS = {
    "3m": { label: "3ヶ月", word: "3ヶ月" },
    "1y": { label: "1年", word: "1年" },
    "10y": { label: "10年", word: "10年" },
  };
  var spanOf = { nk: "1y", fx: "1y" }; // 選んでいる期間(「最新データを読み込む」のあとも同じにする)

  function pickSpan(charts, key, span) {
    if (span === "10y") return charts[key + "_10y"] || null;
    var c = charts[key];
    if (span !== "3m" || !c) return c;
    var last = c.dates[c.dates.length - 1].split("-").map(Number);
    var from = new Date(Date.UTC(last[0], last[1] - 4, last[2])).toISOString().slice(0, 10);
    var i0 = 0;
    while (i0 < c.dates.length - 2 && c.dates[i0] <= from) i0++;
    var out = {};
    Object.keys(c).forEach(function (k) { out[k] = Array.isArray(c[k]) ? c[k].slice(i0) : c[k]; });
    return out;
  }

  function spanButtons(id, charts, key) {
    return '<div class="mt-span" role="group" aria-label="グラフの期間" data-chart="' + id + '">' +
      Object.keys(SPANS).map(function (k) {
        if (k === "10y" && !charts[key + "_10y"]) return ""; // まだ10年ぶんのデータが無いとき
        return '<button type="button" data-span="' + k + '" aria-pressed="' + (spanOf[id] === k) + '">' +
          SPANS[k].label + "</button>";
      }).join("") + "</div>";
  }

  // 日経平均に重ねる「PER20倍・14倍なら日経平均はいくら」の点線
  function perExtras(c) {
    var out = [];
    if (c.per20) out.push({ values: c.per20, label: "PER20倍", cls: "per20" });
    if (c.per_avg) out.push({ values: c.per_avg, label: "PER1年平均(" + c.per_avg_x + "倍)", cls: "peravg", below: true });
    if (c.per14) out.push({ values: c.per14, label: "PER14倍", cls: "per14" });
    return out;
  }
  function perLegend(c) {
    if (!c.per20 && !c.per14 && !c.per_avg) return "";
    function item(key, cls, name, word) {
      var v = c[key];
      if (!v) return "";
      return '<li><span class="sw ' + cls + '"></span><b>' + name + " " +
        Math.round(v[v.length - 1]).toLocaleString("ja-JP") + "円</b> … " + word + "</li>";
    }
    return '<ul class="mt-legend">' +
      item("per20", "per20", "PER20倍", "これより上は割高の目安") +
      item("per_avg", "peravg", "PER1年平均(" + c.per_avg_x + "倍)", "この1年のふつう") +
      item("per14", "per14", "PER14倍", "これより下は割安の目安") +
      "</ul>";
  }

  function render(d) {
    var sub = { "3m": "3ヶ月", "1y": "1年", "10y": "10年(1週ごと)" };
    var stock = d.comments.filter(function (c) { return c.topic !== "usdjpy"; });
    var fx = d.comments.filter(function (c) { return c.topic === "usdjpy"; });
    var upd = d.generated_at.replace("T", " ").slice(0, 16);
    root.innerHTML =
      '<div class="mt-cover"><span class="mt-japan" aria-hidden="true">🗾</span>' +
      "<h2>今日の Japan</h2>" +
      '<p class="mt-date">' + esc(longDate(d.generated_at.slice(0, 10)) + " " + d.generated_at.slice(11, 16) + " 更新") + "</p>" +
      '<p class="mt-headline">' + esc(d.headline) + "</p></div>" +

      '<section class="mt-sec"><h3>今日の株式市場</h3>' +
      '<p class="mt-sub" id="mt-nk-sub"></p>' + spanButtons("nk", d.charts, "nikkei") +
      '<div class="mt-chart" id="mt-nk"></div>' +
      perLegend(d.charts.nikkei) +
      table(d.indicators) +
      "<h4 style=\"margin-top:.9rem;font-size:1rem\">まとめ</h4>" + list(stock) + "</section>" +

      '<section class="mt-sec"><h3>今日の為替(ドル円)</h3>' +
      '<p class="mt-sub" id="mt-fx-sub"></p>' + spanButtons("fx", d.charts, "usdjpy") +
      '<div class="mt-chart" id="mt-fx"></div>' +
      '<p class="mt-how">線が上にいくほど「円安」(1ドルを買うのに円がたくさんいる)、下にいくほど「円高」。</p>' +
      "<h4 style=\"margin-top:.9rem;font-size:1rem\">まとめ</h4>" + list(fx) + "</section>" +

      '<div class="mt-foot">' + esc(upd) + " に更新(平日 15:30 の取引終了のあとに自動で更新。上の「今すぐ更新」でも更新できます)。" + esc(d.note) +
      "<details><summary>データの出どころ</summary>" + d.sources.map(esc).join("<br>") + "</details></div>";

    var charts = {
      nk: { key: "nikkei", what: "日経平均株価", per: true, fmt: function (v) { return Math.round(v).toLocaleString("ja-JP") + "円"; } },
      fx: { key: "usdjpy", what: "1ドル=何円か", per: false, fmt: function (v) { return v.toFixed(2) + "円"; } },
    };
    function draw(id) {
      var o = charts[id], span = spanOf[id];
      var c = pickSpan(d.charts, o.key, span);
      if (!c) { span = spanOf[id] = "1y"; c = d.charts[o.key]; }
      document.getElementById("mt-" + id + "-sub").textContent = o.what + "の" + sub[span] + "の動き(右はしが今日)";
      lineChart(document.getElementById("mt-" + id), c, o.fmt, o.what, o.per ? perExtras(c) : [], span);
      root.querySelectorAll('.mt-span[data-chart="' + id + '"] button').forEach(function (b) {
        b.setAttribute("aria-pressed", String(b.getAttribute("data-span") === span));
      });
    }
    root.querySelectorAll(".mt-span").forEach(function (g) {
      g.addEventListener("click", function (ev) {
        var b = ev.target.closest("button[data-span]");
        if (!b) return;
        spanOf[g.getAttribute("data-chart")] = b.getAttribute("data-span");
        draw(g.getAttribute("data-chart"));
      });
    });
    draw("nk");
    draw("fx");
  }

  var current = null; // いま表示している summary.json の generated_at

  function load() {
    // GitHub Pages や途中のキャッシュに古いものが残らないよう、毎回ちがう URL で取りに行く
    return fetch(base + "data/summary.json?t=" + Date.now(), { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) { current = d.generated_at; render(d); return d; })
      .catch(function () {
        if (!current) {
          root.innerHTML = '<p class="mt-error">今日の株式市場のデータを読みこめませんでした。少したってから開き直してください。</p>';
        }
      });
  }

  // 「最新データを読み込む」
  var reloadBtn = document.getElementById("mt-reload");
  if (reloadBtn) {
    reloadBtn.addEventListener("click", function () {
      reloadBtn.disabled = true;
      load().then(function () { reloadBtn.disabled = false; });
    });
  }

  // 「今すぐ更新」: 更新依頼の Issue を作る画面を開く。所有者が作ると Actions がその時点の最新の数字で
  // まとめを作り直す(.github/workflows/request-market-today-update.yml)。トークンはページに置かない。
  // 押したあとはこのページで数十秒ごとに確かめ、新しいまとめができたら自動で入れかえる
  var refresh = document.getElementById("mt-refresh");
  if (refresh) {
    var q = new URLSearchParams({
      title: "今日の株式市場を更新",
      body: "今日の株式市場の「今すぐ更新」から作成。\n\nこのまま「Create」(または「Submit new issue」)を押すと、押した時点の最新の数字で2〜5分ほどでまとめを作り直します。",
    });
    refresh.href = "https://github.com/git-san-934/portal/issues/new?" + q.toString();
    refresh.addEventListener("click", function () {
      var note = document.getElementById("mt-note");
      var before = current, tries = 0;
      if (note) { note.textContent = "GitHub で「Create」を押してください。できあがるのを待っています…(このページは開いたままで)"; note.classList.add("busy"); }
      var timer = setInterval(function () {
        tries += 1;
        load().then(function () {
          if (current && current !== before) {
            clearInterval(timer);
            if (note) { note.textContent = "最新の数字に入れかえました(" + current.replace("T", " ").slice(0, 16) + ")"; note.classList.remove("busy"); }
          } else if (tries >= 30) { // 15分待ってもできなければあきらめる
            clearInterval(timer);
            if (note) { note.textContent = "まだできあがっていません。少したってから「最新データを読み込む」を押してください。"; note.classList.remove("busy"); }
          }
        });
      }, 30000);
    });
  }

  load();
})();
