# TipChecker

A free public website that tells someone who just got a stock tip whether the stock shows the pattern of a pump-and-dump, shows how many other people got the same tip, helps them report it to the SEC, and keeps a public, timestamped record of how well its flags turned out.

It's a website first, installable on a phone's home screen, not an App Store app: people reach the tool through search results and shared links at the moment they get a tip, and an app store adds an install and a review step.

The site is called TipChecker. Set `SITE_NAME` to change it.

## Try it in two minutes (fictional demo data)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m tipcheck demo        # builds a fictional market: ~260 days, 420 made-up stocks
python -m tipcheck serve       # open http://127.0.0.1:8000
```

Every ticker in the demo contains a digit (K7FB, Z2RL), so it can't be confused with a real company, and every page shows a "Demo data" banner. The demo's numbers mean nothing about the real detector: the fictional market was generated with pump-and-dumps built in, so of course the detector looks good on it.

Run the tests with `python -m pytest`.

## What's in it

| Part | Where | What it does |
| --- | --- | --- |
| Daily scan | `tipcheck/scan.py` | Downloads every U.S. stock's daily bar in one API call, screens for big jumps on heavy volume (`SCREEN`, frozen), scores every candidate, saves flagged and unflagged alike |
| Detector | `tipcheck/detector/` | `core.py` is the scoring rules from the original `pd_scanner.py`, ported and used by default (`tc-1.3`; see the docstring for what changed since 1.0). `reference.py` is a simpler rule set kept for comparison |
| Ledger | `tipcheck/ledger.py` | Writes each day's scores to a JSON file, records its SHA-256, commits and pushes to a public git repository. Refuses to rewrite a past day |
| Outcomes | `tipcheck/outcomes.py` | Records each score's return, worst drop and days to peak after 5, 10 and 30 trading days |
| Scoreboard stats | `tipcheck/stats.py` | Flagged vs. control group, bootstrap confidence interval, matched pairs, results by score band, SEC suspension matches, crowd-tip outcomes |
| Market data | `tipcheck/data/` | Massive (formerly Polygon) adapter, SEC EDGAR filings, and the fictional sample market |
| SEC events | `tipcheck/sec_feeds.py` | Imports SEC trading suspensions and Fair Fund distribution notices |
| Promoter tracker (off) | `tipcheck/creators/` | Off since December 22, 2026, when creator scorecards were dropped. When on, it collects posts from RSS, podcast, YouTube and Reddit feeds; transcribes podcast audio with Whisper; Claude extracts stock calls; a person approves each one; calls are scored against the market and the detector |
| Website | `tipcheck/web/` | Stock check, stock pages, flagged list, tip-and-report flow, SEC promoter cases, scoreboard, method page, review queue, share cards, phone install |

### Pages

- `/` check box, recent flags, most-reported tips, the visitor's watchlist
- `/stock/XYZ` verdict, warning signs, news check, chart, tips this week, past flags with outcomes and ledger links, SEC actions, early-reporter credit
- `/tip` paste a tip; the message stays in the browser. Shows the verdict and tip count, asks "were you planning to buy?", writes a ready-to-paste SEC report, links the SEC and FBI forms, offers a public handle for credit
- `/scoreboard`, `/flagged`, `/promoters` (SEC cases), `/method`, `/about`, `/privacy`
- `/admin/review?token=...` review queue for extracted creator calls, and error reports
- `/api/check/XYZ` JSON for the watchlist and a future Discord bot
- `/card/XYZ.png` the share image a group chat shows when someone pastes the stock's link

## Going live

1. **Data.** Create a free Massive account and set `DATA_SOURCE=massive` and `MASSIVE_API_KEY`. Set `SEC_USER_AGENT` to a name and contact email. Check Massive's terms before showing their data publicly (see the plan doc's cost section). The site itself shows only its own calculations plus closing prices.
2. **History.** `python -m tipcheck backfill --days 80` stores about four months of daily bars. At 5 calls a minute that takes roughly 20 minutes. Scores need 30 days of history.
3. **Ledger repository.** Create a public GitHub repository (for example `tipcheck-ledger`), clone it to the server, and set `LEDGER_DIR`, `LEDGER_GIT_PUSH=true` and `LEDGER_PUBLIC_URL`.
4. **Freeze the detector.** Pick the detector and leave it alone for the test window. Any change means a new version string, which starts a new record.
5. **Schedule.** Run the scan every weekday evening after end-of-day data is out, for example with cron at 8:30 p.m. Eastern:
   ```
   30 20 * * 1-5  cd /srv/tipcheck && .venv/bin/python -m tipcheck scan
   0 7 * * *      cd /srv/tipcheck && .venv/bin/python -m tipcheck sec-import
   0 6 * * *      cd /srv/tipcheck && .venv/bin/python -m tipcheck collect && .venv/bin/python -m tipcheck extract
   ```
6. **Web server.** `python -m tipcheck serve --host 0.0.0.0 --port 8000` behind HTTPS (Caddy or a host such as Render or Fly.io). A small server plus Postgres is about $10–25 a month.
7. **Admin.** Set `ADMIN_TOKEN` and `SECRET_SALT` to long random strings.

A `scan` refuses to run more than three days after the trading day. Older days go through `replay`, which is labeled as such and never counts as evidence.

## The detector

`tipcheck/detector/core.py` is the scoring core of the original scanner (`analyze_signals` in `pd_scanner.py`) with its weights, cut-offs and catalyst keywords. The file's header lists exactly what was kept, left out and fixed:

* Left out: the Stock Market Game filters, all trade advice (SHORT/LONG, "EOD ACTION"), the after-hours and bid-wall signals (no data source covers every stock), and per-ticker exceptions.
* Fixed: relative volume now uses the 30 days before the spike; the "dormant before the spike" check was rewritten because the original could almost never fire; catalyst keywords must start a word; real news caps the score below the flag line, which is what the scanner's own comment on the penalty says it was meant to do.
* Scores: the raw points are mapped so the scanner's levels land on the site's: WATCH 20 becomes 35, PUMP 45 becomes 60, DUMP NOW 70 becomes 80.

Any rule change needs a new version string (`tc-1.3`), which starts a new public record. Run `python -m tipcheck check-detector` after every change. To try another engine, set `DETECTOR=reference` or `DETECTOR=package.module:create_detector`.

## Promoter tracker workflow

The tracker is off: creator scorecards were dropped on December 22, 2026, and the site shows no creator pages or calls. Its sources are listed in `tipcheck/creators/roster.py`; `TRACKER=on` would run it after a scan, and `python -m tipcheck track` runs it by hand. It also reads paid promoters' own compensation disclosures (`creators/disclosures.py`), turning each disclosed campaign into a pending call. Communities are collected but get no calls.

1. To add a creator, add them to `roster.py` (or to the `creators` and `creator_sources` tables). A YouTube channel feed is `https://www.youtube.com/feeds/videos.xml?channel_id=...`; a Reddit user's is `https://www.reddit.com/user/NAME/submitted.rss`; podcasts and newsletters publish RSS.
2. `python -m tipcheck collect` pulls new items. For podcasts, `pip install openai-whisper` and run `python -m tipcheck.creators.transcribe`.
3. `python -m tipcheck extract` sends each new item to Claude (`claude-opus-5-5`, structured JSON output). The request turns on the API's server-side fallback, so if a safety check declines one item the API retries it on a fallback model. Without Claude credentials it falls back to a cautious `$TICKER` pattern matcher. Credentials: `ant auth login` once, or set `ANTHROPIC_API_KEY`.
4. Open `/admin/review?token=...` and approve or reject each call. Nothing is public until a person approves it.

## Not built yet

- Push or email alerts for watchlists (the watchlist is saved on the device and checked when the home page opens)
- The Discord bot (the `/api/check` endpoint it would call is ready)
- The historical study of prosecuted pump-and-dump cases (phase 3 of the plan)
- X/Twitter collection (needs the paid API)
- The SEC feed parsers were written against the published page structure but haven't been run against the live pages from here. Run `sec-import` once and check the results before relying on it.
