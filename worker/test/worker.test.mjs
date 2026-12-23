// Run: node --test worker/test/worker.test.mjs   (Node 22.13 or later, for node:sqlite)
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import worker, { COMMANDS, changesFor, checkReply, cleanTicker, helpReply, parseSubscribe, verifyDiscord, sendAlerts, forgetVisitors, forgetUnconfirmed, startScan, SCAN_CRONS, isScanTime } from "../src/index.js";

// A tiny stand-in for Cloudflare D1 on top of Node's built-in SQLite.
function fakeD1() {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(new URL("../schema.sql", import.meta.url), "utf8"));
  const stmt = (sql, args = []) => ({
    bind: (...a) => stmt(sql, a),
    first: async () => db.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: db.prepare(sql).all(...args) }),
    run: async () => db.prepare(sql).run(...args),
  });
  return { prepare: (sql) => stmt(sql), batch: async (list) => Promise.all(list.map((s) => s.run())), raw: db };
}

const SITE = "https://tips.example";
const files = {
  "/api/check/PUMP.json": { ticker: "PUMP", known: true, level: "pump", headline: "Shows a pump-like pattern", score: 82,
    as_of_text: "Dec 18, 2026", reasons: ["Up 140% in 3 days", "Volume 30x normal"], record: "Flags fell a median 31%.", url: `${SITE}/stock/PUMP` },
  "/api/index.json": { as_of: "2026-12-18", as_of_text: "Dec 18, 2026", clear_text: "No pump pattern found", stocks: { AAPL: [250, 0.01, 0] } },
  "/api/levels.json": { as_of: "2026-12-18", as_of_text: "Dec 18, 2026", levels: { PUMP: ["pump", 82, "Shows a pump-like pattern"] } },
};
let sent = [];
globalThis.fetch = async (url, init = {}) => {
  const u = new URL(url);
  if (u.hostname === "api.resend.com") {
    sent.push(...JSON.parse(init.body));
    return new Response("{}", { status: 200 });
  }
  if (u.hostname === "discord.com") return new Response("[]", { status: 200 });
  if (u.hostname === "api.github.com") return github(u, init);
  const body = files[u.pathname];
  return body ? new Response(JSON.stringify(body), { status: 200 }) : new Response("nope", { status: 404 });
};

const env = () => ({
  DB: fakeD1(), SITE_URL: SITE, WORKER_URL: "https://w.example", MAIL_FROM: "TipChecker <a@example.com>",
  RESEND_API_KEY: "test", DAILY_EMAIL_CAP: "5",
});

test("tickers and emails are cleaned", () => {
  assert.equal(cleanTicker(" $abc "), "ABC");
  assert.equal(cleanTicker("<script>"), null);
  assert.deepEqual(parseSubscribe({ email: "A@B.co", tickers: ["x", "x", "$y"] }), { email: "a@b.co", tickers: ["X", "Y"] });
  assert.ok(parseSubscribe({ email: "nope", tickers: ["X"] }).error);
  assert.ok(parseSubscribe({ email: "a@b.co", tickers: [] }).error);
});

test("Discord replies use the site's files", async () => {
  const e = env();
  const pump = await checkReply(e, "pump");
  assert.match(pump.embeds[0].title, /^PUMP: Shows a pump-like pattern/);
  assert.match(pump.embeds[0].description, /Volume 30x normal/);
  const clear = await checkReply(e, "AAPL");
  assert.match(clear.embeds[0].title, /No pump pattern found/);
  const none = await checkReply(e, "ZZZZ");
  assert.match(none.embeds[0].title, /No data/);
  assert.equal((await checkReply(e, "bad!")).flags, 64);
});

test("Discord /help is private and explains the levels", () => {
  assert.deepEqual(COMMANDS.map((c) => c.name), ["check", "help"]);
  const h = helpReply(env());
  assert.equal(h.flags, 64);
  assert.match(h.embeds[0].description, /\/check XYZ/);
  assert.match(h.embeds[0].description, /Some warning signs/);
  assert.match(h.embeds[0].description, /\/method/);
});

