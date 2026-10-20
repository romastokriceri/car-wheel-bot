"""Local memory of confirmed tire seasons by exact brand and model."""
from __future__ import annotations

import logging
import re
import sqlite3
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)
DB_PATH = Path(__file__).resolve().parent / "data" / "season_models.sqlite3"
VALID_SEASONS = {"Sommer", "Winter", "Ganzjahres"}


def _key(value: str) -> str:
    return re.sub(r"[^\w]+", "", str(value or "").strip().lower(), flags=re.UNICODE)


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def _ensure_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS model_seasons (
            brand_key TEXT NOT NULL,
            model_key TEXT NOT NULL,
            brand TEXT NOT NULL,
            model TEXT NOT NULL,
            season TEXT NOT NULL,
            confirmations INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (brand_key, model_key)
        )"""
    )


def get_known_model_season(brand: str, model: str) -> Optional[str]:
    """Return a previously confirmed season for an exact normalized brand/model."""
    brand_key, model_key = _key(brand), _key(model)
    if not brand_key or not model_key:
        return None
    try:
        with _connect() as connection:
            _ensure_table(connection)
            row = connection.execute(
                "SELECT season FROM model_seasons WHERE brand_key = ? AND model_key = ?",
                (brand_key, model_key),
            ).fetchone()
        return row[0] if row and row[0] in VALID_SEASONS else None
    except (sqlite3.Error, OSError) as exc:
        logger.warning("get_known_model_season failed: %s", exc)
        return None


def record_model_season(brand: str, model: str, season: str) -> bool:
    """Persist a confirmed season locally after the tire has been saved."""
    brand, model, season = str(brand or "").strip(), str(model or "").strip(), str(season or "").strip()
    brand_key, model_key = _key(brand), _key(model)
    if not brand_key or not model_key or season not in VALID_SEASONS:
        return False
    try:
        with _connect() as connection:
            _ensure_table(connection)
            connection.execute(
                """INSERT INTO model_seasons
                   (brand_key, model_key, brand, model, season, confirmations, updated_at)
                   VALUES (?, ?, ?, ?, ?, 1, CURRENT_TIMESTAMP)
                   ON CONFLICT(brand_key, model_key) DO UPDATE SET
                     brand = excluded.brand,
                     model = excluded.model,
                     season = excluded.season,
                     confirmations = model_seasons.confirmations + 1,
                     updated_at = CURRENT_TIMESTAMP""",
                (brand_key, model_key, brand, model, season),
            )
        return True
    except (sqlite3.Error, OSError) as exc:
        logger.error("record_model_season failed: %s", exc, exc_info=True)
        return False
