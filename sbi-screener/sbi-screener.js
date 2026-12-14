/*
 * SBIスクリーナーの共通データを読むための小さな部品。
 * git-san-934.github.io のどのアプリ(portal 以外のリポジトリでも)からも、次の1行で使えます。
 *
 *   <script src="https://git-san-934.github.io/portal/sbi-screener/sbi-screener.js"></script>
 *
 *   const sbi = await SbiScreener.load();          // いちばん新しい日
 *   const sbi = await SbiScreener.load("2026-12-14"); // 日付を指定
 *   sbi.asOf          // "2026-12-14"(データの日付)
 *   sbi.rows          // [{code:"1301", name:"極洋", market:"東P", price:4635, per:8.05, ...}, ...]
 *   sbi.get("7203")   // 銘柄コードで1銘柄(無ければ null)
 *   sbi.fields        // {per:"PER(倍)", ...} 項目の日本語名
 *   await SbiScreener.dates() // 保存されている日付の一覧(古い順)
 *
 * 値が取れなかった項目は null です。
 */
(function () {
  var here = document.currentScript && document.currentScript.src;
  var BASE = here
    ? new URL("data/", here).href
    : "https://git-san-934.github.io/portal/sbi-screener/data/";
  var cache = {};

  function getJSON(name) {
    // 毎日差し替わるので、ブラウザのキャッシュに古いものが残らないようにする
    return fetch(BASE + name, { cache: "no-cache" }).then(function (r) {
      if (!r.ok) throw new Error("SBIスクリーナーのデータを読めませんでした(" + r.status + ")");
      return r.json();
    });
  }

  function expand(doc) {
    var cols = doc.cols;
    var rows = doc.rows.map(function (a) {
      var o = {};
      for (var i = 0; i < cols.length; i++) o[cols[i]] = a[i] === undefined ? null : a[i];
      return o;
    });
    var byCode = new Map();
    rows.forEach(function (r) { byCode.set(String(r.code), r); });
    return {
      asOf: doc.as_of,
      uploadedAt: doc.uploaded_at,
      source: doc.source,
      count: doc.count,
      fields: doc.fields,
      cols: cols,
      rows: rows,
      byCode: byCode,
      get: function (code) { return byCode.get(String(code).trim().toUpperCase()) || null; },
    };
  }

  window.SbiScreener = {
    base: BASE,
    load: function (date) {
      var name = date ? "history/" + date + ".json" : "latest.json";
      if (!cache[name]) {
        cache[name] = getJSON(name).then(expand).catch(function (e) { delete cache[name]; throw e; });
      }
      return cache[name];
    },
    dates: function () {
      return getJSON("index.json").then(function (d) { return d.dates; });
    },
  };
})();
