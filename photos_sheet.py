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
    PCOL_URL, PCOL_UPLOADED_AT, PCOL_USED_IN_POST, PCOL_INDEX, PCOL_KA_READY,
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# ВАЖЛИВО: gspread.get_all_records(expected_headers=...) НЕ підставляє ці
# назви замість реального рядка 1 — він читає реальні заголовки з таблиці і
# лише перевіряє, що кожен рядок з expected_headers вже є серед них. Якщо
# текст у рядку 1 Google Sheets відрізняється (інша назва, регістр, порожня
# клітинка, зсув колонки) — падає "unknown headers". Тому замість покладання
# на текст заголовків у таблиці читаємо сирі значення (get_all_values) і самі
# мапимо колонки за позицією з config.py (PCOL_*).
_HEADERS_BY_COL = {
    PCOL_TIRE_ID:       "Tire_ID",
    PCOL_TYPE:          "Type",
    PCOL_CLOUDINARY_ID: "Cloudinary_ID",
    PCOL_URL:            "URL",
    PCOL_UPLOADED_AT:   "Uploaded_At",
    PCOL_USED_IN_POST:  "Used_In_Post",
    PCOL_INDEX:         "Index",
    PCOL_KA_READY:      "KA_Ready",
}


def _get_all_records_positional(sheet: gspread.Worksheet) -> list[dict]:
    """
    Заміна gspread.get_all_records(expected_headers=...), яка не залежить
    від тексту в рядку 1 таблиці. Бере всі значення (values[0] — рядок
    заголовків, ігнорується), і для кожного наступного рядка будує dict
    {"Tire_ID": ..., "Type": ..., ...} за позиціями колонок з PCOL_*.
    Порожні "хвостові" рядки (без Tire_ID) пропускаються.
    """
    values = sheet.get_all_values()
    if len(values) <= 1:
        return []

    records = []
    for sheet_row, row in enumerate(values[1:], start=2):
        record = {}
        for col, name in _HEADERS_BY_COL.items():
            idx = col - 1  # PCOL_* — 1-based номер колонки (A=1)
            record[name] = row[idx] if idx < len(row) else ""
        if not record.get("Tire_ID"):
            continue
        record["_row"] = sheet_row
        records.append(record)
    return records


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


def add_photo(
    tire_id: str,
    photo_type: str,
    url: str,
    index: int = 0,
    ka_ready: bool = False,
) -> bool:
    """
    Додає один запис фото в photos-таблицю.

    photo_type: "quick" або "gallery"
    index: порядковий номер для gallery-фото (1, 2, 3...), для quick = 0
    """
    try:
        sheet = _get_sheet()
        cloudinary_id = _cloudinary_id_from_url(url)

        # Пишемо починаючи з колонки B (PCOL_TIRE_ID=2).
        # append_row + value_range_option вказує стартову колонку явно,
        # щоб не покладатись на leading empty strings.
        row = [
            tire_id,                                  # B — Tire_ID
            photo_type,                               # C — Type
            cloudinary_id,                            # D — Cloudinary_ID
            url,                                      # E — URL
            _now(),                                   # F — Uploaded_At
            "FALSE",                                  # G — Used_In_Post
            index if photo_type == "gallery" else 0,  # H — Index
            "TRUE" if ka_ready else "FALSE",          # I — KA_Ready
        ]

        next_row = len(sheet.col_values(PCOL_TIRE_ID)) + 1
        start_cell = f"B{next_row}"
        end_cell   = f"I{next_row}"
        sheet.update(f"{start_cell}:{end_cell}", [row], value_input_option="USER_ENTERED")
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
        all_rows = _get_all_records_positional(sheet)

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


def get_photo_coverage() -> dict[str, dict]:
    """
    Індекс по Photos-аркушу: які ID пройшли через бота і чи є галерея / KA.
    {"0082": {"has_quick": True, "gallery_count": 3, "ka_ready": 3}, ...}
    """
    index: dict[str, dict] = {}
    try:
        for row in _get_all_records_positional(_get_sheet()):
            tid = str(row.get("Tire_ID", "")).strip().zfill(4)
            if not tid.isdigit():
                continue
            entry = index.setdefault(
                tid, {"has_quick": False, "gallery_count": 0, "ka_ready": 0}
            )
            ptype = (row.get("Type") or "").strip()
            ka = str(row.get("KA_Ready") or "").strip().upper() in ("TRUE", "1", "YES")
            if ptype == "quick":
                entry["has_quick"] = True
            elif ptype == "gallery":
                entry["gallery_count"] += 1
                if ka:
                    entry["ka_ready"] += 1
    except Exception as e:
        logger.error(f"get_photo_coverage error: {e}")
    return index
    """Позначає всі gallery-фото товару як Used_In_Post = TRUE"""
    try:
        sheet = _get_sheet()
        all_rows = _get_all_records_positional(sheet)
        for row in all_rows:
            if (str(row.get("Tire_ID", "")).strip() == tire_id
                    and row.get("Type", "").strip() == "gallery"):
                sheet.update_cell(int(row["_row"]), PCOL_USED_IN_POST, "TRUE")
        logger.info(f"Marked gallery photos as used for {tire_id}")
        return True
    except Exception as e:
        logger.error(f"mark_used_in_post error: {e}")
        return False


def get_photo_coverage() -> dict[str, dict]:
    """
    Індекс по Photos-аркушу: які ID пройшли через бота і чи є галерея / KA.
    {"0082": {"has_quick": True, "gallery_count": 3, "ka_ready": 3}, ...}
    """
    index: dict[str, dict] = {}
    try:
        for row in _get_all_records_positional(_get_sheet()):
            tid = str(row.get("Tire_ID", "")).strip().zfill(4)
            if not tid.isdigit():
                continue
            entry = index.setdefault(
                tid, {"has_quick": False, "gallery_count": 0, "ka_ready": 0}
            )
            ptype = (row.get("Type") or "").strip()
            ka = str(row.get("KA_Ready") or "").strip().upper() in ("TRUE", "1", "YES")
            if ptype == "quick":
                entry["has_quick"] = True
            elif ptype == "gallery":
                entry["gallery_count"] += 1
                if ka:
                    entry["ka_ready"] += 1
    except Exception as e:
        logger.error(f"get_photo_coverage error: {e}")
    return index
