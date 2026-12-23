// TipChecker helper Worker: the Discord /check and /help commands and email alerts for watchlists.
//
// The website itself is static (GitHub Pages). This Worker only reads the site's public JSON
// (api/check/T.json, api/index.json, api/levels.json) and keeps one small table of email
// subscribers in Cloudflare D1. Setup: worker/README.md.
//
// Bindings and settings (wrangler.toml or the Cloudflare dashboard):
//   DB                  D1 database (schema.sql)
//   SITE_URL            https://tips.moneysenselab.com
//   WORKER_URL          this Worker's own address, used in email links
//   MAIL_FROM           "TipChecker <alerts@moneysenselab.com>"
//   DISCORD_APP_ID      Discord application ID (not secret)
//   DISCORD_PUBLIC_KEY  Discord application public key (not secret)
//   DISCORD_BOT_TOKEN   secret: only used to register the /check and /help commands
//   RESEND_API_KEY      secret: sends the emails
//   DAILY_EMAIL_CAP     optional, default 90 (Resend's free plan allows 100 a day)
//   DAILY_SIGNUP_CAP    optional, default 40: how many of those may be sign-up emails, so alerts always have room

const TICKER_RE = /^[A-Z0-9][A-Z0-9.\-]{0,7}$/;
const EMAIL_RE = /^[^\s@<>()",;:]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$/;
const MAX_TICKERS = 20;
const SIGNUPS_PER_VISITOR = 8; // sign-up emails one visitor can cause in a day
const RANK = { none: 0, clear: 0, warn: 1, pump: 2 };
const LEVEL_TEXT = {
  pump: "Shows a pump-like pattern",
  warn: "Some warning signs",
  clear: "No pump pattern found",
  none: "Not enough data",
};
const COLORS = { pump: 0xd42a1f, warn: 0xb85c00, clear: 0x12804a, none: 0x6b7280 };
const DISCLAIMER = "A warning sign, not proof of fraud. Not investment advice.";

export default {
  async fetch(req, env, ctx) {
    const url = new URL(req.url);
    try {
      if (url.pathname === "/discord" && req.method === "POST") return await discord(req, env);
      if (url.pathname === "/alerts/subscribe") return await subscribe(req, env);
      if (url.pathname === "/alerts/confirm") return await confirm(url, env);
      if (url.pathname === "/alerts/unsubscribe") return await unsubscribe(req, url, env);
      if (url.pathname === "/") return new Response("TipChecker helper. See " + site(env) + "\n");
      return new Response("Not found\n", { status: 404 });
    } catch (err) {
      console.error(err && err.stack || err);
      return json({ ok: false, error: "Something went wrong. Try again later." }, 500, cors(req, env));
    }
  },

  async scheduled(event, env, ctx) {
    if (isScanTime(event)) {
      ctx.waitUntil(startScan(env).then((r) => console.log("nightly scan:", JSON.stringify(r))));
      return;
    }
    ctx.waitUntil(Promise.allSettled([sendAlerts(env), registerCommands(env), forgetVisitors(env), forgetUnconfirmed(env)]));
  },
};

// ---- starting the nightly scan --------------------------------------------------------------
// GitHub's own schedule for the scan is sometimes late or skipped, so this Worker starts it too.
// These two times must match [triggers] in wrangler.toml (01:40 and 03:40 UTC, Tuesday to
// Saturday, which is Monday to Friday evening in the U.S.).
export const SCAN_CRONS = ["40 1 * * tue-sat", "40 3 * * tue-sat"];
// The other timers run on the hour, so the minute tells them apart even if Cloudflare
// reports the cron text in another form.
export function isScanTime(event) {
  if (SCAN_CRONS.includes(String(event.cron).toLowerCase())) return true;
  return event.scheduledTime != null && new Date(event.scheduledTime).getUTCMinutes() === 40;
}
const NIGHTLY = "https://api.github.com/repos/tanghuleo/tipcheck/actions/workflows/nightly.yml";
const RECENT_MS = 6 * 3600 * 1000;

// Starts the scan unless one is already running or one succeeded in the last 6 hours, so the
// same night isn't scanned twice. (The workflow also skips a day that's already in the ledger.)
// Needs GH_DISPATCH_TOKEN: a GitHub token limited to this repository with Actions read and write.
export async function startScan(env, now = Date.now()) {
  if (!env.GH_DISPATCH_TOKEN) return { started: false, reason: "no GitHub token set" };
  const headers = {
    authorization: `Bearer ${env.GH_DISPATCH_TOKEN}`, accept: "application/vnd.github+json",
    "x-github-api-version": "2022-11-28", "user-agent": "tipchecker-helper",
  };
  const list = await fetch(`${NIGHTLY}/runs?per_page=10`, { headers });
  if (!list.ok) return { started: false, reason: `GitHub answered ${list.status} when listing runs` };
  const runs = (await list.json()).workflow_runs || [];
  const busy = runs.find((r) => r.status !== "completed");
  if (busy) return { started: false, reason: `run ${busy.id} is ${busy.status}` };
  const done = runs.find((r) => r.conclusion === "success" && now - Date.parse(r.created_at) < RECENT_MS);
  if (done) return { started: false, reason: `run ${done.id} already scanned tonight` };
  const resp = await fetch(`${NIGHTLY}/dispatches`, {
    method: "POST", headers: { ...headers, "content-type": "application/json" }, body: JSON.stringify({ ref: "main" }),
  });
  return resp.status === 204 ? { started: true } : { started: false, reason: `GitHub answered ${resp.status}` };
}

// ---- shared ---------------------------------------------------------------------------------

function site(env) {
  return (env.SITE_URL || "https://tips.moneysenselab.com").replace(/\/$/, "");
}

function json(body, status = 200, headers = {}) {
  return new Response(JSON.stringify(body), {
    status, headers: { "content-type": "application/json; charset=utf-8", ...headers },
  });
}

export function cleanTicker(raw) {
  const t = String(raw || "").trim().toUpperCase().replace(/^\$/, "");
  return TICKER_RE.test(t) ? t : null;
}

async function getJSON(url, ttl = 600) {
  const resp = await fetch(url, { cf: { cacheTtl: ttl, cacheEverything: true } });
  if (!resp.ok) return null;
  return resp.json();
}

// What the site says about one stock, from its static files.
export async function lookup(env, ticker) {
  const base = site(env);
  const check = await getJSON(`${base}/api/check/${ticker}.json`);
  if (check && check.known) return check;
  const index = await getJSON(`${base}/api/index.json`);
  const row = index && index.stocks && index.stocks[ticker];
  if (row) {
    return {
      ticker, known: true, level: "clear", headline: index.clear_text || LEVEL_TEXT.clear,
      score: row[2], close: row[0], as_of_text: index.as_of_text, reasons: [],
      record: index.record, url: `${base}/stock/${ticker}`,
    };
  }
  return { ticker, known: false, level: "none", headline: "No data for this symbol", url: `${base}/stock/${ticker}` };
}

// ---- Discord --------------------------------------------------------------------------------

function hexBytes(hex) {
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.substr(i * 2, 2), 16);
  return out;
}

