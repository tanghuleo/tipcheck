-- Email alert subscribers. Only the address, the stocks to watch and what was last emailed.
CREATE TABLE IF NOT EXISTS subscribers (
  email TEXT PRIMARY KEY,
  tickers TEXT NOT NULL DEFAULT '[]',   -- JSON list, active after confirming
  pending_tickers TEXT,                 -- JSON list waiting for the confirmation click
  token TEXT NOT NULL UNIQUE,           -- secret part of the confirm and unsubscribe links
  confirmed INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  confirm_sent_at TEXT,
  last_levels TEXT NOT NULL DEFAULT '{}' -- JSON {ticker: level} as of the last email
);
-- Emails sent per day, plus sign-up counts per day and per visitor code (see countFor in src/index.js).
CREATE TABLE IF NOT EXISTS sends (day TEXT PRIMARY KEY, count INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
