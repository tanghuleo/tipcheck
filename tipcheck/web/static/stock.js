(function () {
  var note = document.getElementById("share-note");
  function say(text) { note.textContent = text; note.hidden = false; }

  var share = document.getElementById("share");
  if (share) {
    share.addEventListener("click", function () {
      var url = share.dataset.url, title = share.dataset.title;
      if (navigator.share) {
        navigator.share({ title: title, text: title, url: url }).catch(function () {});
      } else if (navigator.clipboard) {
        navigator.clipboard.writeText(title + " " + url).then(function () {
          say("Link copied. Paste it in the chat.");
        });
      } else {
        say(url);
      }
    });
  }

  var watch = document.getElementById("watch");
  if (watch) {
    var t = watch.dataset.ticker;
    var list = JSON.parse(localStorage.getItem("watchlist") || "[]");
    function label() { watch.querySelector("span").textContent = list.indexOf(t) >= 0 ? "Watching" : "Watch"; }
    label();
    watch.addEventListener("click", function () {
      var i = list.indexOf(t);
      if (i >= 0) { list.splice(i, 1); } else { list.push(t); }
      localStorage.setItem("watchlist", JSON.stringify(list));
      label();
      say(i >= 0 ? "Removed from your watchlist." : "Added. Your watchlist is on the home page.");
    });
  }
})();
