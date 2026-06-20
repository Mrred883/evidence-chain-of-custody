"""Application configuration.

The required production database is PostgreSQL. When ``DATABASE_URL`` is not
provided we transparently fall back to a local SQLite file so the system runs
with zero external setup (useful for demos, CI and offline development).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _normalize_db_url(url: str) -> str:
    # Heroku-style "postgres://" -> SQLAlchemy "postgresql+psycopg2://"
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg2://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return url


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-change-me")

    _raw_db = os.environ.get("DATABASE_URL", "").strip()
    if _raw_db:
        SQLALCHEMY_DATABASE_URI = _normalize_db_url(_raw_db)
        DB_BACKEND = "postgresql"
    else:
        _sqlite_path = BASE_DIR / "instance" / "evidence_coc.sqlite3"
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{_sqlite_path}"
        DB_BACKEND = "sqlite"

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    EVIDENCE_STORE = str(BASE_DIR / os.environ.get("EVIDENCE_STORE", "evidence_store"))
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_CONTENT_LENGTH", 512 * 1024 * 1024))

    DEBUG = os.environ.get("FLASK_DEBUG", "0") == "1"

    @staticmethod
    def parse_api_keys():
        """Parse API_KEYS env var into {key: officer_name}."""
        raw = os.environ.get(
            "API_KEYS",
            "devkey-001:Det. Sarah Chen,devkey-002:Officer Raj Patel",
        )
        keys = {}
        for pair in raw.split(","):
            pair = pair.strip()
            if not pair or ":" not in pair:
                continue
            k, name = pair.split(":", 1)
            keys[k.strip()] = name.strip()
        return keys
