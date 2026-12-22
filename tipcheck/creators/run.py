"""One nightly pass of the promoter tracker, run after the scan.

Each step is independent: a feed that is down, or a page that changed shape, is logged and
skipped, and never stops the scan or the other steps.
"""
from __future__ import annotations

from sqlalchemy.engine import Connection


def run_tracker(conn: Connection) -> dict:
    from .collect import collect_all
    from .disclosures import collect_disclosures
    from .extract import extract_features, extract_pending
    from .reviews import apply_reviews
    from .roster import seed_roster

    steps = {
        "new creators": lambda: seed_roster(conn),
        "new feed items": lambda: collect_all(conn),
        "new paid campaigns": lambda: collect_disclosures(conn),
        "calls queued": lambda: extract_pending(conn, limit=200),
        "featured companies queued": lambda: extract_features(conn),
        "reviews applied": lambda: apply_reviews(conn),
    }
    out = {}
    for name, fn in steps.items():
        try:
            out[name] = fn()
        except Exception as exc:  # noqa: BLE001 - one bad step must not stop the others
            print(f"tracker step '{name}' failed: {exc}")
            out[name] = "failed"
    return out
