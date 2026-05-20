from __future__ import annotations
import logging
import gspread
from google.oauth2.service_account import Credentials
from config import (
    GOOGLE_SHEETS_ID, GOOGLE_CREDENTIALS_FILE, SHEET_NAME, ROW_WIDTH,
    COL_STATUS, COL_ID, COL_MARKE, COL_MODELL, COL_GROSSE,
    COL_DOT, COL_SAISON, COL_SET, COL_DURCHSCHNITT,
    COL_BELASTUNG, COL_GESCHW, COL_FELGEN, COL_COMMENT,
    COL_PREIS, COL_MONTAGE, COL_AK_LINK, COL_PHOTO_FOLDER,
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def _get_client() -> gspread.Client:
    creds = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
    return gspread.authorize(creds)


def _get_sheet() -> gspread.Worksheet:
    return _get_client().open_by_key(GOOGLE_SHEETS_ID).worksheet(SHEET_NAME)


def get_next_id(sheet: gspread.Worksheet) -> str:
    """
    Знаходить максимальний числовий ID в колонці C (COL_ID=3),
    пропускає рядок заголовка (рядок 1) і порожні клітинки.
    Повертає наступний у форматі '0049'.
    """
    # col_values повертає список рядків починаючи з рядка 1
    all_vals = sheet.col_values(COL_ID)  # ['ID', '47', '', '48', ...]
    
    numeric = []
    for v in all_vals:
        v = str(v).strip()
        # пропускаємо заголовок і порожні
        if v.isdigit():
            numeric.append(int(v))
    
    next_num = (max(numeric) + 1) if numeric else 1
    result = str(next_num).zfill(4)
    logger.info(f"get_next_id: found IDs {numeric}, next = {result}")
    return result


def add_tire(vision_data: dict, price: str, set_count: str, tire_id: str | None = None) -> str:
    """
    Додає новий рядок в таблицю Tires.
    tire_id має бути вже визначений ДО виклику цієї функції.
    Повертає tire_id.
    """
    sheet = _get_sheet()
    if tire_id is None:
        tire_id = get_next_id(sheet)

    folder_path = f"tires/{tire_id}"

    # Збираємо інфо про диски в один рядок
    felgen_str = _build_felgen_str(vision_data)

    # Рядок з ROW_WIDTH колонок (A..U = 21 колонок)
    row = [""] * ROW_WIDTH
    row[COL_STATUS - 1]       = "Verfügbar"
    row[COL_ID - 1]           = int(tire_id)   # зберігаємо як число (47, 48...)
    row[COL_MARKE - 1]        = vision_data.get("marke") or ""
    row[COL_MODELL - 1]       = vision_data.get("modell") or ""
    row[COL_GROSSE - 1]       = vision_data.get("grosse") or ""
    row[COL_DOT - 1]          = vision_data.get("dot") or ""
    row[COL_SAISON - 1]       = vision_data.get("saison") or ""
    row[COL_SET - 1]          = set_count
    row[COL_DURCHSCHNITT - 1] = vision_data.get("profil_mm") or ""
    row[COL_BELASTUNG - 1]    = vision_data.get("belastung") or ""
    row[COL_GESCHW - 1]       = vision_data.get("geschw") or ""
    row[COL_FELGEN - 1]       = felgen_str
    row[COL_COMMENT - 1]      = vision_data.get("comment") or ""
    row[COL_PREIS - 1]        = f"{price},00€" if price else ""
    row[COL_PHOTO_FOLDER - 1] = folder_path    # колонка U

    sheet.append_row(row, value_input_option="USER_ENTERED")
    logger.info(f"Added tire {tire_id} | folder={folder_path} | felgen='{felgen_str}'")
    return tire_id


def _build_felgen_str(vision_data: dict) -> str:
    """Формує рядок для колонки Felgen з даних vision."""
    # Якщо юзер вручну вписав рядок (через редагування)
    if vision_data.get("felgen"):
        return str(vision_data["felgen"])
    # Якщо Gemini розпізнав деталі дисків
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
        return " | ".join(parts) if parts else "Ja"
    return ""


def get_tire_by_id(tire_id: str) -> dict | None:
    """
    Шукає рядок по ID в колонці C.
    tire_id може бути '0047' або '47' — шукаємо обидва варіанти.
    """
    try:
        sheet = _get_sheet()
        # Пробуємо знайти як число (47) і як рядок з нулями (0047)
        numeric_id = str(int(tire_id))  # '0047' → '47'
        
        cell = None
        for search_val in [numeric_id, tire_id]:
            try:
                cell = sheet.find(search_val, in_column=COL_ID)
                if cell:
                    break
            except Exception:
                continue

        if not cell:
            logger.warning(f"Tire {tire_id} not found in sheet")
            return None

        row_vals = sheet.row_values(cell.row)

        def g(col):
            idx = col - 1
            return row_vals[idx] if idx < len(row_vals) else ""

        raw_id = g(COL_ID)
        formatted_id = str(int(raw_id)).zfill(4) if str(raw_id).strip().isdigit() else raw_id

        return {
            "id":        formatted_id,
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
            "folder":    g(COL_PHOTO_FOLDER) or f"tires/{formatted_id}",
        }
    except Exception as e:
        logger.error(f"get_tire_by_id({tire_id}) error: {e}")
        return None


def get_recent_tires(limit: int = 10) -> list[dict]:
    """Повертає останні N товарів (пропускає порожні рядки)."""
    try:
        sheet = _get_sheet()
        all_rows = sheet.get_all_records(
            head=1,           # заголовки в рядку 1
            default_blank="", # порожні клітинки → ""
            numericise_ignore=["all"],  # не конвертуємо числа — беремо як рядки
        )
        # Фільтруємо рядки де є хоч якийсь ID
        valid = [r for r in all_rows if str(r.get("ID", "")).strip()]
        return valid[-limit:][::-1]
    except Exception as e:
        logger.error(f"get_recent_tires error: {e}")
        return []
