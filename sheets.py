from __future__ import annotations
import logging
import gspread
from google.oauth2.service_account import Credentials
from config import (
    GOOGLE_SHEETS_ID, GOOGLE_CREDENTIALS_FILE, SHEET_NAME,
    COL_STATUS, COL_ID, COL_MARKE, COL_MODELL, COL_GROSSE,
    COL_DOT, COL_SAISON, COL_SET, COL_DURCHSCHNITT,
    COL_BELASTUNG, COL_GESCHW, COL_FELGEN, COL_COMMENT, COL_PREIS, COL_AK_LINK,
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# Базова URL для Cloudinary папки (для /info та майбутнього API)
CLOUDINARY_FOLDER_BASE = "tires"


def _get_client() -> gspread.Client:
    creds = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
    return gspread.authorize(creds)


def _get_sheet() -> gspread.Worksheet:
    return _get_client().open_by_key(GOOGLE_SHEETS_ID).worksheet(SHEET_NAME)


def get_next_id(sheet: gspread.Worksheet) -> str:
    """
    Генерує наступний ID: знаходить максимальний існуючий ID + 1.
    Завжди 4-значний з нулями (0001, 0047, 0050).
    """
    ids = sheet.col_values(COL_ID)[1:]  # пропускаємо заголовок
    numeric = []
    for i in ids:
        i = str(i).strip()
        if i.isdigit():
            numeric.append(int(i))
    next_num = (max(numeric) + 1) if numeric else 1
    return str(next_num).zfill(4)


def get_cloudinary_folder_url(tire_id: str) -> str:
    """Повертає посилання на папку в Cloudinary для даного tire_id"""
    return f"{CLOUDINARY_FOLDER_BASE}/{tire_id}"


def add_tire(vision_data: dict, price: str, set_count: str, tire_id: str | None = None) -> str:
    """
    Додає новий рядок в таблицю Tires.
    Якщо tire_id передано — використовує його (уникає race condition).
    Повертає ID.
    """
    sheet = _get_sheet()
    if tire_id is None:
        tire_id = get_next_id(sheet)

    folder_url = get_cloudinary_folder_url(tire_id)

    # Felgen з vision_data
    felgen_info = ""
    if vision_data.get("hat_felgen"):
        parts = []
        if vision_data.get("felgen_grosse"):
            parts.append(vision_data["felgen_grosse"])
        if vision_data.get("felgen_lochkreis"):
            parts.append(vision_data["felgen_lochkreis"])
        if vision_data.get("felgen_einpresstiefe"):
            parts.append(vision_data["felgen_einpresstiefe"])
        if vision_data.get("felgen_material"):
            parts.append(vision_data["felgen_material"])
        felgen_info = " | ".join(parts) if parts else "Ja"

    # 19 колонок A–S
    row = [""] * 19
    row[COL_STATUS - 1]       = "Verfügbar"
    row[COL_ID - 1]           = tire_id
    row[COL_MARKE - 1]        = vision_data.get("marke") or ""
    row[COL_MODELL - 1]       = vision_data.get("modell") or ""
    row[COL_GROSSE - 1]       = vision_data.get("grosse") or ""
    row[COL_DOT - 1]          = vision_data.get("dot") or ""
    row[COL_SAISON - 1]       = vision_data.get("saison") or ""
    row[COL_SET - 1]          = set_count
    row[COL_DURCHSCHNITT - 1] = vision_data.get("profil_mm") or ""
    row[COL_BELASTUNG - 1]    = vision_data.get("belastung") or ""
    row[COL_GESCHW - 1]       = vision_data.get("geschw") or ""
    row[COL_FELGEN - 1]       = felgen_info
    row[COL_COMMENT - 1]      = vision_data.get("comment") or ""
    row[COL_PREIS - 1]        = f"{price},00€" if price else ""
    row[COL_AK_LINK - 1]      = folder_url

    sheet.append_row(row, value_input_option="USER_ENTERED")
    logger.info(f"Added tire {tire_id} to Tires sheet (folder: {folder_url})")
    return tire_id


def get_tire_by_id(tire_id: str) -> dict | None:
    """Повертає дані рядка по ID або None"""
    try:
        sheet = _get_sheet()
        cell = sheet.find(tire_id, in_column=COL_ID)
        if not cell:
            return None
        row_vals = sheet.row_values(cell.row)

        def g(col):
            idx = col - 1
            return row_vals[idx] if idx < len(row_vals) else ""

        return {
            "id":        g(COL_ID),
            "status":    g(COL_STATUS),
            "marke":     g(COL_MARKE),
            "modell":    g(COL_MODELL),
            "grosse":    g(COL_GROSSE),
            "dot":       g(COL_DOT),
            "saison":    g(COL_SAISON),
            "set":       g(COL_SET),
            "profil_mm": g(COL_DURCHSCHNITT),
            "belastung": g(COL_BELASTUNG),
            "geschw":    g(COL_GESCHW),
            "felgen":    g(COL_FELGEN),
            "comment":   g(COL_COMMENT),
            "preis":     g(COL_PREIS),
            "folder":    g(COL_AK_LINK),
        }
    except Exception as e:
        logger.error(f"get_tire_by_id error: {e}")
        return None


def get_recent_tires(limit: int = 10) -> list[dict]:
    """Повертає останні N товарів"""
    try:
        sheet = _get_sheet()
        all_rows = sheet.get_all_records()
        return all_rows[-limit:][::-1]
    except Exception as e:
        logger.error(f"get_recent_tires error: {e}")
        return []
