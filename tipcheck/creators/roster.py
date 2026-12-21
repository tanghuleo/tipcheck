"""The creators the tracker follows, approved by the site's owners on December 21, 2026.

Kinds of source the collector reads:
  rss, youtube, reddit  public feeds (collect.py)
  disclosure            a paid promoter's own compensation disclosure page (disclosures.py)
  manual                no machine-readable feed; calls are added by hand

Communities (platform "community") are places, not people: their posts are collected for
the early-warning side, but no stock calls are extracted from them and they get no report card.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.engine import Connection

from .. import db

ROSTER: list[dict] = [
    # Paid promoters: they say in writing that they are paid, and list ticker, dates and amount.
    {"slug": "pennystocks-com", "name": "PennyStocks.com", "platform": "Paid promoter",
     "url": "https://pennystocks.com",
     "sources": [("disclosure", "https://pennystocks.com/pages/disclaimer")]},
    {"slug": "bigtime-penny-stocks", "name": "BigTime Penny Stocks", "platform": "Paid promoter",
     "url": "https://bigtimepennystocks.com",
     "sources": [("disclosure", "https://bigtimepennystocks.com/disclaimer")]},
    {"slug": "penny-stocks-united", "name": "Penny Stocks United", "platform": "Paid promoter",
     "url": "https://pennystocksunited.com",
     "sources": [("disclosure", "https://pennystocksunited.com/disclaimer")]},
    # Pick newsletters and educators
    {"slug": "falcon-stocks", "name": "Falcon Stocks", "platform": "Pick newsletter",
     "url": "https://falconstocks.com", "sources": [("manual", "https://falconstocks.com")]},
    {"slug": "timothy-sykes", "name": "Timothy Sykes", "platform": "YouTube and blog",
     "url": "https://www.youtube.com/channel/UCoSG43KFjTe0trsteSQ46Ng", "followers": 472_000,
     "sources": [("youtube", "https://www.youtube.com/feeds/videos.xml?channel_id=UCoSG43KFjTe0trsteSQ46Ng")]},
    # Investor relations media: paid by the companies they feature
    {"slug": "smallcapvoice", "name": "SmallCapVoice", "platform": "Investor relations media",
     "url": "https://www.smallcapvoice.com",
     "sources": [("rss", "https://www.smallcapvoice.com/feed/podcast/"),
                 ("rss", "https://www.smallcapvoice.com/feed/")]},
    {"slug": "redchip", "name": "RedChip Companies", "platform": "Investor relations media",
     "url": "https://www.redchip.com",
     "sources": [("rss", "https://anchor.fm/s/e599fae4/podcast/rss")]},
    {"slug": "stock-day-media", "name": "Stock Day Media", "platform": "Podcast",
     "url": "https://podcasts.apple.com/podcast/id1076183234",
     "sources": [("manual", "https://podcasts.apple.com/podcast/id1076183234")]},
    {"slug": "insider-financial", "name": "Insider Financial Talks Small Caps", "platform": "Podcast",
     "url": "https://podcasts.apple.com/podcast/id1586686350",
     "sources": [("rss", "https://anchor.fm/s/6b790b10/podcast/rss")]},
    # Popular creators, approved December 21, 2026. Small-cap day traders first: they trade
    # the same fast-moving stocks that pumps use.
    {"slug": "ross-cameron", "name": "Ross Cameron (Warrior Trading)", "platform": "YouTube",
     "url": "https://www.youtube.com/@DaytradeWarrior", "followers": 2_100_000,
     "sources": [("youtube", "https://www.youtube.com/feeds/videos.xml?channel_id=UCBayuhgYpKNbhJxfExYkPfA")]},
    {"slug": "patrick-wieland", "name": "Patrick Wieland", "platform": "YouTube",
     "url": "https://www.youtube.com/@PatrickWieland", "followers": 1_200_000,
     "sources": [("youtube", "https://www.youtube.com/feeds/videos.xml?channel_id=UCTovmBbgOEgi4iXqSH3IxjQ")]},
    {"slug": "ricky-gutierrez", "name": "Ricky Gutierrez", "platform": "YouTube",
     "url": "https://www.youtube.com/@RickyGutierrezz", "followers": 1_200_000,
     "sources": [("youtube", "https://www.youtube.com/feeds/videos.xml?channel_id=UCtlAFoYl2aWb6pMiHCctQHA")]},
    {"slug": "meet-kevin", "name": "Meet Kevin", "platform": "YouTube",
     "url": "https://www.youtube.com/@MeetKevin", "followers": 2_070_000,
     "sources": [("youtube", "https://www.youtube.com/feeds/videos.xml?channel_id=UCUvvj5lwue7PspotMDjk5UA")]},
    {"slug": "financial-education", "name": "Financial Education", "platform": "YouTube",
     "url": "https://www.youtube.com/@FinancialEducation", "followers": 938_000,
     "sources": [("youtube", "https://www.youtube.com/feeds/videos.xml?channel_id=UCnMn36GT_H0X-w5_ckLtlgQ")]},
    {"slug": "goat-academy", "name": "Felix & Friends (GOAT Academy)", "platform": "YouTube",
     "url": "https://www.youtube.com/@GoatAcademy", "followers": 660_000,
     "sources": [("youtube", "https://www.youtube.com/feeds/videos.xml?channel_id=UC4Cx6nXgjncyrZ1ct3cB5Mg")]},
    {"slug": "invest-with-henry", "name": "Invest with Henry", "platform": "YouTube",
     "url": "https://www.youtube.com/@InvestwithHenry", "followers": 479_000,
     "sources": [("youtube", "https://www.youtube.com/feeds/videos.xml?channel_id=UC2Zg12phLyX1KTnH6D47d9g")]},
    {"slug": "business-with-brian", "name": "BWB - Business With Brian", "platform": "YouTube",
     "url": "https://www.youtube.com/@BusinessWithBrian", "followers": 400_000,
     "sources": [("youtube", "https://www.youtube.com/feeds/videos.xml?channel_id=UCyqlbzLoYtpqDXwRI9Yh5LA")]},
    {"slug": "daniel-pronk", "name": "Daniel Pronk", "platform": "YouTube",
     "url": "https://www.youtube.com/@DanielPronk", "followers": 270_000,
     "sources": [("youtube", "https://www.youtube.com/feeds/videos.xml?channel_id=UCL-F-8nxFtFZ4M3RWkGn6Qw")]},
    {"slug": "jim-cramer", "name": "Jim Cramer (CNBC Mad Money)", "platform": "TV",
     "url": "https://www.cnbc.com/mad-money/",
     "sources": [("rss", "https://www.cnbc.com/id/15839215/device/rss/rss.html")]},
    # Communities. Reddit ended RSS feeds on November 13, 2026 and closes its public API by
    # March 2027, so these have no readable source for now.
    {"slug": "r-pennystocks", "name": "r/pennystocks", "platform": "community",
     "url": "https://www.reddit.com/r/pennystocks/", "followers": 2_300_000,
     "sources": []},
    {"slug": "r-robinhoodpennystocks", "name": "r/RobinHoodPennyStocks", "platform": "community",
     "url": "https://www.reddit.com/r/RobinHoodPennyStocks/", "followers": 627_000,
     "sources": []},
    {"slug": "r-smallstreetbets", "name": "r/smallstreetbets", "platform": "community",
     "url": "https://www.reddit.com/r/smallstreetbets/", "followers": 543_000,
     "sources": []},
]


# Sources that stopped working for good; seeding removes them so they aren't retried nightly.
RETIRED_SOURCES = {
    "https://www.timothysykes.com/feed/",  # no such feed
    "https://www.reddit.com/r/pennystocks/new/.rss",  # Reddit ended RSS on Nov 13, 2026
    "https://www.reddit.com/r/RobinHoodPennyStocks/new/.rss",
    "https://www.reddit.com/r/smallstreetbets/new/.rss",
}


def seed_roster(conn: Connection, roster: list[dict] | None = None) -> int:
    """Add any creator or source in the roster that isn't in the database yet, and drop
    retired sources. Creators and their collected items are never deleted."""
    conn.execute(db.creator_sources.delete().where(db.creator_sources.c.url.in_(RETIRED_SOURCES)))
    added = 0
    for c in roster or ROSTER:
        cid = conn.execute(select(db.creators.c.id).where(db.creators.c.slug == c["slug"])).scalar()
        if cid is None:
            cid = conn.execute(db.creators.insert().values(
                slug=c["slug"], name=c["name"], platform=c["platform"], url=c["url"],
                followers=c.get("followers"),
            )).inserted_primary_key[0]
            added += 1
        for kind, url in c["sources"]:
            have = conn.execute(select(db.creator_sources.c.id).where(
                (db.creator_sources.c.creator_id == cid) & (db.creator_sources.c.url == url))).first()
            if not have:
                conn.execute(db.creator_sources.insert().values(creator_id=cid, kind=kind, url=url))
    return added
