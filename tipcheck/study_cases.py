"""Known pump-and-dump cases for the historical test (plan section 3).

Every stock here was named by a regulator: an SEC trading suspension for suspected
manipulation, an SEC complaint, or a Justice Department indictment. Only cases inside the
two years of daily prices that Massive's free plan keeps are listed, so each one can be
replayed day by day.

'ref' is the date of the regulator's public action or, where the complaint names it, the day
the stock collapsed. A warning only counts if it came on or before both 'ref' and the
collapse that the study finds in the prices.
"""
from __future__ import annotations

SEC_SUSPENSIONS = "https://www.sec.gov/enforcement-litigation/trading-suspensions"
SEC_WHATSAPP_CASE = "https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26710"
SEC_OSTIN_CASE = "https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26709"
DOJ_CLEU = "https://abc7chicago.com/16077714"

CASES: list[dict] = [
    # Justice Department and SEC court cases
    {"ticker": "CLEU", "company": "China Liberal Education Holdings", "ref": "2025-02-28",
     "ref_kind": "end of the scheme named in the indictment (Nov 2024 to Feb 2025)",
     "action": "DOJ indictment, $214 million seized", "source": DOJ_CLEU},
    {"ticker": "ORKT", "company": "Orangekloud Technology", "ref": "2025-01-17",
     "ref_kind": "collapse named in the SEC complaint ($3.85 to $1.12)",
     "action": "SEC complaint, WhatsApp investment clubs", "source": SEC_WHATSAPP_CASE},
    {"ticker": "OST", "company": "Ostin Technology Group", "ref": "2025-06-30",
     "ref_kind": "end of the scheme named in the complaint (April to June 2025)",
     "action": "DOJ indictment and SEC complaint", "source": SEC_OSTIN_CASE},
    {"ticker": "CUPR", "company": "Cuprina Holdings", "ref": "2025-08-15",
     "ref_kind": "collapse named in the SEC complaint ($9.50 to $1.19)",
     "action": "SEC complaint, WhatsApp investment clubs", "source": SEC_WHATSAPP_CASE},
    {"ticker": "UFG", "company": "Uni-Fuels Holdings", "ref": "2025-10-01",
     "ref_kind": "collapse named in the SEC complaint ($8.20 to $1.45)",
     "action": "SEC complaint, WhatsApp investment clubs", "source": SEC_WHATSAPP_CASE},
    {"ticker": "VNTG", "company": "Vantage Corp", "ref": "2025-10-08",
     "ref_kind": "collapse named in the SEC complaint ($6.40 close to $2.24 open on Oct 9)",
     "action": "SEC complaint, WhatsApp investment clubs", "source": SEC_WHATSAPP_CASE},
    # SEC trading suspensions for suspected social-media manipulation
    {"ticker": "QMMM", "company": "QMMM Holdings", "ref": "2025-09-26",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension",
     "source": "https://www.sec.gov/enforcement-litigation/trading-suspensions/34-104113-ts"},
    {"ticker": "SDM", "company": "Smart Digital Group", "ref": "2025-09-26",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension",
     "source": "https://www.sec.gov/enforcement-litigation/trading-suspensions/34-104112-ts"},
    {"ticker": "PTNM", "company": "Pitanium", "ref": "2025-10-03",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
    {"ticker": "PLTS", "company": "Platinum Analytics Cayman", "ref": "2025-10-03",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
    {"ticker": "EFTY", "company": "Etoiles Capital Group", "ref": "2025-10-03",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
    {"ticker": "NUTR", "company": "NusaTrip", "ref": "2025-10-08",
     "ref_kind": "SEC trading suspension (also named in the WhatsApp complaint)",
     "action": "SEC suspension and complaint", "source": SEC_WHATSAPP_CASE},
    {"ticker": "EMPG", "company": "Empro Group", "ref": "2025-10-08",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
    {"ticker": "PC", "company": "Premium Catering (Holdings)", "ref": "2025-10-16",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
    {"ticker": "LAWR", "company": "Robot Consulting", "ref": "2025-10-22",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
    {"ticker": "MCTA", "company": "Charming Medical", "ref": "2025-11-11",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
    {"ticker": "MAMK", "company": "MaxsMaking", "ref": "2025-11-14",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
    {"ticker": "MAGH", "company": "Magnitude International", "ref": "2025-12-05",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
    {"ticker": "JMG", "company": "JM Group", "ref": "2026-01-15",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
    {"ticker": "TCGL", "alt": ["TCGLF"], "company": "TechCreate Group", "ref": "2026-02-02",
     "ref_kind": "SEC trading suspension (also named in the WhatsApp complaint)",
     "action": "SEC suspension and complaint", "source": SEC_WHATSAPP_CASE},
    {"ticker": "HCHL", "company": "Happy City Holdings", "ref": "2026-06-12",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
    {"ticker": "TJGC", "company": "TJGC Group", "ref": "2026-10-15",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
    {"ticker": "MGN", "company": "Megan Holdings", "ref": "2026-12-15",
     "ref_kind": "SEC trading suspension", "action": "SEC suspension", "source": SEC_SUSPENSIONS},
]

# Named in regulator actions but before the two-year price window, so left out:
# Chanson (CHSN, suspended Oct 2024), BAIYU (Sept 2024), Maison Solutions (MSS),
# CCTG Technology (CCTG), Mobile-health Network (MNDR) and mF International (MFI), all 2023-24.
