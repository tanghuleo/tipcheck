"""Stock promoters named in SEC cases, for the Promoters page.

Only people and companies that an official SEC release names are listed, with a link to it.
Each entry says what the SEC alleged and how far the case has gone, in the release's terms:
an allegation is never shown as a finding. Checked against the releases on Dec 22, 2026.
"""
from __future__ import annotations

from datetime import date

ALLEGED = "Alleged"
SETTLED = "Settled"
MIXED = "Partly resolved"
DECIDED = "Resolved"

CASES = [
    {
        "case": "SEC v. Man Cheung Miu et al.",
        "date": date(2026, 12, 8),
        "who": "17 people living in mainland China, Hong Kong and the U.S., including Man Cheung Miu and Mi Zhang",
        "how": "WhatsApp \"investment club\" chats",
        "what": "Allegedly lured investors in WhatsApp group chats into synchronized buying of ten small "
                "companies listed on U.S. exchanges, from about October 2023 to early 2026, then sold "
                "their own shares into the rise.",
        "status": ALLEGED,
        "status_text": "Complaint filed; nothing proven yet.",
        "url": "https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26710",
        "source": "SEC Litigation Release 26710",
    },
    {
        "case": "SEC v. Brett Rosen, RB Capital Partners et al.",
        "date": date(2026, 1, 21),
        "who": "Brett Rosen and Deborah Braun of RB Capital Partners, Inc.; David M. Massey, former CEO of "
               "Solar Integrated Roofing Corporation",
        "how": "Social media posts",
        "what": "Rosen and RB Capital allegedly touted Solar Integrated Roofing on social media as a "
                "long-term investment while secretly selling their own shares. Massey allegedly issued a "
                "false press release about a $10 million credit line.",
        "status": ALLEGED,
        "status_text": "Complaint filed; nothing proven yet. Prosecutors separately charged Rosen, Braun and "
                       "RB Capital. The SEC release doesn't list criminal charges against Massey.",
        "url": "https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26475",
        "source": "SEC Litigation Release 26475",
    },
    {
        "case": "SEC v. Constantinescu et al.",
        "date": date(2022, 12, 14),
        "who": "Eight social media influencers: Perry Matlock (@PJ_Matlock), Edward Constantin "
               "(@MrZackMorris), Thomas Cooperman (@ohheytommy), Gary Deel (@notoriousalerts), Mitchell "
               "Hennessey (@Hugh_Henne), Stefan Hrvatin (@LadeBackk), John Rybarczyk (@Ultra_Calls) and "
               "Daniel Knight (@DipDeity)",
        "how": "Twitter (X) and Discord",
        "what": "Allegedly urged their followers to buy stocks that they were already selling, making "
                "about $100 million.",
        "status": ALLEGED,
        "status_text": "Charged by the SEC and the Justice Department. A judge dismissed the criminal "
                       "indictment before trial; an appeals court reinstated it in October 2025. "
                       "Daniel Knight pleaded guilty on March 27, 2023. The Justice Department lists a "
                       "trial date of May 3, 2027 for the other seven; the charges against them are unproven.",
        "url": "https://www.sec.gov/news/press-release/2022-221",
        "source": "SEC press release 2022-221",
    },
    {
        "case": "SEC v. Francis Biller et al.",
        "date": date(2026, 10, 8),
        "who": "Francis Biller, Chester Alvarez, Troy Gran-Brooks, Justin Plaizier and Raymond Dove",
        "how": "A \"boiler room\" call center",
        "what": "According to the SEC, pushed at least 18 small U.S. companies' stocks on investors with high-pressure calls "
                "and false statements, from 2016 to 2018; over $58 million in trading proceeds.",
        "status": DECIDED,
        "status_text": "Final judgments against all five (four by consent, Dove by default), with "
                       "penny-stock bars. Biller, Alvarez, Gran-Brooks and Plaizier also pleaded guilty "
                       "in a criminal case.",
        "url": "https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26670",
        "source": "SEC Litigation Release 26670",
    },
    {
        "case": "SEC v. Jonathan Farber et al.",
        "date": date(2026, 8, 21),
        "who": "Brian Keasberry, with Jonathan Farber and another defendant",
        "how": "Paid online promotion",
        "what": "Allegedly took control of a small public company and most of its tradable stock, paid "
                "for an online campaign touting it while hiding who paid, and sold into the rise "
                "(2017 to 2021).",
        "status": MIXED,
        "status_text": "Keasberry settled (judgment with a penny-stock bar); the case against the others "
                       "continues, and their part is only alleged.",
        "url": "https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26615",
        "source": "SEC Litigation Release 26615",
    },
    {
        "case": "SEC v. Steve M. Bajic et al.",
        "date": date(2026, 7, 10),
        "who": "Steve Bajic, Rajesh Taneja, Christopher McKnight and others (15 defendants)",
        "how": "Paid stock promotions and offshore accounts",
        "what": "Allegedly helped hidden insiders secretly sell small-company stock through offshore "
                "companies, with McKnight's accounts used to hide who paid for the stock promotions.",
        "status": MIXED,
        "status_text": "Several defendants have judgments, McKnight's by consent. Bajic agreed to a "
                       "judgment in July 2026, alongside a forfeiture order in a parallel criminal case. "
                       "The SEC case is still open.",
        "url": "https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26583",
        "source": "SEC Litigation Release 26583",
    },
    {
        "case": "SEC v. George John Drazenovic",
        "date": date(2025, 12, 19),
        "who": "George John Drazenovic, a Canadian accountant",
        "how": "Promotional campaigns about mining prospects",
        "what": "Allegedly helped two penny-stock rings that ran promotional campaigns about at least "
                "ten mining companies' near-term prospects, then sold into the demand (2010 to 2019).",
        "status": SETTLED,
        "status_text": "Agreed to a judgment without admitting or denying the claims. A final "
                       "judgment was filed on February 24, 2026.",
        "url": "https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26449",
        "source": "SEC Litigation Release 26449",
    },
    {
        "case": "SEC v. Justice, Rosenbaum, Shibley and Torno",
        "date": date(2025, 7, 10),
        "who": "Former penny-stock CEOs William A. Justice, Brian D. Shibley and Randell R. Torno, and "
               "disbarred attorney Keith A. Rosenbaum",
        "how": "A penny-stock pump-and-dump",
        "what": "Allegedly helped a $112 million pump-and-dump that the SEC says was run by Philip "
                "Verges (2017 to 2022). Justice, Shibley and Torno allegedly signed misleading company "
                "disclosures or allowed their signatures on them. Rosenbaum allegedly wrote legal opinion "
                "letters after he was suspended from practicing law.",
        "status": SETTLED,
        "status_text": "All four settled without admitting or denying the claims.",
        "url": "https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26344",
        "source": "SEC Litigation Release 26344",
    },
]

STATUS_TONE = {ALLEGED: "warn", SETTLED: "clear", MIXED: "warn", DECIDED: "clear"}
