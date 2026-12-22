// Shows TradingView's free chart in every element with data-tv="EXCHANGE:TICKER".
// The prices come from TradingView (about 15 minutes delayed), not from this site.
(function () {
  window.tcChart = function (box, sym) {
    var t = sym.split(":")[1];
    box.innerHTML = '<div class="tradingview-widget-container"><div class="tradingview-widget-container__widget"></div>' +
      '<div class="tradingview-widget-copyright"><a rel="noopener nofollow" target="_blank"></a></div></div>';
    var a = box.querySelector("a");
    a.href = "https://www.tradingview.com/" + (/^[A-Z.]+$/.test(t) ? "symbols/" + sym.replace(":", "-") + "/" : "");
    a.textContent = t + " chart by TradingView";
    var s = document.createElement("script");
    s.src = "https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js";
    s.async = true;
    s.text = JSON.stringify({
      autosize: true, symbol: sym, interval: "D", timezone: "America/New_York", theme: "light", style: "3",
      locale: "en", hide_top_toolbar: true, hide_side_toolbar: true, hide_legend: false, hide_volume: false,
      allow_symbol_change: false, save_image: false, calendar: false, details: false, withdateranges: false,
      backgroundColor: "#ffffff", gridColor: "rgba(227,230,234,.6)", support_host: "https://www.tradingview.com"
    });
    box.firstChild.appendChild(s);
  };
  document.querySelectorAll("[data-tv]").forEach(function (el) { window.tcChart(el, el.dataset.tv); });
})();