export async function verifyDiscord(publicKeyHex, signatureHex, timestamp, body) {
  if (!publicKeyHex || !signatureHex || !timestamp || !/^[0-9a-f]+$/i.test(signatureHex)) return false;
  try {
    const key = await crypto.subtle.importKey("raw", hexBytes(publicKeyHex), { name: "Ed25519" }, false, ["verify"]);
    return await crypto.subtle.verify("Ed25519", key, hexBytes(signatureHex), new TextEncoder().encode(timestamp + body));
  } catch {
    return false;
  }
}

async function discord(req, env) {
  const body = await req.text();
  const ok = await verifyDiscord(env.DISCORD_PUBLIC_KEY, req.headers.get("x-signature-ed25519"),
    req.headers.get("x-signature-timestamp"), body);
  if (!ok) return new Response("Bad signature", { status: 401 });
  const msg = JSON.parse(body);
  if (msg.type === 1) return json({ type: 1 }); // PING
  if (msg.type === 2 && msg.data && msg.data.name === "check") {
    const opt = (msg.data.options || []).find((o) => o.name === "ticker");
    return json({ type: 4, data: await checkReply(env, opt && opt.value) });
  }
  if (msg.type === 2 && msg.data && msg.data.name === "help") return json({ type: 4, data: helpReply(env) });
  return json({ type: 4, data: { content: "Unknown command.", flags: 64 } });
}

