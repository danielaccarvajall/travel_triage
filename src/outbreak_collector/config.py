"""Settings, read from environment variables with sensible defaults.

Keeping every tunable value here (instead of scattered through the code) means
the same code runs on a laptop, in GitHub Actions or on a server by changing
environment variables only.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Settings:
    # SQLAlchemy URL. SQLite by default; set e.g.
    # postgresql+psycopg://user:pass@host/db to switch to PostgreSQL.
    database_url: str = field(
        default_factory=lambda: os.getenv(
            "TT_DATABASE_URL", f"sqlite:///{PROJECT_ROOT / 'data' / 'alerts.db'}"
        )
    )
    disease_table: Path = field(
        default_factory=lambda: Path(
            os.getenv("TT_DISEASE_TABLE", PROJECT_ROOT / "config" / "disease_reference.csv")
        )
    )
    disease_aliases: Path = field(
        default_factory=lambda: Path(
            os.getenv("TT_DISEASE_ALIASES", PROJECT_ROOT / "config" / "disease_aliases.toml")
        )
    )
    geonames_dir: Path = field(
        default_factory=lambda: Path(os.getenv("TT_GEONAMES_DIR", PROJECT_ROOT / "data" / "geonames"))
    )
    spacy_model: str = field(default_factory=lambda: os.getenv("TT_SPACY_MODEL", "en_core_web_sm"))

    # Identify ourselves honestly to the sources. No personal e-mail here on purpose.
    # Avoid the word "Collector" in the name: WHO's robots.txt blocks an old
    # e-mail-harvesting bot called "Collector", and robots.txt matching is by
    # substring, so "TravelTriageCollector" would be (wrongly) blocked too.
    user_agent: str = field(
        default_factory=lambda: os.getenv(
            "TT_USER_AGENT",
            "TravelTriageBot/0.1 (non-commercial public-health research prototype)",
        )
    )
    http_timeout_s: float = 30.0
    # Minimum pause between two requests to the same host, unless robots.txt asks for more.
    # ECDC answered 429 (too many requests) at 1 request/second, so we use 3 s.
    min_delay_s: float = float(os.getenv("TT_MIN_DELAY_S", "3"))

    # ECDC answers 429 even at one request every 3 s during long runs, and its
    # robots.txt sets no Crawl-delay, so we slow down further for that host only.
    host_delays: dict = field(default_factory=lambda: {"www.ecdc.europa.eu": 8.0})

    # How much history to read per run.
    who_max_items: int = int(os.getenv("TT_WHO_MAX_ITEMS", "50"))
    ecdc_event_pages: int = int(os.getenv("TT_ECDC_EVENT_PAGES", "4"))  # 25 events per page


def load_settings() -> Settings:
    return Settings()
