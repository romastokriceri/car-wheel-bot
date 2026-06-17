from __future__ import annotations
import logging
from datetime import datetime, timezone
from typing import Optional
import gspread
from google.oauth2.service_account import Credentials
from config import (
    GOOGLE_CREDENTIALS_FILE,
    PHOTOS_SHEET_ID, PHOTOS_SHEET_NAME,
    PCOL_TIRE_ID, PCOL_TYPE, PCOL_CLOUDINARY_ID,
    PCOL_URL, PCOL_UPLOADED_AT, PCOL_USED_IN_POST, PCOL_INDEX,
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# Назви заголовків, прив'язані до позицій колонок з конфіга (а не до тексту
# в рядку 1 самої таблиці). Передаються в get_all_records(expected_headers=...),
# щоб gspread не намагався сам визначати унікальність заголовків — він просто
# мапить ці фіксовані назви на колонки за позицією. Це усуває помилку
# "the header row in the worksheet is not unique", яка виникає коли в Google
# Sheets є дублікат або порожній заголовок у рядку 1.
_EXPECTED_HEADERS_BY_COL = {
    PCOL_TIRE_ID:       "Tire_ID",
    PCOL_TYPE:          "Type",
    PCOL_CLOUDINARY_ID: "Cloudinary_ID",
    PCOL_URL:            "URL",
    PCOL_UPLOADED_AT:   "Uploaded_At",
    PCOL_USED_IN_POST:  "Used_In_Post",
    PCOL_INDEX:         "Index",
}


def _expected_headers() -> list[str]:
    """
    Будує список заголовків за позицією колонки: ["", "Tire_ID", "Type", ...].
    Колонка A (порожня/автонумерація рядків) отримує заголовок "" — gspread
    очікує список довжиною = кількості колонок з даними, починаючи з A.
    """
    max_col = max(_EXPECTED_HEADERS_BY_COL)
    return [_EXPECTED_HEADERS_BY_COL.get(col, "") for col in range(1, max_col + 1)]


def _get_sheet() -> gspread.Worksheet:
    creds = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
    client = gspread.authorize(creds)
    return client.open_by_key(PHOTOS_SHEET_ID).worksheet(PHOTOS_SHEET_NAME)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def _cloudinary_id_from_url(url: str) -> str:
    """Витягує public_id з Cloudinary URL"""
    # https://res.cloudinary.com/.../carwheel/tires/0001/quick.jpg
    # → carwheel/tires/0001/quick
    try:
        path = url.split("/upload/")[-1]
        # прибираємо версію (v1234567890/) якщо є
        parts = path.split("/")
        if parts[0].startswith("v") and parts[0][1:].isdigit():
            parts = parts[1:]
        # прибираємо розширення
        parts[-1] = parts[-1].rsplit(".", 1)[0]
        return "/".join(parts)
    except Exception:
        return url


def add_photo(tire_id: str, photo_type: str, url: str, index: int = 0) -> bool:
    """
    Додає один запис фото в photos-таблицю.

    photo_type: "quick" або "gallery"
    index: порядковий номер для gallery-фото (1, 2, 3...), для quick = 0
    """
    try:
        sheet = _get_sheet()
        cloudinary_id = _cloudinary_id_from_url(url)

        # 8 колонок: A(auto row#) пропускаємо — пишемо B..H
        row = [""] * 8
        row[PCOL_TIRE_ID - 1]       = tire_id
        row[PCOL_TYPE - 1]          = photo_type
        row[PCOL_CLOUDINARY_ID - 1] = cloudinary_id
        row[PCOL_URL - 1]           = url
        row[PCOL_UPLOADED_AT - 1]   = _now()
        row[PCOL_USED_IN_POST - 1]  = "FALSE"
        row[PCOL_INDEX - 1]         = index if photo_type == "gallery" else 0

        sheet.append_row(row, value_input_option="USER_ENTERED")
        logger.info(f"Photos sheet: added {photo_type} for {tire_id} (index={index})")
        return True

    except Exception as e:
        logger.error(f"add_photo error: {e}")
        return False


def get_photos(tire_id: str, photo_type: Optional[str] = None) -> list[dict]:
    """
    Повертає всі фото для tire_id.
    photo_type: "quick" / "gallery" / None (всі)
    Сортування: quick першим, потім gallery за index.
    """
    try:
        sheet = _get_sheet()
        all_rows = sheet.get_all_records(expected_headers=_expected_headers())

        def match(r):
            if str(r.get("Tire_ID", "")).strip() != tire_id:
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
    """Повертає список URL галереї (тільки gallery-фото, відсортовані за Index)"""
    photos = get_photos(tire_id, photo_type="gallery")
    return [p["URL"] for p in photos if p.get("URL")]


def get_quick_url(tire_id: str) -> str:
    """Повертає URL швидкого фото або порожній рядок"""
    photos = get_photos(tire_id, photo_type="quick")
    return photos[0]["URL"] if photos else ""


def get_gallery_count(tire_id: str) -> int:
    """Кількість gallery-фото"""
    return len(get_photos(tire_id, photo_type="gallery"))


def mark_used_in_post(tire_id: str) -> bool:
    """Позначає всі gallery-фото товару як Used_In_Post = TRUE"""
    try:
        sheet = _get_sheet()
        all_rows = sheet.get_all_records(expected_headers=_expected_headers())
        # get_all_records повертає рядки починаючи з row 2
        for i, row in enumerate(all_rows, start=2):
            if (str(row.get("Tire_ID", "")).strip() == tire_id
                    and row.get("Type", "").strip() == "gallery"):
                sheet.update_cell(i, PCOL_USED_IN_POST, "TRUE")
        logger.info(f"Marked gallery photos as used for {tire_id}")
        return True
    except Exception as e:
        logger.error(f"mark_used_in_post error: {e}")
        return False
