"""Persistent local queue for valuation requests that need a later retry."""
from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)
DB_PATH = Path(__file__).resolve().parent / "data" / "valuation_retry.sqlite3"


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 10000")
    connection.execute(
        """CREATE TABLE IF NOT EXISTS valuation_retries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            item_json TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    return connection


def enqueue_valuation_retry(item: dict, chat_id: int, error: str = "") -> Optional[int]:
    """Add a failed request, or return its existing ID if it is already queued."""
    try:
        item_json = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
        with _connect() as connection:
            row = connection.execute(
                "SELECT id FROM valuation_retries WHERE chat_id = ? AND item_json = ? ORDER BY id DESC LIMIT 1",
                (int(chat_id), item_json),
            ).fetchone()
            if row:
                connection.execute(
                    "UPDATE valuation_retries SET last_error = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (str(error)[:1000], row["id"]),
                )
                return int(row["id"])
            cursor = connection.execute(
                "INSERT INTO valuation_retries (chat_id, item_json, last_error) VALUES (?, ?, ?)",
                (int(chat_id), item_json, str(error)[:1000]),
            )
            return int(cursor.lastrowid)
    except (sqlite3.Error, OSError, TypeError, ValueError) as exc:
        logger.error("Could not queue failed valuation: %s", exc, exc_info=True)
        return None


def get_valuation_retry(retry_id: int, chat_id: int) -> Optional[dict]:
    try:
        with _connect() as connection:
            row = connection.execute(
                "SELECT * FROM valuation_retries WHERE id = ? AND chat_id = ?",
                (int(retry_id), int(chat_id)),
            ).fetchone()
        if not row:
            return None
        return {"id": int(row["id"]), "item": json.loads(row["item_json"]), "attempts": int(row["attempts"])}
    except (sqlite3.Error, OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        logger.error("Could not read queued valuation: %s", exc, exc_info=True)
        return None


def mark_valuation_retry_failed(retry_id: int, error: str = "") -> None:
    try:
        with _connect() as connection:
            connection.execute(
                "UPDATE valuation_retries SET attempts = attempts + 1, last_error = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (str(error)[:1000], int(retry_id)),
            )
    except (sqlite3.Error, OSError, TypeError, ValueError) as exc:
        logger.error("Could not update queued valuation: %s", exc, exc_info=True)


def remove_valuation_retry(retry_id: int) -> None:
    try:
        with _connect() as connection:
            connection.execute("DELETE FROM valuation_retries WHERE id = ?", (int(retry_id),))
    except (sqlite3.Error, OSError, TypeError, ValueError) as exc:
        logger.error("Could not remove queued valuation: %s", exc, exc_info=True)
