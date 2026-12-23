# TipChecker helper Worker

The website is static, so the two features that need a server live here, on a free
Cloudflare Worker at https://tips-api.moneysenselab.com:

- **Discord `/check XYZ`**: replies with the stock's level, score and reasons, read from the
  site's own files (`api/check/XYZ.json`, `api/index.json`). Works in any server that adds the
  app, and in DMs for people who add it to their own account. `/help` explains the levels
  (only the person who asked sees it).
- **Email alerts**: under the watchlist on the home page. One confirmation email, then an email
  only when a watched stock's level rises to "Some warning signs" or "Shows a pump-like pattern"
  in the nightly scan (`api/levels.json`). One-click unsubscribe deletes the address.
- **Starting the nightly scan**: GitHub's own schedule is sometimes late or skipped, so at 01:40
  and 03:40 UTC (Monday to Friday evening in the U.S.) the Worker starts the scan on GitHub,
  unless a scan is already running or one succeeded in the last 6 hours. The workflow itself
  also stops early if the day is already in the ledger, so a night is never scanned twice.

Storage is one Cloudflare D1 table (`schema.sql`): email, watched symbols, the last levels sent,
and a random token for the links. Emails go through Resend's free plan (100 a day); the Worker
stops at `DAILY_EMAIL_CAP` (90). Sign-up emails are limited to one per address every 10 minutes, 8 per
visitor a day and 40 a day in all (`DAILY_SIGNUP_CAP`), so the form can't be used to flood someone or to
use up the emails that alerts need. The visitor limit uses a scrambled code that changes daily; no IP
address is stored.

## Setup
1. D1 database `tipchecker`, then run `schema.sql` in it.
2. Deploy `src/index.js` with the settings in `wrangler.toml` (custom domain, crons, vars, D1 binding).
3. Discord: create an application at https://discord.com/developers/applications, copy its
   Application ID and Public Key into the Worker's vars, set Interactions Endpoint URL to
   `https://tips-api.moneysenselab.com/discord`, and put the bot token in the secret
   `DISCORD_BOT_TOKEN`. The scheduled run registers `/check` and `/help`; to do it right away, use
   "Trigger scheduled event" in the Cloudflare dashboard. Under Installation, allow both Guild
   Install and User Install with the `applications.commands` scope.
4. Email: verify `moneysenselab.com` in Resend (DNS records in Cloudflare), create an API key
   with sending access only, and put it in the secret `RESEND_API_KEY`.
5. Scan start: create a fine-grained GitHub token for this repository only, with the
   Actions permission set to "Read and write" and nothing else, and put it in the secret
   `GH_DISPATCH_TOKEN`. Without it the Worker does nothing at those times. The token expires
   (a year at most), so renew it before then.
6. Set `ALERTS_URL=https://tips-api.moneysenselab.com` and `DISCORD_APP_ID` in
   `.github/workflows/pages.yml` so the site shows the sign-up form and the Discord link.

## Tests
`node --test worker/test/worker.test.mjs` (Node 22.13+; uses Node's built-in SQLite in place of D1).
