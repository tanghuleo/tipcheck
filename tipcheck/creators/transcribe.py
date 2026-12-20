"""Transcribe podcast audio with Whisper running on your own computer (free).

Install once:  pip install openai-whisper   (also needs ffmpeg)
Then:          python -m tipcheck.creators.transcribe --limit 5

Each transcript replaces the item's text so `python -m tipcheck extract` can read it.
"""
from __future__ import annotations

import argparse
import tempfile

import httpx
from sqlalchemy import select

from .. import db


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--model", default="base")
    args = p.parse_args()
    import whisper  # type: ignore[import-not-found]

    model = whisper.load_model(args.model)
    with db.get_engine().begin() as conn:
        rows = conn.execute(select(db.creator_items).where(
            db.creator_items.c.audio_url.is_not(None), db.creator_items.c.transcribed.is_not(True),
            db.creator_items.c.extracted.is_not(True)).limit(args.limit)).all()
        for r in rows:
            with tempfile.NamedTemporaryFile(suffix=".mp3") as f:
                f.write(httpx.get(r.audio_url, follow_redirects=True, timeout=300).content)
                f.flush()
                text = model.transcribe(f.name)["text"]
            conn.execute(db.creator_items.update().where(db.creator_items.c.id == r.id).values(text=(r.text or "") + "\n\n" + text, transcribed=True))
            print(f"transcribed {r.title}")


if __name__ == "__main__":
    main()
