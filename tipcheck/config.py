"""Settings, read once from environment variables (or a .env file next to the project)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    site_name: str = os.environ.get("SITE_NAME", "TipChecker")
    site_url: str = os.environ.get("SITE_URL", "http://localhost:8000").rstrip("/")
    database_url: str = os.environ.get("DATABASE_URL", f"sqlite:///{ROOT / 'tipcheck.db'}")
    # "sample" = built-in fictional market for demos and tests; "massive" = Massive (Polygon) API
    data_source: str = os.environ.get("DATA_SOURCE", "sample")
    massive_api_key: str = os.environ.get("MASSIVE_API_KEY", "")
    massive_base_url: str = os.environ.get("MASSIVE_BASE_URL", "https://api.massive.com")
    massive_calls_per_minute: int = int(os.environ.get("MASSIVE_CALLS_PER_MINUTE", "5"))
    # SEC asks every automated client to identify itself with a name and contact email.
    sec_user_agent: str = os.environ.get("SEC_USER_AGENT", "")
    # "core" = the scanner's engine (default); "reference" = the simple built-in rules;
    # "module:callable" = plug in another engine
    detector: str = os.environ.get("DETECTOR", "core")
    ledger_dir: Path = Path(os.environ.get("LEDGER_DIR", str(ROOT / "ledger")))
    ledger_git_push: bool = _bool("LEDGER_GIT_PUSH", False)
    ledger_public_url: str = os.environ.get("LEDGER_PUBLIC_URL", "")
    admin_token: str = os.environ.get("ADMIN_TOKEN", "")
    anthropic_model: str = os.environ.get("ANTHROPIC_MODEL", "claude-opus-5-5")
    demo_banner: bool = _bool("DEMO_BANNER", True)
    secret_salt: str = os.environ.get("SECRET_SALT", "change-me")
    contact_email: str = os.environ.get("CONTACT_EMAIL", "")
    # Static mode: the site is built into plain files (python -m tipcheck build) for GitHub Pages.
    # Features that need a server (tip counts, "were you going to buy?", handles) are hidden.
    static_site: bool = _bool("STATIC_SITE", False)
    # Where readers report errors when there is no server to take the form, e.g. a GitHub issue link.
    corrections_url: str = os.environ.get("CORRECTIONS_URL", "")
    # The helper Worker (worker/) that emails watchlist alerts. Empty hides the sign-up form.
    alerts_url: str = os.environ.get("ALERTS_URL", "").rstrip("/")
    # Discord application ID, for the "Add to Discord" link. Empty hides the link.
    discord_app_id: str = os.environ.get("DISCORD_APP_ID", "")


settings = Settings()
