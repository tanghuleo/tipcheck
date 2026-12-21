// Looks up a ticker's verdict. On the live server this asks /api/check/<T>. On the static
// site (GitHub Pages) each checked stock has /api/check/<T>.json, and every other stock with
// prices is in /api/index.json, which only lists stocks that showed no warning signs.
(function () {
  var index = null;
  function loadIndex() {
    if (!index) { index = fetch("/api/index.json").then(function (r) { return r.json(); }); }
    return index;
  }
  window.tcIndex = loadIndex;
  window.tcCheck = function (t) {
    t = String(t || "").toUpperCase();
    if (!window.TC_STATIC) {
      return fetch("/api/check/" + encodeURIComponent(t)).then(function (r) { return r.json(); });
    }
    return fetch("/api/check/" + encodeURIComponent(t) + ".json").then(function (r) {
      if (r.ok) { return r.json(); }
      return loadIndex().then(function (idx) {
        var e = idx.stocks[t];
        if (!e) { return { ticker: t, known: false }; }
        return {
          ticker: t, known: true, level: "clear", headline: idx.clear_text, score: e[2],
          as_of: idx.as_of, as_of_text: idx.as_of_text, close: e[0], day_change: e[1],
          reasons: [], news_explains: false, tips_this_week: 0, company: null,
          url: idx.site_url + "/stock/" + t, record: idx.record, detector_version: idx.detector_version
        };
      });
    });
  };
})();
