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


def verify(ledger_dir: Path | None = None) -> list[str]:
    """Return a list of problems; empty means every file matches its recorded fingerprint."""
    problems = []
    base = ledger_dir or settings.ledger_dir
    for sums in base.glob("*/SHA256SUMS"):
        root = sums.parent
        for line in sums.read_text().splitlines():
            digest, _, rel = line.partition("  ")
            f = root / rel
            if not f.exists():
                problems.append(f"missing {f}")
            elif hashlib.sha256(f.read_bytes()).hexdigest() != digest:
                problems.append(f"changed {f}")
    return problems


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
