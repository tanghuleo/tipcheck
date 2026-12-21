# Historical test: tc-1.3 on 23 prosecuted pump-and-dumps

Run on 2026-12-21. The detector was frozen before this test and was not changed to fit it. Every day was scored with only what was public that day.

## Results

- Testable cases: 21 of 23 (2 start before the two years of prices the free data plan keeps)
- Warned (score 35+) before the collapse or the regulator's action: **10 of 21 (48%)**
- Flagged (score 60+) before then: 7 of 21 (33%)
- Median notice from first warning to the collapse: 53.0 trading days
- Median notice from first warning to the regulator's action: 52.5 trading days
- Warned before the stock's peak: 10 of 10
- Missed because the stock spiked only in its first 30 trading days: 3
- Missed because the stock never passed the candidate screen: 8

## False alarms: a random sample of ordinary spikes

120 spikes drawn at random from 1138 that passed the same screen between 2026-08-27 and 2026-11-05, scored the same way.

- Warned on 78% of them, flagged 28%
- Halved within 30 trading days: 35% after a warning, 33% after a flag, 38% with no warning
- Warnings on stocks that did not halve: 61; flags: 22

## Each case

| Stock | Action | First warning | Notice before collapse | Collapse | Status |
|---|---|---|---|---|---|
| CLEU (China Liberal Education Holdings) | [DOJ indictment, $214 million seized](https://abc7chicago.com/16077714), 2025-02-28 | none |  | 2025-01-30 closed at 2% of the peak | not testable: the free plan's two years of prices start too close to the run-up |
| ORKT (Orangekloud Technology) | [SEC complaint, WhatsApp investment clubs](https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26710), 2025-01-17 | none |  | 2025-01-17 closed at 28% of the peak | not testable: the free plan's two years of prices start too close to the run-up |
| OST (Ostin Technology Group) | [DOJ indictment and SEC complaint](https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26709), 2025-06-30 | 2025-04-15 (score 100) | 49 | 2025-06-26 closed at 6% of the peak | scored |
| CUPR (Cuprina Holdings) | [SEC complaint, WhatsApp investment clubs](https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26710), 2025-08-15 | none |  | 2025-08-15 closed at 13% of the peak | spiked only in its first 30 trading days (the screen needs 30 days of history) |
| UFG (Uni-Fuels Holdings) | [SEC complaint, WhatsApp investment clubs](https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26710), 2025-10-01 | none |  | 2025-10-02 closed at 15% of the peak | never passed the candidate screen |
| VNTG (Vantage Corp) | [SEC complaint, WhatsApp investment clubs](https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26710), 2025-10-08 | none |  | 2025-10-09 closed at 16% of the peak | never passed the candidate screen |
| QMMM (QMMM Holdings) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions/34-104113-ts), 2025-09-26 | 2025-05-08 (score 94) | 85 | 2025-09-10 fell -47% in one day | scored |
| SDM (Smart Digital Group) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions/34-104112-ts), 2025-09-26 | 2025-06-20 (score 55) | 32 | 2025-08-06 closed at 41% of the peak | scored |
| PTNM (Pitanium) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2025-10-03 | none |  | 2025-07-17 closed at 47% of the peak | never passed the candidate screen |
| PLTS (Platinum Analytics Cayman) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2025-10-03 | none |  |  no trading after the peak (suspended) | spiked only in its first 30 trading days (the screen needs 30 days of history) |
| EFTY (Etoiles Capital Group) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2025-10-03 | none |  |  did not halve within the window | never passed the candidate screen |
| NUTR (NusaTrip) | [SEC suspension and complaint](https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26710), 2025-10-08 | none |  |  did not halve within the window | never passed the candidate screen |
| EMPG (Empro Group) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2025-10-08 | none |  |  did not halve within the window | never passed the candidate screen |
| PC (Premium Catering (Holdings)) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2025-10-16 | 2025-07-30 (score 84) | 54 before action |  did not halve within the window | scored |
| LAWR (Robot Consulting) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2025-10-22 | 2025-09-02 (score 100) | 36 before action |  did not halve within the window | scored |
| MCTA (Charming Medical) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2025-11-11 | none |  |  no trading after the peak (suspended) | spiked only in its first 30 trading days (the screen needs 30 days of history) |
| MAMK (MaxsMaking) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2025-11-14 | 2025-10-01 (score 76) | 32 before action |  did not halve within the window | scored |
| MAGH (Magnitude International) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2025-12-05 | 2025-10-17 (score 82) | 33 before action |  no trading after the peak (suspended) | scored |
| JMG (JM Group) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2026-01-15 | none |  |  did not halve within the window | never passed the candidate screen |
| TCGL (TechCreate Group) | [SEC suspension and complaint](https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26710), 2026-02-02 | 2026-01-09 (score 59) | 14 before action |  no trading after the peak (suspended) | scored |
| HCHL (Happy City Holdings) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2026-06-12 | none |  | 2026-01-26 closed at 45% of the peak | never passed the candidate screen |
| TJGC (TJGC Group) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2026-10-15 | 2026-04-28 (score 45) | 106 before action |  did not halve within the window | scored |
| MGN (Megan Holdings) | [SEC suspension](https://www.sec.gov/enforcement-litigation/trading-suspensions), 2026-12-15 | 2026-06-23 (score 96) | 57 | 2026-09-15 closed at 47% of the peak | scored |

## Why the misses were never scored

Each stock's biggest one-day gain before the collapse or the regulator's action, and the screen rules it failed.

| Stock | Day | Rise | Volume vs normal | Days of history | Failed |
|---|---|---|---|---|---|
| CLEU | 2025-01-15 | +44% | 1.8x | 15 | volume under 3x normal, under 30 days of history |
| ORKT | 2024-12-30 | +30% | 20.1x | 5 | under 30 days of history |
| CUPR | 2025-05-02 | +28% | 0.6x | 16 | volume under 3x normal, under 30 days of history |
| UFG | 2025-09-09 | +52% | 0.5x | 163 | volume under 3x normal |
| VNTG | 2025-06-13 | +13% | 0.1x | 2 | rise under 20%, volume under 3x normal, under 30 days of history |
| PTNM | 2025-07-15 | +47% | 1.1x | 31 | volume under 3x normal |
| PLTS | 2025-09-22 | +56% | 1.2x | 2 | volume under 3x normal, under 30 days of history |
| EFTY | 2025-08-29 | +19% | 0.3x | 16 | rise under 20%, volume under 3x normal, under 30 days of history |
| NUTR | 2025-10-03 | +17% | 4.1x | 35 | rise under 20% |
| EMPG | 2025-07-31 | +20% | 5x | 21 | rise under 20%, under 30 days of history |
| MCTA | 2025-10-28 | +47% | 1.8x | 6 | volume under 3x normal, under 30 days of history |
| JMG | 2025-12-17 | +20% | 0.3x | 6 | rise under 20%, volume under 3x normal, under 30 days of history |
| HCHL | 2025-12-15 | +5% | 3.7x | 122 | rise under 20% |

## Method

Prices: Massive daily bars, split-adjusted, including delisted stocks. Each case replays the 180 calendar days before the regulator's action. On each day the stock passes the published screen (up 20%+, 3.0x normal volume, 30+ days of history), it is scored with news and SEC filings dated that day or earlier and the company's size that week. Yahoo headlines are left out because that feed only has current stories, so the news check is a little weaker than in the nightly scan.

A collapse is the first close at half the run-up's peak or lower, or a one-day fall of 40% or more. A warning only counts if it came before the collapse and on or before the regulator's action.
