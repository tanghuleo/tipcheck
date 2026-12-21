(function () {
  if (window.TC_STATIC && /[?&]bad=/.test(location.search)) {
    var bad = document.getElementById("badmsg"); if (bad) { bad.hidden = false; }
  }
  var note = document.getElementById("alerts-note");
  var m = /[?&]alerts=(on|off|missing)/.exec(location.search);
  if (note && m) {
    note.textContent = { on: "Alerts are on. You'll get an email when a stock you watch shows warning signs.",
      off: "You're unsubscribed. No more alert emails.",
      missing: "That link has expired. Sign up again below your watchlist." }[m[1]];
    note.hidden = false;
  }
  var list = JSON.parse(localStorage.getItem("watchlist") || "[]");
  var form = document.getElementById("alerts");
  if (form) {
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var msg = document.getElementById("alerts-msg");
      var btn = form.querySelector("button");
      btn.disabled = true;
      fetch(form.dataset.url + "/alerts/subscribe", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ email: document.getElementById("alerts-email").value,
          tickers: JSON.parse(localStorage.getItem("watchlist") || "[]") })
      }).then(function (r) { return r.json(); }).then(function (r) {
        msg.textContent = r.ok ? "Check your inbox and click the link to turn alerts on." : r.error;
      }).catch(function () {
        msg.textContent = "Couldn't reach the alert service. Try again later.";
      }).then(function () { btn.disabled = false; });
    });
  }
  if (!list.length) { return; }
  var body = document.getElementById("wl-body");
  document.getElementById("watchlist").hidden = false;
  list.forEach(function (t) {
    var tr = document.createElement("tr");
    tr.innerHTML = '<td><a class="ticker"></a></td><td class="v">Checking...</td><td class="num s"></td>';
    var a = tr.querySelector("a"); a.href = "/stock/" + t; a.textContent = t;
    body.appendChild(tr);
    tcCheck(t).then(function (c) {
      var v = tr.querySelector(".v");
      var chip = document.createElement("span");
      chip.className = "chip " + (c.known ? c.level : "none");
      chip.textContent = c.known ? c.headline : "No data";
      v.textContent = ""; v.appendChild(chip);
      tr.querySelector(".s").textContent = c.score == null ? "" : c.score;
    }).catch(function () { tr.querySelector(".v").textContent = "Offline"; });
  });
})();