test("Discord signatures are checked", async () => {
  const kp = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
  const pub = Buffer.from(await crypto.subtle.exportKey("raw", kp.publicKey)).toString("hex");
  const sig = Buffer.from(await crypto.subtle.sign("Ed25519", kp.privateKey, new TextEncoder().encode("123{}"))).toString("hex");
  assert.equal(await verifyDiscord(pub, sig, "123", "{}"), true);
  assert.equal(await verifyDiscord(pub, sig, "124", "{}"), false);
  const e = { ...env(), DISCORD_PUBLIC_KEY: pub };
  const ping = await worker.fetch(new Request("https://w.example/discord", {
    method: "POST", body: "{}", headers: { "x-signature-ed25519": sig, "x-signature-timestamp": "124" } }), e, {});
  assert.equal(ping.status, 401);
});

test("sign up, confirm, alert once, unsubscribe", async () => {
  sent = [];
  const e = env();
  const post = (body, origin = SITE) => worker.fetch(new Request("https://w.example/alerts/subscribe", {
    method: "POST", body: JSON.stringify(body), headers: { origin, "content-type": "application/json" } }), e, {});
  assert.equal((await post({ email: "kid@example.com", tickers: ["PUMP"] }, "https://evil.example")).status, 403);
  const r = await post({ email: "kid@example.com", tickers: ["CALM", "LATER"] });
  assert.equal(r.status, 200);
  assert.equal(sent.length, 1);
  assert.match(sent[0].subject, /Confirm/);
  // a second request within 10 minutes sends nothing more
  await post({ email: "kid@example.com", tickers: ["CALM"] });
  assert.equal(sent.length, 1);
  // not confirmed yet: no alerts
  assert.equal((await sendAlerts(e)).sent, 0);
  e.DB.raw.exec("DELETE FROM meta");

  const tok = sent[0].text.match(/t=([\w-]+)/)[1];
  const c = await worker.fetch(new Request(`https://w.example/alerts/confirm?t=${tok}`), e, {});
  assert.equal(c.status, 303);
  assert.equal(c.headers.get("location"), `${SITE}/?alerts=on`);

  // LATER is clear today; tomorrow it shows a pump pattern
  files["/api/levels.json"] = { as_of: "2026-12-21", as_of_text: "Dec 21, 2026",
    levels: { LATER: ["pump", 77, "Shows a pump-like pattern"], PUMP: ["pump", 82, "x"] } };
  assert.equal((await sendAlerts(e)).sent, 1);
  assert.match(sent.at(-1).subject, /^LATER: shows a pump-like pattern/);
  assert.match(sent.at(-1).html, /stock\/LATER/);
  // the same scan never emails twice
  assert.equal((await sendAlerts(e)).sent, 0);

  const u = await worker.fetch(new Request(`https://w.example/alerts/unsubscribe?t=${tok}`), e, {});
  assert.equal(u.status, 303);
  assert.equal(e.DB.raw.prepare("SELECT COUNT(*) n FROM subscribers").get().n, 0);
});

test("only rises to warn or pump are news", () => {
  const levels = { levels: { A: ["warn", 40, "w"], B: ["pump", 70, "p"] } };
  const { changes, next } = changesFor({ tickers: '["A","B","C"]', last_levels: '{"A":"pump","B":"warn"}' }, levels);
  assert.deepEqual(changes.map((c) => c.ticker), ["B"]);
  assert.deepEqual(next, { A: "warn", B: "pump", C: "clear" });
});

test("the daily email cap holds", async () => {
  sent = [];
  const e = env();
  e.DAILY_EMAIL_CAP = "1";
  const post = (email) => worker.fetch(new Request("https://w.example/alerts/subscribe", {
    method: "POST", body: JSON.stringify({ email, tickers: ["X"] }), headers: { origin: SITE } }), e, {});
  assert.equal((await post("a@example.com")).status, 200);
  assert.equal((await post("b@example.com")).status, 503);
  assert.equal(sent.length, 1);
});