export async function checkReply(env, raw) {
  const t = cleanTicker(raw);
  if (!t) return { content: "Use a stock symbol with letters only, like `/check XYZ`.", flags: 64 };
  const c = await lookup(env, t);
  const level = c.known ? c.level : "none";
  const lines = [];
  if (c.known && c.score != null) lines.push(`Score ${c.score} of 100${c.as_of_text ? ` (as of ${c.as_of_text})` : ""}`);
  for (const r of (c.reasons || []).slice(0, 4)) lines.push(`• ${typeof r === "string" ? r : r.label || r.text || ""}`);
  if (c.known && level !== "clear" && c.record) lines.push("", c.record);
  if (!c.known) lines.push("TipChecker has no price data for this symbol. Check the spelling.");
  return {
    embeds: [{
      title: `${t}: ${c.known ? c.headline || LEVEL_TEXT[level] : "No data"}`,
      url: c.url || `${site(env)}/stock/${t}`,
      description: lines.join("\n").slice(0, 3900),
      color: COLORS[level] ?? COLORS.none,
      footer: { text: DISCLAIMER },
    }],
    allowed_mentions: { parse: [] },
  };
}

export function helpReply(env) {
  const base = site(env);
  return {
    embeds: [{
      title: "TipChecker: check a stock tip before you buy",
      url: base,
      description: [
        "**/check XYZ** shows whether a stock is moving like a pump-and-dump, with its score out of 100 and the reasons.",
        "",
        `• **${LEVEL_TEXT.pump}**: several strong warning signs at once.`,
        `• **${LEVEL_TEXT.warn}**: worth a closer look before buying.`,
        `• **${LEVEL_TEXT.clear}**: the latest scan found no pump pattern.`,
        "",
        "Each night TipChecker scans every U.S. stock and scores the ones that jumped, looking at the size of the move and volume, missing news, share sales and reverse splits.",
        `How it works: ${base}/method`,
      ].join("\n"),
      color: COLORS.clear,
      footer: { text: DISCLAIMER },
    }],
    flags: 64,
    allowed_mentions: { parse: [] },
  };
}

export const COMMANDS = [{
  name: "check",
  description: "Check if a stock is moving like a pump-and-dump",
  options: [{ type: 3, name: "ticker", description: "Stock symbol, like XYZ", required: true, max_length: 10 }],
  integration_types: [0, 1], // a server can add it, or a person can add it for themselves
  contexts: [0, 1, 2],       // servers, DMs with the bot, and group DMs
}, {
  name: "help",
  description: "How TipChecker works and what its levels mean",
  integration_types: [0, 1],
  contexts: [0, 1, 2],
}];

async function registerCommands(env) {
  if (!env.DISCORD_APP_ID || !env.DISCORD_BOT_TOKEN) return { ok: false, error: "Discord isn't set up yet" };
  const resp = await fetch(`https://discord.com/api/v10/applications/${env.DISCORD_APP_ID}/commands`, {
    method: "PUT",
    headers: { authorization: `Bot ${env.DISCORD_BOT_TOKEN}`, "content-type": "application/json" },
    body: JSON.stringify(COMMANDS),
  });
  return { ok: resp.ok, status: resp.status };
}

// ---- email alerts ---------------------------------------------------------------------------

function cors(req, env) {
  const origin = req.headers.get("origin");
  return origin === site(env) ? {
    "access-control-allow-origin": origin, "access-control-allow-methods": "POST, OPTIONS",
    "access-control-allow-headers": "content-type", vary: "origin",
  } : {};
}

