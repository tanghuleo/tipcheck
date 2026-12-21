(function () {
  var $ = function (id) { return document.getElementById(id); };
  var form = $("tipform"), msg = $("msg"), tickerIn = $("ticker");
  var COMMON = ("A I AM AN AND ARE AS AT BE BUY BY CEO DD DM DO EOD ETF FOR FREE GO HOLD IF IN IPO IS IT ITS " +
    "LOL ME MY NEW NO NOT NOW OF OK ON OR OTC PM SEC SO TO UP US USA WE YOLO ATH IMO FOMO HODL MOON NYSE USD VIP DM TO").split(" ");
  var lastCheck = null, lastFields = [];
  var SHORT = { pump: "Pump pattern", warn: "Warning signs", clear: "No pump pattern" };
  if (window.TC_STATIC) {
    // Static pages can't read the address on the server, so the share sheet and
    // "I got a tip about X" links are read here.
    var q = new URLSearchParams(location.search);
    var shared = [q.get("title"), q.get("text"), q.get("url")].filter(Boolean).join(" ");
    if (shared && !msg.value) { msg.value = shared; }
    if (q.get("t") && !tickerIn.value) { tickerIn.value = q.get("t").toUpperCase().replace(/[^A-Z0-9.\-]/g, "").slice(0, 8); }
  }
  var autoFilled = !tickerIn.value;
  tickerIn.addEventListener("input", function () { autoFilled = false; });

  // The pasted message never leaves the browser. Tickers are guessed here, on the device.
  function guessTickers(text) {
    var out = [];
    var cash = text.match(/\$[A-Za-z][A-Za-z0-9]{0,4}\b/g) || [];
    cash.forEach(function (c) { out.push(c.slice(1).toUpperCase()); });
    var caps = text.match(/\b[A-Z][A-Z0-9]{1,4}\b/g) || [];
    caps.forEach(function (c) { if (COMMON.indexOf(c) < 0) out.push(c); });
    return out.filter(function (t, i) { return out.indexOf(t) === i; }).slice(0, 6);
  }

  function showFound() {
    var found = guessTickers(msg.value), box = $("found");
    box.innerHTML = "";
    if (!found.length) { box.hidden = true; return; }
    var lead = document.createElement("span");
    lead.className = "small muted";
    lead.textContent = "Tickers in the message:";
    box.appendChild(lead);
    found.forEach(function (t) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "secondary"; b.textContent = t;
      b.addEventListener("click", function () { tickerIn.value = t; autoFilled = false; });
      box.appendChild(b);
    });
    box.hidden = false;
    if (autoFilled) { tickerIn.value = found[0]; }
  }
  msg.addEventListener("input", showFound);
  if (msg.value) { showFound(); }

  function channel() {
    var c = form.querySelector("input[name=channel]:checked");
    return c ? c.value : "other";
  }
  function channelText(c) {
    var l = form.querySelector("input[name=channel][value=" + c + "]");
    return l ? l.parentElement.textContent.trim() : "another channel";
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var t = tickerIn.value.trim().toUpperCase().replace(/^\$/, "");
    if (!/^[A-Z0-9][A-Z0-9.\-]{0,7}$/.test(t)) { tickerIn.focus(); return; }
    var go = $("go");
    go.disabled = true; go.textContent = "Checking...";
    var counted = window.TC_STATIC
      ? Promise.resolve({ ticker: t, counted: false, tips_this_week: null })
      : fetch("/api/tip", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ticker: t, channel: channel() }) }).then(function (r) { return r.json(); });
    counted
      .then(function (tip) {
        return tcCheck(t).then(function (c) { return { tip: tip, check: c }; });
      })
      .then(function (res) { show(t, res.tip, res.check); })
      .catch(function () { alert("Couldn't reach the server. Check your connection and try again."); })
      .then(function () { go.disabled = false; go.textContent = "Check this tip"; });
  });

  function show(t, tip, c) {
    lastCheck = c;
    $("result").hidden = false;
    $("r-title").textContent = t + (c.company ? " (" + c.company + ")" : "");
    var box = $("r-verdict");
    box.className = "rating " + (c.level || "none");
    if (!c.known) {
      $("r-score").textContent = "\u2013";
      $("r-headline").textContent = "No price data for " + t;
      $("r-meter").hidden = true;
      $("r-meta").textContent = "Check the spelling. A stock you can't find on a normal brokerage is a warning sign.";
      $("r-reasons").innerHTML = "";
    } else {
      $("r-score").textContent = c.score;
      $("r-headline").textContent = SHORT[c.level] || c.headline;
      $("r-meter").hidden = false;
      $("r-pin").style.left = Math.max(0, Math.min(100, c.score)) + "%";
      $("r-meterbar").setAttribute("aria-label", "Score " + c.score + " of 100");
      $("r-meta").textContent = (c.as_of_text || c.as_of) + " close";
      var ul = $("r-reasons"); ul.innerHTML = "";
      (c.reasons || []).filter(function (r) { return r.indexOf("reported getting a tip") < 0; }).forEach(function (r) { var li = document.createElement("li"); li.textContent = r; ul.appendChild(li); });
    }
    var n = tip.tips_this_week || 0;
    $("r-tips").hidden = tip.tips_this_week === null;
    $("r-tips").innerHTML = n > 1
      ? "<strong>" + n + " people</strong> got this tip this week."
      : "First report of this tip this week.";
    $("r-link").href = "/stock/" + t;
    $("report").hidden = false;
    $("ic3").hidden = ["group_chat", "dm", "social_post", "ad"].indexOf(channel()) < 0;
    renderFields(buildFields(t, c, n));
    $("result").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  // Same order as the SEC's online tip form (sec.gov/tcr), so filing is copy, paste, next field.
  function buildFields(t, c, n) {
    var now = new Date();
    var long = now.toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });
    var mdy = now.toLocaleDateString("en-US", { year: "numeric", month: "2-digit", day: "2-digit" });
    var reasons = (c.reasons || []).filter(function (r) { return r.indexOf("reported getting a tip") < 0; });
    var d = [];
    d.push("On " + long + ", I received an unsolicited message urging me to buy " + t + ". It came through: " + channelText(channel()) + ".");
    if (msg.value.trim()) { d.push("The message said:\n\"" + msg.value.trim() + "\""); }
    d.push("Returns or deadlines they promised: [fill in]\nDid I buy? [yes or no; if yes, how much and through which broker]");
    if (c.known) {
      d.push("Trading in " + t + " as of " + (c.as_of_text || c.as_of) + ": closed at $" + Number(c.close).toFixed(c.close < 1 ? 4 : 2) + ".\n" +
        reasons.map(function (r) { return "- " + r; }).join("\n") +
        "\nSource: " + c.url + " (pattern score " + c.score + "/100; a warning sign, not a finding of fraud)");
    }
    if (n > 1) { d.push(n + " people reported receiving tips about " + t + " on that site in the past 7 days."); }
    return [
      { name: "Who you're reporting", val: "[Sender's name, phone number, username or group]" },
      { name: "Occurrence date", val: mdy },
      { name: "Nature of complaint", val: "Market manipulation (pump-and-dump)", hint: "Pick the option closest to this" },
      { name: "Issuer or security name", val: c.company || t },
      { name: "Ticker symbol", val: t },
      { name: "Describe the facts", val: d.join("\n\n") },
      { name: "Supporting materials", val: "Screenshots of the message and the sender's profile, taken " + long + "." },
      { name: "How you got this information", val: "I received the message directly through: " + channelText(channel()) + "." }
    ];
  }

  function copyText(text, btn) {
    var done = function () {
      var span = btn.querySelector("span"), old = span.textContent;
      span.textContent = "Copied";
      setTimeout(function () { span.textContent = old; }, 1500);
    };
    if (navigator.clipboard) { navigator.clipboard.writeText(text).then(done, function () {}); }
    else {
      var ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta);
      ta.select(); document.execCommand("copy"); ta.remove(); done();
    }
  }

  function renderFields(fields) {
    lastFields = fields;
    var ol = $("fields"), tpl = $("copy").querySelector("svg").outerHTML;
    ol.innerHTML = "";
    fields.forEach(function (f) {
      var li = document.createElement("li");
      var head = document.createElement("div"); head.className = "fhead";
      var name = document.createElement("span"); name.className = "fname"; name.textContent = f.name;
      head.appendChild(name);
      if (f.hint) { var h = document.createElement("span"); h.className = "small sub"; h.textContent = f.hint; head.appendChild(h); }
      var b = document.createElement("button"); b.type = "button"; b.className = "ghost sm";
      b.innerHTML = tpl + " <span>Copy</span>";
      b.addEventListener("click", function () { copyText(f.val, b); });
      head.appendChild(b);
      var v = document.createElement("div"); v.className = "fval"; v.textContent = f.val;
      li.appendChild(head); li.appendChild(v); ol.appendChild(li);
    });
  }

  $("copy").addEventListener("click", function () {
    copyText(lastFields.map(function (f) { return f.name + ":\n" + f.val; }).join("\n\n"), $("copy"));
  });

  function sendDecision(was, still) {
    if (!lastCheck) { return; }
    var amt = parseFloat(($("amount").value || "").replace(/[^0-9.]/g, ""));
    fetch("/api/decision", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticker: lastCheck.ticker, was_planning: was, still_planning: still,
        amount: isFinite(amt) ? amt : null }) });
    $("thanks").hidden = false;
  }
  document.querySelectorAll("[data-plan]").forEach(function (b) {
    b.addEventListener("click", function () {
      if (b.dataset.plan === "yes") { $("q2").hidden = false; $("q1").hidden = true; }
      else { $("q1").hidden = true; sendDecision(false, null); }
    });
  });
  document.querySelectorAll("[data-still]").forEach(function (b) {
    b.addEventListener("click", function () { $("q2").hidden = true; sendDecision(true, b.dataset.still === "yes"); });
  });

  if ($("credit")) $("credit").addEventListener("submit", function (e) {
    e.preventDefault();
    if (!lastCheck) { return; }
    var m = $("credit-msg");
    fetch("/api/credit", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticker: lastCheck.ticker, handle: $("handle").value }) })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        m.hidden = false;
        m.textContent = res.ok
          ? "Saved. If " + lastCheck.ticker + " later collapses or the SEC acts, its page will credit @" + $("handle").value.replace(/^@/, "") + "."
          : (res.j.detail || "That handle can't be used.");
      });
  });
})();
