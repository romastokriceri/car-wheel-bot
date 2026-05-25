from __future__ import annotations
import logging
import gspread
from google.oauth2.service_account import Credentials
from config import (
    # Tires
    GOOGLE_SHEETS_ID, GOOGLE_CREDENTIALS_FILE, SHEET_NAME, ROW_WIDTH,
    COL_ID, COL_MARKE, COL_MODELL, COL_GROSSE, COL_DOT, COL_SAISON,
    COL_SET, COL_DURCHSCHNITT, COL_BELASTUNG, COL_GESCHW,
    COL_FELGEN, COL_COMMENT, COL_PREIS, COL_AK_LINK, COL_PHOTO_FOLDER,
    # Felgen (Диски)
    FELGEN_SHEET_ID, FELGEN_SHEET_NAME,
    FCOL_ID, FCOL_MARKE, FCOL_MODELL, FCOL_SET, FCOL_STANDORT,
    FCOL_PREIS, FCOL_GROSSE, FCOL_PCD, FCOL_ET, FCOL_ZOLL, FCOL_DIA, FCOL_LOCHZAHL,
    FCOL_COMMENT, FCOL_PHOTO_FOLDER,  # ← додано FCOL_COMMENT
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


# ── Клієнт / підключення ──────────────────────────────────────────────────────

def _get_client() -> gspread.Client:
    creds = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
    return gspread.authorize(creds)


def _get_sheet() -> gspread.Worksheet:
    """Аркуш Tires (головна таблиця шин)."""
    return _get_client().open_by_key(GOOGLE_SHEETS_ID).worksheet(SHEET_NAME)


# ── Допоміжні ─────────────────────────────────────────────────────────────────

def _col_letter(n: int) -> str:
    result = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        result = chr(65 + rem) + result
    return result


def _normalize_id(raw: str) -> str:
    """'47' або '0047' → '0047'"""
    s = str(raw).strip()
    return str(int(s)).zfill(4) if s.isdigit() else s


def _parse_et(raw: str) -> str:
    """'IS 24' → 'IS24', '38' → 'ET38', '' → ''"""
    s = str(raw).strip()
    if not s:
        return ""
    if s.upper().startswith("IS"):
        digits = s.upper().replace("IS", "").strip()
        return f"IS{digits}"
    if s.isdigit():
        return f"ET{s}"
    return s


def _parse_dia(raw: str) -> str:
    """
    '70.0mm X 57.1mm' → '70.1 / 57.1'  (зберігаємо обидва значення)
    '57.1' → '57.1'
    """
    s = str(raw).strip()
    if not s:
        return ""
    if "X" in s.upper():
        parts = [p.strip().lower().replace("mm", "").strip() for p in s.upper().split("X")]
        return " / ".join(p for p in parts if p)
    return s.lower().replace("mm", "").strip()


# ── TIRES таблиця ─────────────────────────────────────────────────────────────

def get_next_id(sheet: gspread.Worksheet) -> str:
    all_vals = sheet.col_values(COL_ID)
    numeric = [int(v) for v in all_vals if str(v).strip().isdigit()]
    next_num = (max(numeric) + 1) if numeric else 1
    result = str(next_num).zfill(4)
    logger.info(f"get_next_id → {result}")
    return result


def _build_felgen_str(vision_data: dict) -> str:
    """В колонку Felgen пишемо тільки матеріал: Alufelge / Stahlfelge."""
    if vision_data.get("felgen"):
        return str(vision_data["felgen"])
    if vision_data.get("hat_felgen"):
        return vision_data.get("felgen_material") or "Ja"
    return ""


def add_tire(vision_data: dict, price: str, set_count: str, tire_id: str) -> str:
    sheet = _get_sheet()
    folder_path = f"tires/{tire_id}"
    felgen_str  = _build_felgen_str(vision_data)

    width = COL_PHOTO_FOLDER - COL_ID + 1
    row   = [""] * width

    def cell(col: int) -> int:
        return col - COL_ID

    row[cell(COL_ID)]           = int(tire_id)
    row[cell(COL_MARKE)]        = vision_data.get("marke") or ""
    row[cell(COL_MODELL)]       = vision_data.get("modell") or ""
    row[cell(COL_GROSSE)]       = vision_data.get("grosse") or ""
    row[cell(COL_DOT)]          = vision_data.get("dot") or ""
    row[cell(COL_SAISON)]       = vision_data.get("saison") or ""
    row[cell(COL_SET)]          = set_count
    row[cell(COL_DURCHSCHNITT)] = vision_data.get("profil_mm") or ""
    row[cell(COL_BELASTUNG)]    = vision_data.get("belastung") or ""
    row[cell(COL_GESCHW)]       = vision_data.get("geschw") or ""
    row[cell(COL_FELGEN)]       = felgen_str
    row[cell(COL_COMMENT)]      = vision_data.get("comment") or ""
    row[cell(COL_PREIS)]        = f"{price},00€" if price else ""
    row[cell(COL_PHOTO_FOLDER)] = folder_path

    col_start = _col_letter(COL_ID)
    col_end   = _col_letter(COL_PHOTO_FOLDER)
    next_row  = len(sheet.col_values(COL_ID)) + 1
    range_str = f"{col_start}{next_row}:{col_end}{next_row}"
    sheet.update(range_str, [row], value_input_option="USER_ENTERED")
    logger.info(f"add_tire: {range_str} id={tire_id} felgen='{felgen_str}'")
    return tire_id


def get_tire_by_id(tire_id: str) -> dict | None:
    """Читає рядок з таблиці Tires по ID."""
    try:
        sheet = _get_sheet()
        numeric_id = str(int(tire_id))
        logger.info(f"get_tire_by_id({tire_id}): шукаємо '{numeric_id}' в колонці {COL_ID}")

        # Надійніший пошук через col_values (працює і з числами і з рядками)
        all_ids = sheet.col_values(COL_ID)
        logger.info(f"get_tire_by_id({tire_id}): перші ID в таблиці: {all_ids[1:6]}")

        row_num = None
        for i, val in enumerate(all_ids):
            cleaned = str(val).strip()
            if cleaned in (numeric_id, tire_id):
                row_num = i + 1
                break

        if row_num is None:
            # Fallback через sheet.find
            cell = None
            for val in [numeric_id, tire_id]:
                try:
                    cell = sheet.find(val, in_column=COL_ID)
                    if cell:
                        row_num = cell.row
                        break
                except Exception:
                    continue

        if not row_num:
            logger.warning(f"get_tire_by_id({tire_id}): не знайдено. Перші ID: {all_ids[1:6]}")
            return None

        row_vals = sheet.row_values(row_num)

        def g(col):
            idx = col - 1
            return row_vals[idx] if idx < len(row_vals) else ""

        fmt_id = _normalize_id(g(COL_ID))

        return {
            "id":        fmt_id,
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
            "folder":    g(COL_PHOTO_FOLDER) or f"tires/{fmt_id}",
        }
    except Exception as e:
        logger.error(f"get_tire_by_id({tire_id}): {e}")
        return None


def get_recent_tires(limit: int = 10) -> list[dict]:
    try:
        sheet = _get_sheet()
        all_rows = sheet.get_all_records(
            head=1,
            default_blank="",
            numericise_ignore=["all"],
        )
        valid = [r for r in all_rows if str(r.get("ID", "")).strip().isdigit()]
        return valid[-limit:][::-1]
    except Exception as e:
        logger.error(f"get_recent_tires: {e}")
        return []


# ── FELGEN таблиця (Диски) ────────────────────────────────────────────────────

def _get_felgen_sheet() -> gspread.Worksheet:
    """Аркуш Диски (окремий spreadsheet)."""
    return _get_client().open_by_key(FELGEN_SHEET_ID).worksheet(FELGEN_SHEET_NAME)


def get_next_felge_id(sheet: gspread.Worksheet | None = None) -> str:
    """Повертає наступний ID для таблиці Диски у форматі '0027'."""
    if sheet is None:
        sheet = _get_felgen_sheet()
    all_vals = sheet.col_values(FCOL_ID)
    numeric = [int(v) for v in all_vals if str(v).strip().isdigit()]
    next_num = (max(numeric) + 1) if numeric else 1
    result = str(next_num).zfill(4)
    logger.info(f"get_next_felge_id -> {result}")
    return result


def get_next_global_id() -> str:
    """
    Повертає наступний ID = max(всі ID в Tires, всі ID в Discs) + 1.
    Гарантує унікальність між двома таблицями.
    """
    tire_sheet   = _get_sheet()
    felgen_sheet = _get_felgen_sheet()

    max_id = 0
    for sheet in (tire_sheet, felgen_sheet):
        ids = sheet.col_values(1)[1:]   # перша колонка, пропускаємо заголовок
        for raw in ids:
            try:
                val = int(str(raw).strip())
                if val > max_id:
                    max_id = val
            except (ValueError, TypeError):
                pass

    result = str(max_id + 1).zfill(4)
    logger.info(f"get_next_global_id → {result}")
    return result


def add_felge(data: dict, price: str, set_count: str, felge_id: str) -> str:
    """
    Записує новий рядок у таблицю Диски.
    Пише від FCOL_ID(C=3) до FCOL_PHOTO_FOLDER(O=15).
    Колонки A, B — не чіпаємо.
    Повертає felge_id.
    """
    sheet       = _get_felgen_sheet()
    folder_path = f"felgen/{felge_id}"

    width = FCOL_PHOTO_FOLDER - FCOL_ID + 1
    row   = [""] * width

    def cell(col: int) -> int:
        return col - FCOL_ID

    row[cell(FCOL_ID)]           = int(felge_id)
    row[cell(FCOL_MARKE)]        = data.get("felgen_marke") or data.get("marke") or ""
    row[cell(FCOL_MODELL)]       = data.get("felgen_modell") or data.get("modell") or ""
    row[cell(FCOL_SET)]          = set_count
    row[cell(FCOL_STANDORT)]     = data.get("standort") or ""
    row[cell(FCOL_PREIS)]        = f"{price},00€" if price else ""
    row[cell(FCOL_GROSSE)]       = data.get("grosse") or ""          # I: напр. "7,5J x 17"
    row[cell(FCOL_PCD)]          = data.get("pcd") or ""
    row[cell(FCOL_ET)]           = data.get("et") or ""
    row[cell(FCOL_ZOLL)]         = data.get("zoll") or ""
    row[cell(FCOL_DIA)]          = data.get("dia") or ""
    row[cell(FCOL_LOCHZAHL)]     = data.get("lochzahl") or ""
    row[cell(FCOL_PHOTO_FOLDER)] = folder_path

    col_start = _col_letter(FCOL_ID)
    col_end   = _col_letter(FCOL_PHOTO_FOLDER)
    next_row  = len(sheet.col_values(FCOL_ID)) + 1
    range_str = f"{col_start}{next_row}:{col_end}{next_row}"
    sheet.update(range_str, [row], value_input_option="USER_ENTERED")
    logger.info(f"add_felge: {range_str} id={felge_id} pcd={data.get('pcd')} folder={folder_path}")
    return felge_id


def get_felge_by_id(felge_id: str) -> dict | None:
    """
    Шукає рядок у таблиці 'Диски' по ID.
    Повертає dict з даними дисків або None якщо не знайдено.
    """
    try:
        sheet = _get_felgen_sheet()
        numeric_id = str(int(felge_id))

        cell = None
        for val in [numeric_id, felge_id]:
            try:
                cell = sheet.find(val, in_column=FCOL_ID)
                if cell:
                    break
            except Exception:
                continue

        if not cell:
            logger.info(f"get_felge_by_id({felge_id}): not found in Диски")
            return None

        row_vals = sheet.row_values(cell.row)

        def g(col):
            idx = col - 1
            return row_vals[idx] if idx < len(row_vals) else ""

        fmt_id   = _normalize_id(g(FCOL_ID))
        raw_et   = g(FCOL_ET)
        raw_dia  = g(FCOL_DIA)
        raw_zoll = g(FCOL_ZOLL)
        raw_pcd  = g(FCOL_PCD)

        raw_folder = g(FCOL_PHOTO_FOLDER) if FCOL_PHOTO_FOLDER <= len(row_vals) else ""

        result = {
            "id":           fmt_id,
            "hat_felgen":   True,
            "felgen_marke": g(FCOL_MARKE),
            "felgen_modell":g(FCOL_MODELL),
            "set":          g(FCOL_SET),
            "standort":     g(FCOL_STANDORT),
            "preis":        g(FCOL_PREIS),
            "grosse":       g(FCOL_GROSSE),          # I: ширина диска, напр. "7,5J x 17"
            "pcd":          raw_pcd,
            "et":           _parse_et(raw_et),
            "zoll":         raw_zoll,
            "dia":          _parse_dia(raw_dia),
            "lochzahl":     g(FCOL_LOCHZAHL),
            "comment":      g(FCOL_COMMENT),
            "folder":       raw_folder or f"felgen/{fmt_id}",
        }

        # Будуємо зручний рядок felgen для промпту
        # напр: "Autec KBA 52878 | 18 Zoll | 5x112 | ET35 | DIA 57.1 | 5-Loch"
        parts = []
        if result["felgen_marke"]:
            parts.append(result["felgen_marke"])
        if result["felgen_modell"]:
            parts.append(result["felgen_modell"])
        if raw_zoll:
            parts.append(f"{raw_zoll} Zoll")
        if raw_pcd:
            parts.append(raw_pcd)
        if result["et"]:
            parts.append(result["et"])
        if result["dia"]:
            parts.append(f"DIA {result['dia']}")
        if result["lochzahl"]:
            parts.append(f"{result['lochzahl']}-Loch")

        result["felgen"] = " | ".join(p for p in parts if p)

        logger.info(f"get_felge_by_id({felge_id}): found → {result['felgen']}")
        return result

    except Exception as e:
        logger.error(f"get_felge_by_id({felge_id}): {e}")
        return None


def get_tire_with_felgen(tire_id: str) -> dict | None:
    """
    Головна функція для post_generator.
    1. Читає дані шини з Tires
    2. Перевіряє таблицю Диски по тому ж ID
    3. Якщо диск знайдено — мержить дані (Kompletträder)
    4. Якщо тільки диск (шина порожня) — повертає тільки диск
    5. Якщо тільки шина — повертає шину

    Тип визначається автоматично в post_generator._detect_type()
    """
    tire  = get_tire_by_id(tire_id)
    felge = get_felge_by_id(tire_id)

    if tire and felge:
        # Компл. колеса: мержимо, дані дисків мають пріоритет для felgen-полів
        merged = {**tire}
        merged["hat_felgen"]    = True
        merged["felgen"]        = felge["felgen"]
        merged["grosse"]        = felge.get("grosse") or merged.get("grosse") or ""
        merged["pcd"]           = felge["pcd"]
        merged["et"]            = felge["et"]
        merged["zoll"]          = felge["zoll"]
        merged["dia"]           = felge["dia"]
        merged["lochzahl"]      = felge["lochzahl"]
        merged["felgen_marke"]  = felge["felgen_marke"]
        merged["felgen_modell"] = felge["felgen_modell"]
        # comment: якщо є у дисків і немає у шини — беремо з дисків
        if not merged.get("comment") and felge.get("comment"):
            merged["comment"] = felge["comment"]
        # Якщо прайс у дисків заданий окремо — не перетираємо шинний прайс
        if not merged.get("preis") and felge.get("preis"):
            merged["preis"] = felge["preis"]
        logger.info(f"get_tire_with_felgen({tire_id}): Kompletträder")
        return merged

    if tire:
        logger.info(f"get_tire_with_felgen({tire_id}): Reifen only")
        return tire

    if felge:
        logger.info(f"get_tire_with_felgen({tire_id}): Felgen only")
        return felge

    logger.warning(f"get_tire_with_felgen({tire_id}): not found anywhere")
    return None


def get_recent_felgen(limit: int = 10) -> list[dict]:
    """Повертає останні N записів з таблиці Диски."""
    try:
        sheet = _get_felgen_sheet()
        all_rows = sheet.get_all_records(
            head=1,
            default_blank="",
            numericise_ignore=["all"],
        )
        valid = [r for r in all_rows if str(r.get("ID", "")).strip().isdigit()]
        return valid[-limit:][::-1]
    except Exception as e:
        logger.error(f"get_recent_felgen: {e}")
        return []