function token() {
  const b = crypto.getRandomValues(new Uint8Array(24));
  return btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function today() {
  return new Date().toISOString().slice(0, 10);
}

// The sends table counts by key: "2026-12-22" is every email that day, "signup:2026-12-22" the sign-up emails,
// and "signup:2026-12-22:<code>" one visitor's.
async function countFor(env, key) {
  const row = await env.DB.prepare("SELECT count FROM sends WHERE day = ?").bind(key).first();
  return row ? row.count : 0;
}

async function addTo(env, key, n) {
  await env.DB.prepare("INSERT INTO sends (day, count) VALUES (?, ?) ON CONFLICT(day) DO UPDATE SET count = count + ?")
    .bind(key, n, n).run();
}

async function emailsLeftToday(env) {
  return Number(env.DAILY_EMAIL_CAP || 90) - await countFor(env, today());
}

// A code for this visitor that changes every day and can't be turned back into their address. IPv6 visitors hold a
// whole /64 block, so only its first half counts. The codes are removed by the next day's scheduled run.
async function visitorCode(req, env) {
  const ip = req.headers.get("cf-connecting-ip") || "unknown";
  const who = ip.includes(":") ? ip.split(":").slice(0, 4).join(":") : ip;
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(env.RESEND_API_KEY || "none"),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`${today()} ${who}`)));
  return [...mac.slice(0, 10)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function forgetVisitors(env) {
  await env.DB.prepare("DELETE FROM sends WHERE day LIKE 'signup:%:%' AND day NOT LIKE ?").bind(`signup:${today()}:%`).run();
}

// Addresses nobody confirmed are deleted 7 days after the last confirmation email, as the site's privacy page says.
export async function forgetUnconfirmed(env, now = Date.now()) {
  const cutoff = new Date(now - 7 * 24 * 60 * 60 * 1000).toISOString();
  await env.DB.prepare("DELETE FROM subscribers WHERE confirmed = 0 AND COALESCE(confirm_sent_at, created_at) < ?").bind(cutoff).run();
}

export function parseSubscribe(body) {
  const email = String(body && body.email || "").trim().toLowerCase();
  if (!EMAIL_RE.test(email) || email.length > 200) return { error: "Enter a valid email address." };
  const list = Array.isArray(body.tickers) ? body.tickers : [];
  const tickers = [...new Set(list.map(cleanTicker).filter(Boolean))];
  if (!tickers.length) return { error: "Add at least one stock to your watchlist first." };
  if (tickers.length > MAX_TICKERS) return { error: `Alerts cover up to ${MAX_TICKERS} stocks.` };
  return { email, tickers };
}

async function subscribe(req, env) {
  const h = cors(req, env);
  if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: h });
  if (req.method !== "POST") return json({ ok: false, error: "Use POST" }, 405, h);
  if (!h["access-control-allow-origin"]) return json({ ok: false, error: "Sign up on the TipChecker site." }, 403);
  let body;
  try { body = await req.json(); } catch { return json({ ok: false, error: "Bad request" }, 400, h); }
  const p = parseSubscribe(body);
  if (p.error) return json({ ok: false, error: p.error }, 400, h);

  const now = new Date().toISOString();
  const row = await env.DB.prepare("SELECT token, confirm_sent_at FROM subscribers WHERE email = ?").bind(p.email).first();
  // One confirmation email per address every 10 minutes, so the form can't be used to flood someone.
  if (row && row.confirm_sent_at && Date.now() - Date.parse(row.confirm_sent_at) < 10 * 60 * 1000) {
    return json({ ok: true }, 200, h);
  }
  const visitorKey = `signup:${today()}:${await visitorCode(req, env)}`;
  if (await countFor(env, visitorKey) >= SIGNUPS_PER_VISITOR) {
    return json({ ok: false, error: "Too many sign-ups from your network today. Please try again tomorrow." }, 429, h);
  }
  if (await emailsLeftToday(env) <= 0 || await countFor(env, `signup:${today()}`) >= Number(env.DAILY_SIGNUP_CAP || 40)) {
    return json({ ok: false, error: "Too many sign-ups today. Please try again tomorrow." }, 503, h);
  }
  // Counted before sending, so several requests at once can't slip past the limits.
  await addTo(env, visitorKey, 1);
  await addTo(env, `signup:${today()}`, 1);
  const tok = row ? row.token : token();
  if (row) {
    await env.DB.prepare("UPDATE subscribers SET pending_tickers = ?, confirm_sent_at = ? WHERE email = ?")
      .bind(JSON.stringify(p.tickers), now, p.email).run();
  } else {
    await env.DB.prepare("INSERT INTO subscribers (email, tickers, pending_tickers, token, confirmed, created_at, confirm_sent_at) VALUES (?, '[]', ?, ?, 0, ?, ?)")
      .bind(p.email, JSON.stringify(p.tickers), tok, now, now).run();
  }
  const link = `${workerUrl(req, env)}/alerts/confirm?t=${tok}`;
  const sent = await sendEmails(env, [confirmEmail(env, p.email, p.tickers, link, unsubLink(req, env, tok))]);
  if (!sent) return json({ ok: false, error: "We couldn't send the email. Please try again later." }, 502, h);
  return json({ ok: true }, 200, h);
}

