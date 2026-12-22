"""The public ledger: one file per scan day, fingerprinted and committed to git.

A git commit pushed to a public GitHub repository the same evening is an outside timestamp:
anyone can check that each day's scores existed before the outcomes did. Ledger files are
never rewritten. Outcomes are computed later from prices and live only in the database.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import date
from pathlib import Path

from .config import settings


def canonical(payload: dict) -> bytes:
    return (json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()


def write_day(day: date, version: str, payload: dict, ledger_dir: Path | None = None) -> tuple[Path, str]:
    root = (ledger_dir or settings.ledger_dir) / version
    path = root / str(day.year) / f"{day.isoformat()}.json"
    data = canonical(payload)
    digest = hashlib.sha256(data).hexdigest()
    if path.exists():
        existing = hashlib.sha256(path.read_bytes()).hexdigest()
        if existing != digest:
            raise RuntimeError(f"Ledger file {path} already exists with different contents; refusing to overwrite")
        return path, digest
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    sums = root / "SHA256SUMS"
    with sums.open("a") as fh:
        fh.write(f"{digest}  {path.relative_to(root).as_posix()}\n")
    return path, digest


def redactions(root: Path) -> dict[str, list[tuple[str, str]]]:
    """REDACTIONS lists files changed after the fact, one per line: old fingerprint, new
    fingerprint, file, date and reason. SHA256SUMS keeps the original fingerprint, and git
    history keeps the original file, so the outside timestamp still covers what was scored."""
    out: dict[str, list[tuple[str, str]]] = {}
    f = root / "REDACTIONS"
    if not f.exists():
        return out
    for line in f.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        old, new, rel = line.split("  ")[:3]
        out.setdefault(rel, []).append((old, new))
    return out


def verify(ledger_dir: Path | None = None) -> list[str]:
    """Return a list of problems; empty means every file matches its recorded fingerprint,
    or a fingerprint that REDACTIONS links to it."""
    problems = []
    base = ledger_dir or settings.ledger_dir
    for sums in base.glob("*/SHA256SUMS"):
        root = sums.parent
        red = redactions(root)
        for line in sums.read_text().splitlines():
            digest, _, rel = line.partition("  ")
            f = root / rel
            if not f.exists():
                problems.append(f"missing {f}")
                continue
            actual = hashlib.sha256(f.read_bytes()).hexdigest()
            if actual == digest:
                continue
            allowed, cur = {digest}, digest
            for old, new in red.get(rel, []):  # each redaction starts from the one before
                if old == cur:
                    cur = new
                    allowed.add(new)
            if actual != cur:
                problems.append(f"changed {f}")
    return problems


def redact(path: Path, change, reason: str, when: date) -> tuple[str, str] | None:  # noqa: ANN001
    """Rewrite one past file with `change(payload)` applied and record both fingerprints in
    REDACTIONS. Only for removing text the record may not republish; scores never change."""
    root = path.parent.parent
    rel = path.relative_to(root).as_posix()
    before = path.read_bytes()
    payload = json.loads(before)
    keep = {k: payload[k] for k in payload if k != "scores"}
    scores = [{k: v for k, v in s.items() if k != "news_seen"} for s in payload["scores"]]
    after_payload = change(json.loads(before))
    after = canonical(after_payload)
    if after == before:
        return None
    if ({k: after_payload[k] for k in after_payload if k != "scores"} != keep
            or [{k: v for k, v in s.items() if k != "news_seen"} for s in after_payload["scores"]] != scores):
        raise RuntimeError(f"Redaction of {path} would change more than news text; refusing")
    old, new = hashlib.sha256(before).hexdigest(), hashlib.sha256(after).hexdigest()
    path.write_bytes(after)
    with (root / "REDACTIONS").open("a") as fh:
        fh.write(f"{old}  {new}  {rel}  {when.isoformat()}  {reason}\n")
    return old, new


def commit(day: date, ledger_dir: Path | None = None) -> str | None:
    """Commit (and optionally push) the ledger directory if it is a git repository."""
    base = ledger_dir or settings.ledger_dir
    if not (base / ".git").exists():
        return None

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(base), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    git("add", "-A")
    if not git("status", "--porcelain"):
        return git("rev-parse", "HEAD")
    git("commit", "-m", f"Ledger for {day.isoformat()}")
    if settings.ledger_git_push:
        git("push")
    return git("rev-parse", "HEAD")