test("one visitor can't use up the day's emails", async () => {
  sent = [];
  const e = { ...env(), DAILY_EMAIL_CAP: "90" };
  const post = (email, ip) => worker.fetch(new Request("https://w.example/alerts/subscribe", {
    method: "POST", body: JSON.stringify({ email, tickers: ["X"] }), headers: { origin: SITE, "cf-connecting-ip": ip } }), e, {});
  const from = async (ip, n, tag) => { const out = []; for (let i = 0; i < n; i++) out.push((await post(`${tag}${i}@example.com`, ip)).status); return out; };
  const one = await from("192.0.2.1", 12, "a");
  assert.equal(one.filter((s) => s === 200).length, 8);
  assert.equal(one.at(-1), 429);
  // the same IPv6 network counts as one visitor
  await from("2001:db8:1:2:aaaa::1", 8, "b");
  assert.equal((await post("b9@example.com", "2001:db8:1:2:bbbb::2")).status, 429);
  // many visitors together stop at 40, which leaves the rest of the day's emails for alerts
  for (let i = 10; i < 20; i++) await from(`192.0.2.${i}`, 4, `c${i}-`);
  assert.equal(sent.length, 40);
  assert.equal((await post("late@example.com", "192.0.2.99")).status, 503);
  // no address is stored, and yesterday's codes are cleared
  const keys = e.DB.raw.prepare("SELECT day FROM sends").all().map((r) => r.day);
  assert.ok(!keys.some((k) => /192\.0|2001/.test(k)));
  e.DB.raw.exec("INSERT INTO sends VALUES ('signup:2020-01-01:abc', 3), ('2020-01-01', 5)");
  await forgetVisitors(e);
  const after = e.DB.raw.prepare("SELECT day FROM sends").all().map((r) => r.day);
  assert.ok(!after.includes("signup:2020-01-01:abc") && after.includes("2020-01-01") && after.length === keys.length + 1);
});

test("addresses nobody confirmed are deleted after 7 days", async () => {
  const e = env();
  const now = Date.parse("2026-12-22T12:00:00Z");
  const add = (email, confirmed, created, asked) => e.DB.raw.prepare(
    "INSERT INTO subscribers (email, tickers, token, confirmed, created_at, confirm_sent_at) VALUES (?, '[]', ?, ?, ?, ?)").run(email, email, confirmed, created, asked);
  add("old@example.com", 0, "2026-12-15T11:59:00.000Z", "2026-12-15T11:59:00.000Z");
  add("no-send-date@example.com", 0, "2026-12-01T00:00:00.000Z", null);
  add("recent@example.com", 0, "2026-12-15T12:01:00.000Z", "2026-12-15T12:01:00.000Z");
  add("asked-again@example.com", 0, "2026-12-01T00:00:00.000Z", "2026-12-20T00:00:00.000Z");
  add("confirmed@example.com", 1, "2026-01-01T00:00:00.000Z", "2026-01-01T00:00:00.000Z");
  await forgetUnconfirmed(e, now);
  assert.deepEqual(e.DB.raw.prepare("SELECT email FROM subscribers ORDER BY email").all().map((r) => r.email),
    ["asked-again@example.com", "confirmed@example.com", "recent@example.com"]);
});

test("an alert over the daily cap is sent later, not lost", async () => {
  sent = [];
  const e = { ...env(), DAILY_EMAIL_CAP: "1" };
  files["/api/levels.json"] = { as_of: "2026-12-22", as_of_text: "Dec 22, 2026", levels: { Z: ["pump", 80, "Shows a pump-like pattern"] } };
  const add = (email) => e.DB.raw.prepare("INSERT INTO subscribers (email, tickers, token, confirmed, created_at) VALUES (?, '[\"Z\"]', ?, 1, '2026-12-01')").run(email, email);
  add("a@example.com"); add("b@example.com");
  assert.deepEqual(await sendAlerts(e), { sent: 1, skipped_over_cap: 1 });
  e.DB.raw.exec("DELETE FROM sends"); // the next day
  assert.deepEqual(await sendAlerts(e), { sent: 1, skipped_over_cap: 0 });
  assert.deepEqual(sent.map((m) => m.to[0]), ["a@example.com", "b@example.com"]);
  assert.equal((await sendAlerts(e)).sent, 0);
});

