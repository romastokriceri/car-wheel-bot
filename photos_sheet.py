from __future__ import annotations
import logging
from datetime import datetime, timezone
from typing import Optional
import gspread
from google.oauth2.service_account import Credentials
from config import (
    GOOGLE_CREDENTIALS_FILE,
    GOOGLE_SHEETS_ID,           # Photos — той самий spreadsheet!
    PHOTOS_SHEET_ID,
    PHOTOS_SHEET_NAME, PHOTOS_DATA_START,
    PCOL_TIRE_ID, PCOL_TYPE, PCOL_CLOUDINARY_ID,
    PCOL_URL, PCOL_UPLOADED_AT, PCOL_USED_IN_POST, PCOL_INDEX,
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def _get_sheet() -> gspread.Worksheet:
    creds  = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
    client = gspread.authorize(creds)
    # Photos завжди в тому самому spreadsheet що й Tires
    spreadsheet = client.open_by_key(GOOGLE_SHEETS_ID)
    try:
        return spreadsheet.worksheet(PHOTOS_SHEET_NAME)
    except gspread.WorksheetNotFound:
        available = [ws.title for ws in spreadsheet.worksheets()]
        logger.error(
            f"Аркуш '{PHOTOS_SHEET_NAME}' не знайдено. "
            f"Доступні аркуші: {available}"
        )
        raise


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def _cloudinary_id_from_url(url: str) -> str:
    try:
        path = url.split("/upload/")[-1]
        parts = path.split("/")
        if parts[0].startswith("v") and parts[0][1:].isdigit():
            parts = parts[1:]
        parts[-1] = parts[-1].rsplit(".", 1)[0]
        return "/".join(parts)
    except Exception:
        return url


def _fmt_id(tire_id: str) -> str:
    try:
        return str(int(tire_id)).zfill(4)
    except ValueError:
        return tire_id


def add_photo(tire_id: str, photo_type: str, url: str,
              index: int = 0, public_id: str = "") -> bool:
    """
    Додає рядок в Photos. Колонки B..H:
    B=Tire_ID, C=Type, D=Cloudinary_ID, E=URL,
    F=Uploaded_At, G=Used_In_Post, H=Index
    """
    try:
        sheet = _get_sheet()
        tid   = _fmt_id(tire_id)
        cid   = public_id if public_id else _cloudinary_id_from_url(url)

        all_b    = sheet.col_values(PCOL_TIRE_ID)
        next_row = max(len(all_b) + 1, PHOTOS_DATA_START)

        row = [tid, photo_type, cid, url, _now(), "FALSE",
               index if photo_type == "gallery" else 0]

        sheet.update(
            f"B{next_row}:H{next_row}",
            [row],
            value_input_option="USER_ENTERED",
        )
        logger.info(f"Photos: row {next_row} | {photo_type} tire={tid} idx={index} cid={cid}")
        return True

    except Exception as e:
        logger.error(f"add_photo error: {e}", exc_info=True)
        return False


def get_photos(tire_id: str, photo_type: Optional[str] = None) -> list[dict]:
    """Повертає фото для tire_id. Заголовки в рядку 2 → head=2."""
    try:
        sheet = _get_sheet()
        tid   = _fmt_id(tire_id)

        all_rows = sheet.get_all_records(
            head=2,
            default_blank="",
            numericise_ignore=["all"],
        )

        def match(r):
            return (
                _fmt_id(str(r.get("Tire_ID", ""))) == tid
                and (not photo_type or r.get("Type", "") == photo_type)
            )

        rows = [r for r in all_rows if match(r)]
        rows.sort(key=lambda r: (0, 0) if r.get("Type") == "quick" else (1, int(r.get("Index", 0) or 0)))
        return rows

    except Exception as e:
        logger.error(f"get_photos error: {e}")
        return []


def get_gallery_urls(tire_id: str) -> list[str]:
    return [p["URL"] for p in get_photos(tire_id, "gallery") if p.get("URL")]


def get_quick_url(tire_id: str) -> str:
    photos = get_photos(tire_id, "quick")
    return photos[0]["URL"] if photos else ""


def get_gallery_count(tire_id: str) -> int:
    return len(get_photos(tire_id, "gallery"))


def mark_used_in_post(tire_id: str) -> bool:
    try:
        sheet = _get_sheet()
        tid   = _fmt_id(tire_id)
        all_vals = sheet.get_all_values()  # всі рядки як списки

        for i, row in enumerate(all_vals):
            sheet_row = i + 1
            if sheet_row < PHOTOS_DATA_START:
                continue
            row_tid  = _fmt_id(str(row[PCOL_TIRE_ID - 1]) if len(row) >= PCOL_TIRE_ID else "")
            row_type = row[PCOL_TYPE - 1] if len(row) >= PCOL_TYPE else ""
            if row_tid == tid and row_type == "gallery":
                sheet.update_cell(sheet_row, PCOL_USED_IN_POST, "TRUE")

        logger.info(f"mark_used_in_post: done for {tid}")
        return True
    except Exception as e:
        logger.error(f"mark_used_in_post error: {e}")
        return False
