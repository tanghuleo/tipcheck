from datetime import date

from sqlalchemy import select

from tipcheck import db
from tipcheck.creators.reviews import FIELDS, apply_reviews, export_calls


def _setup(conn):
    cid = conn.execute(db.creators.insert().values(slug="rev-test", name="Rev Test", platform="X")).inserted_primary_key[0]
    ids = []
    for t, d in (("AAA", "up"), ("BBB", "down"), ("CCC", "up")):
        ids.append(conn.execute(db.calls.insert().values(
            creator_id=cid, ticker=t, direction=d, call_date=date(2026, 11, 2),
            quote=f"{t} quote", source_url=f"https://example.com/{t}", status="pending")).inserted_primary_key[0])
    return ids


def test_apply_reviews(tmp_path):
    eng = db.get_engine(f"sqlite:///{tmp_path / 'r.db'}")
    db.metadata.create_all(eng)
    path = tmp_path / "calls.csv"
    path.write_text(",".join(FIELDS) + "\n"
                    "Rev Test,2026-11-02,AAA,up,https://example.com/AAA,approved,,2026-12-22\n"
                    "Rev Test,2026-11-02,BBB,down,https://example.com/BBB,rejected,Quotes someone else,2026-12-22\n"
                    "Rev Test,2026-11-02,CCC,down,https://example.com/CCC,approved,,2026-12-22\n"  # wrong direction
                    "Rev Test,2026-11-03,AAA,up,https://example.com/AAA,rejected,Repeat,2026-12-22\n")  # other date
    with eng.begin() as conn:
        ids = _setup(conn)
        assert apply_reviews(conn, path) == 2
        assert apply_reviews(conn, path) == 0  # applying again changes nothing
        rows = {r.id: r for r in conn.execute(select(db.calls))}
        assert rows[ids[0]].status == "approved" and rows[ids[0]].reject_reason is None
        assert rows[ids[1]].status == "rejected" and rows[ids[1]].reject_reason == "Quotes someone else"
        assert rows[ids[2]].status == "pending"
        out = export_calls(conn)
        assert len(out) == 3 and out[0]["creator"] == "Rev Test" and out[0]["call_date"] == "2026-11-02"