test("the Discord setup address is not public", async () => {
  assert.equal((await worker.fetch(new Request("https://w.example/discord/setup"), env(), {})).status, 404);
});

// ---- starting the nightly scan
let ghRuns = [], dispatched = [];
function github(u, init) {
  if (u.pathname.endsWith("/nightly.yml/runs")) return new Response(JSON.stringify({ workflow_runs: ghRuns }), { status: 200 });
  if (u.pathname.endsWith("/nightly.yml/dispatches") && init.method === "POST") {
    dispatched.push({ auth: init.headers.authorization, body: JSON.parse(init.body) });
    return new Response(null, { status: 204 });
  }
  return new Response("nope", { status: 404 });
}
const NOW = Date.parse("2026-12-23T01:40:00Z");
const run = (hoursAgo, status, conclusion) => ({ id: hoursAgo, status, conclusion,
  created_at: new Date(NOW - hoursAgo * 3600e3).toISOString() });

test("the scan is started when nothing ran tonight", async () => {
  ghRuns = [run(20, "completed", "success"), run(44, "completed", "failure")]; dispatched = [];
  assert.deepEqual(await startScan({ GH_DISPATCH_TOKEN: "t" }, NOW), { started: true });
  assert.deepEqual(dispatched, [{ auth: "Bearer t", body: { ref: "main" } }]);
});

test("the same night is not scanned twice", async () => {
  dispatched = [];
  ghRuns = [run(2, "completed", "success")];
  assert.equal((await startScan({ GH_DISPATCH_TOKEN: "t" }, NOW)).started, false);
  ghRuns = [run(0.2, "in_progress", null)];
  assert.equal((await startScan({ GH_DISPATCH_TOKEN: "t" }, NOW)).started, false);
  ghRuns = [run(0.1, "queued", null), run(20, "completed", "success")];
  assert.equal((await startScan({ GH_DISPATCH_TOKEN: "t" }, NOW)).started, false);
  assert.deepEqual(dispatched, []);
  ghRuns = [run(2, "completed", "failure")]; // a failed run is retried by the backup time
  assert.equal((await startScan({ GH_DISPATCH_TOKEN: "t" }, NOW)).started, true);
});

test("without a token nothing is sent to GitHub", async () => {
  dispatched = []; ghRuns = [];
  assert.equal((await startScan({}, NOW)).started, false);
  assert.deepEqual(dispatched, []);
});

test("the scan times only start the scan, and match wrangler.toml", async () => {
  const toml = readFileSync(new URL("../wrangler.toml", import.meta.url), "utf8");
  for (const c of SCAN_CRONS) assert.ok(toml.includes(`"${c}"`), c);
  ghRuns = []; dispatched = []; sent = [];
  const waits = [];
  await worker.scheduled({ cron: SCAN_CRONS[0] }, { ...env(), GH_DISPATCH_TOKEN: "t" }, { waitUntil: (p) => waits.push(p) });
  await Promise.all(waits);
  assert.equal(dispatched.length, 1);
  assert.deepEqual(sent, []);
});

test("scan times are told apart from the alert times", () => {
  assert.equal(isScanTime({ cron: "40 3 * * TUE-SAT" }), true);
  assert.equal(isScanTime({ cron: "40 1 * * 3-7", scheduledTime: Date.parse("2026-12-23T01:40:00Z") }), true);
  assert.equal(isScanTime({ cron: "0 4 * * *", scheduledTime: Date.parse("2026-12-23T04:00:00Z") }), false);
});
