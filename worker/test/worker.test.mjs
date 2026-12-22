// Run: node --test worker/test/worker.test.mjs   (Node 22.13 or later, for node:sqlite)
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import worker, { COMMANDS, changesFor, checkReply, cleanTicker, helpReply, parseSubscribe, verifyDiscord, sendAlerts } from "../src/index.js";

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
