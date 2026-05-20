from __future__ import annotations
import logging
from datetime import datetime, timezone
from typing import Optional
import gspread
from google.oauth2.service_account import Credentials
from config import (
    GOOGLE_CREDENTIALS_FILE,
    PHOTOS_SHEET_ID, PHOTOS_SHEET_NAME, PHOTOS_DATA_START,
    PCOL_TIRE_ID, PCOL_TYPE, PCOL_CLOUDINARY_ID,
    PCOL_URL, PCOL_UPLOADED_AT, PCOL_USED_IN_POST, PCOL_INDEX,
    PCOL_NOTES,
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# Ширина рядка (A..K = 11 колонок)
_ROW_WIDTH = 11


def _get_sheet() -> gspread.Worksheet:
    creds = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
    client = gspread.authorize(creds)
    return client.open_by_key(PHOTOS_SHEET_ID).worksheet(PHOTOS_SHEET_NAME)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def _cloudinary_id_from_url(url: str) -> str:
    """Витягує public_id з Cloudinary URL"""
    try:
        path = url.split("/upload/")[-1]
        parts = path.split("/")
        if parts[0].startswith("v") and parts[0][1:].isdigit():
            parts = parts[1:]
        parts[-1] = parts[-1].rsplit(".", 1)[0]
        return "/".join(parts)
    except Exception:
        return url


def _normalize_tire_id(tire_id: str) -> str:
    """Завжди зберігаємо ID з нулями: '47' → '0047'"""
    try:
        return str(int(tire_id)).zfill(4)
    except ValueError:
        return tire_id


def add_photo(tire_id: str, photo_type: str, url: str, index: int = 0) -> bool:
    """
    Додає запис фото в таблицю Photos.
    Рядок даних починається з рядка 3 (рядок 1 порожній, рядок 2 — заголовки).
    
    photo_type: "quick" або "gallery"
    """
    try:
        sheet = _get_sheet()
        tid = _normalize_tire_id(tire_id)
        cloudinary_id = _cloudinary_id_from_url(url)

        # Рядок A..K (11 колонок), колонка A порожня
        row = [""] * _ROW_WIDTH
        row[PCOL_TIRE_ID - 1]       = tid
        row[PCOL_TYPE - 1]          = photo_type
        row[PCOL_CLOUDINARY_ID - 1] = cloudinary_id
        row[PCOL_URL - 1]           = url
        row[PCOL_UPLOADED_AT - 1]   = _now()
        row[PCOL_USED_IN_POST - 1]  = "FALSE"
        row[PCOL_INDEX - 1]         = index if photo_type == "gallery" else 0

        sheet.append_row(row, value_input_option="USER_ENTERED")
        logger.info(f"Photos: added {photo_type} for {tid} index={index}")
        return True

    except Exception as e:
        logger.error(f"add_photo error: {e}")
        return False


def get_photos(tire_id: str, photo_type: Optional[str] = None) -> list[dict]:
    """
    Повертає всі фото для tire_id.
    Враховує що заголовки в рядку 2 — використовуємо get_all_records з head=2.
    """
    try:
        sheet = _get_sheet()
        tid = _normalize_tire_id(tire_id)

        # head=2 — заголовки в рядку 2, дані з рядка 3
        all_rows = sheet.get_all_records(
            head=2,
            default_blank="",
            numericise_ignore=["all"],
        )

        def match(r):
            row_tid = _normalize_tire_id(str(r.get("Tire_ID", "")))
            if row_tid != tid:
                return False
            if photo_type and r.get("Type", "").strip() != photo_type:
                return False
            return True

        rows = [r for r in all_rows if match(r)]

        def sort_key(r):
            t = r.get("Type", "")
            idx = int(r.get("Index", 0) or 0)
            return (0, 0) if t == "quick" else (1, idx)

        rows.sort(key=sort_key)
        return rows

    except Exception as e:
        logger.error(f"get_photos error: {e}")
        return []


def get_gallery_urls(tire_id: str) -> list[str]:
    photos = get_photos(tire_id, photo_type="gallery")
    return [p["URL"] for p in photos if p.get("URL")]


def get_quick_url(tire_id: str) -> str:
    photos = get_photos(tire_id, photo_type="quick")
    return photos[0]["URL"] if photos else ""


def get_gallery_count(tire_id: str) -> int:
    return len(get_photos(tire_id, photo_type="gallery"))


def mark_used_in_post(tire_id: str) -> bool:
    """Позначає всі gallery-фото як Used_In_Post = TRUE."""
    try:
        sheet = _get_sheet()
        tid = _normalize_tire_id(tire_id)

        # get_all_values включає всі рядки з 1
        # рядок 1 = порожній, рядок 2 = заголовки, рядок 3+ = дані
        all_vals = sheet.get_all_values()

        for i, row in enumerate(all_vals):
            # i=0 → sheet row 1, i=2 → sheet row 3 (перший рядок даних)
            sheet_row = i + 1
            if sheet_row < PHOTOS_DATA_START:
                continue
            # PCOL_TIRE_ID=2 → індекс 1 в списку
            row_tid = _normalize_tire_id(str(row[PCOL_TIRE_ID - 1] if len(row) > PCOL_TIRE_ID - 1 else ""))
            row_type = row[PCOL_TYPE - 1] if len(row) > PCOL_TYPE - 1 else ""
            if row_tid == tid and row_type == "gallery":
                sheet.update_cell(sheet_row, PCOL_USED_IN_POST, "TRUE")

        logger.info(f"Marked gallery photos as used for {tid}")
        return True
    except Exception as e:
        logger.error(f"mark_used_in_post error: {e}")
        return False