function workerUrl(req, env) {
  return (env.WORKER_URL || new URL(req.url).origin).replace(/\/$/, "");
}

function unsubLink(req, env, tok) {
  return `${workerUrl(req, env)}/alerts/unsubscribe?t=${tok}`;
}

async function confirm(url, env) {
  const tok = url.searchParams.get("t") || "";
  const row = await env.DB.prepare("SELECT email, tickers, pending_tickers FROM subscribers WHERE token = ?").bind(tok).first();
  if (!row) return Response.redirect(`${site(env)}/?alerts=missing`, 303);
  const tickers = row.pending_tickers || row.tickers;
  // Start from today's levels, so the first email is about a change after signing up.
  const levels = await currentLevels(env);
  const last = {};
  for (const t of JSON.parse(tickers)) last[t] = levels ? levelOf(levels, t) : "clear";
  await env.DB.prepare("UPDATE subscribers SET tickers = ?, pending_tickers = NULL, confirmed = 1, last_levels = ? WHERE token = ?")
    .bind(tickers, JSON.stringify(last), tok).run();
  return Response.redirect(`${site(env)}/?alerts=on`, 303);
}

async function unsubscribe(req, url, env) {
  const tok = url.searchParams.get("t") || "";
  await env.DB.prepare("DELETE FROM subscribers WHERE token = ?").bind(tok).run();
  if (req.method === "POST") return new Response("Unsubscribed\n"); // one-click unsubscribe from the mail app
  return Response.redirect(`${site(env)}/?alerts=off`, 303);
}

async function currentLevels(env) {
  return getJSON(`${site(env)}/api/levels.json`, 300);
}

export function levelOf(levels, t) {
  const row = levels && levels.levels && levels.levels[t];
  return row ? row[0] : "clear";
}

// Which watched stocks got worse since the last email. Only rises to "warn" or "pump" count:
// people asked to hear about warning signs, not every small change.
export function changesFor(sub, levels) {
  const last = JSON.parse(sub.last_levels || "{}");
  const next = {};
  const changes = [];
  for (const t of JSON.parse(sub.tickers || "[]")) {
    const cur = levelOf(levels, t);
    next[t] = cur;
    const prev = last[t] || "clear";
    if (RANK[cur] > RANK[prev] && RANK[cur] >= RANK.warn) {
      const row = levels.levels[t];
      changes.push({ ticker: t, level: cur, score: row[1], headline: row[2] || LEVEL_TEXT[cur] });
    }
  }
  return { changes, next };
}

