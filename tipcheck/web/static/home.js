(function () {
  if (window.TC_STATIC && /[?&]bad=/.test(location.search)) {
    var bad = document.getElementById("badmsg"); if (bad) { bad.hidden = false; }
  }
  var list = JSON.parse(localStorage.getItem("watchlist") || "[]");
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