export async function sendAlerts(env) {
  const levels = await currentLevels(env);
  if (!levels || !levels.as_of) return { sent: 0, reason: "no levels file" };
  const meta = await env.DB.prepare("SELECT value FROM meta WHERE key = 'alerts_as_of'").first();
  if (meta && meta.value >= levels.as_of) return { sent: 0, reason: "already done for " + levels.as_of };

  const subs = (await env.DB.prepare("SELECT email, tickers, token, last_levels FROM subscribers WHERE confirmed = 1").all()).results || [];
  const base = env.WORKER_URL || "";
  const left = await emailsLeftToday(env);
  const mails = [];
  const updates = [];
  let skipped = 0;
  for (const s of subs) {
    const { changes, next } = changesFor(s, levels);
    // Over the day's limit: leave this person's last levels as they were, so a later run still tells them.
    if (changes.length && mails.length >= left) { skipped++; continue; }
    updates.push(env.DB.prepare("UPDATE subscribers SET last_levels = ? WHERE email = ?").bind(JSON.stringify(next), s.email));
    if (changes.length) mails.push(alertEmail(env, s.email, changes, levels, `${base}/alerts/unsubscribe?t=${s.token}`));
  }
  if (mails.length && !(await sendEmails(env, mails))) return { sent: 0, reason: "email service failed" };
  if (updates.length) await env.DB.batch(updates);
  if (!skipped) {
    await env.DB.prepare("INSERT INTO meta (key, value) VALUES ('alerts_as_of', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value")
      .bind(levels.as_of).run();
  }
  return { sent: mails.length, skipped_over_cap: skipped };
}

// ---- email content and sending ----------------------------------------------------------------

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function frame(inner, unsub) {
  return `<div style="font:15px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;color:#111;max-width:560px">${inner}
<p style="color:#666;font-size:13px;margin-top:24px">${DISCLAIMER}<br>
<a href="${esc(unsub)}" style="color:#666">Stop these emails</a></p></div>`;
}

export function confirmEmail(env, to, tickers, link, unsub) {
  const list = tickers.join(", ");
  return {
    from: env.MAIL_FROM, to: [to], subject: "Confirm your TipChecker alerts",
    html: frame(`<p>Someone (hopefully you) asked TipChecker to email this address when these stocks show warning signs: <b>${esc(list)}</b>.</p>
<p><a href="${esc(link)}" style="background:#1463ff;color:#fff;padding:10px 16px;border-radius:8px;text-decoration:none;display:inline-block">Turn on alerts</a></p>
<p>If this wasn't you, ignore this email and nothing will be sent.</p>`, unsub),
    text: `Turn on TipChecker alerts for ${list}: ${link}\n\nIf this wasn't you, ignore this email.\n\n${DISCLAIMER}\nStop these emails: ${unsub}`,
    headers: { "List-Unsubscribe": `<${unsub}>`, "List-Unsubscribe-Post": "List-Unsubscribe=One-Click" },
  };
}

export function alertEmail(env, to, changes, levels, unsub) {
  const base = site(env);
  const subject = changes.length === 1
    ? `${changes[0].ticker}: ${changes[0].headline.toLowerCase()}`
    : `${changes.length} of your stocks show warning signs`;
  const rows = changes.map((c) => `<li><a href="${base}/stock/${c.ticker}"><b>${esc(c.ticker)}</b></a>: ${esc(c.headline)} (score ${c.score})</li>`).join("");
  const text = changes.map((c) => `${c.ticker}: ${c.headline} (score ${c.score}) ${base}/stock/${c.ticker}`).join("\n");
  return {
    from: env.MAIL_FROM, to: [to], subject,
    html: frame(`<p>From TipChecker's scan of ${esc(levels.as_of_text || levels.as_of)}:</p><ul>${rows}</ul>
<p>Open a stock to see the evidence and the tool's track record before you buy or sell.</p>`, unsub),
    text: `From TipChecker's scan of ${levels.as_of_text || levels.as_of}:\n${text}\n\n${DISCLAIMER}\nStop these emails: ${unsub}`,
    headers: { "List-Unsubscribe": `<${unsub}>`, "List-Unsubscribe-Post": "List-Unsubscribe=One-Click" },
  };
}

async function sendEmails(env, mails) {
  if (!env.RESEND_API_KEY || !mails.length) return false;
  for (let i = 0; i < mails.length; i += 100) {
    const chunk = mails.slice(i, i + 100);
    const resp = await fetch("https://api.resend.com/emails/batch", {
      method: "POST",
      headers: { authorization: `Bearer ${env.RESEND_API_KEY}`, "content-type": "application/json" },
      body: JSON.stringify(chunk),
    });
    if (!resp.ok) {
      console.error("resend", resp.status, await resp.text());
      return false;
    }
    await addTo(env, today(), chunk.length);
  }
  return true;
}
