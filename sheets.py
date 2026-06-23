from __future__ import annotations
import logging
import re
import gspread
from typing import Optional
from google.oauth2.service_account import Credentials
from config import (
    GOOGLE_SHEETS_ID, GOOGLE_CREDENTIALS_FILE, SHEET_NAME, FELGEN_SHEET_NAME,
    COL_STATUS, COL_ID, COL_MARKE, COL_MODELL, COL_GROSSE, COL_FELGENTYP,
    COL_DOT, COL_SAISON, COL_SET, COL_DURCHSCHNITT,
    COL_FELGEN, COL_COMMENT, COL_EINKAUF_PR, COL_PREIS, COL_CLIENT,
    COL_VERKAUF_DAT, COL_EINKAUF_DAT, COL_PHOTO,
    COL_BELASTUNG, COL_GESCHW,
    FCOL_STATUS, FCOL_ID, FCOL_MARKE, FCOL_MODELL, FCOL_SET,
    FCOL_EINKAUF_PR, FCOL_VERKAUF_PR,
    FCOL_GROSSE, FCOL_PCD, FCOL_ET, FCOL_ZOLL, FCOL_DIA, FCOL_LOECHER,
    FCOL_CLIENT, FCOL_VERKAUF_DAT, FCOL_EINKAUF_DAT, FCOL_PHOTO_FOLDER,
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# ── Розбиття/збирання grosse ──────────────────────────────────────────────────

def split_grosse(grosse: str) -> tuple[str, str]:
    """
    Розбиває "195/60 R15C" → ("195/60", "R15C").
    Якщо формат не розпізнано — повертає (grosse, "").
    Приклади:
        "215/55 R17"  → ("215/55", "R17")
        "195/60R15C"  → ("195/60", "R15C")
        "205/55R16"   → ("205/55", "R16")
    """
    grosse = grosse.strip()
    m = re.match(r"^(\d{3}/\d{2})\s*(R\d{2,3}[A-Z]*)$", grosse, re.IGNORECASE)
    if m:
        return m.group(1), m.group(2).upper()
    return grosse, ""


def join_grosse(size: str, felgentyp: str) -> str:
    """Збирає "195/60" + "R15C" → "195/60 R15C". Для відображення і постів."""
    size = (size or "").strip()
    felgentyp = (felgentyp or "").strip()
    if size and felgentyp:
        return f"{size} {felgentyp}"
    return size or felgentyp


# ── Google Sheets клієнт ──────────────────────────────────────────────────────

def _get_client() -> gspread.Client:
    creds = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
    return gspread.authorize(creds)


def _get_sheet() -> gspread.Worksheet:
    return _get_client().open_by_key(GOOGLE_SHEETS_ID).worksheet(SHEET_NAME)


def _safe_get_all_rows(sheet: gspread.Worksheet) -> list[dict]:
    """
    Безпечна заміна get_all_records() — не падає на дублікатах заголовків.
    Знаходить перший непорожній рядок як заголовок.
    Повертає сирі dict з ключами = заголовки таблиці.
    """
    all_values = sheet.get_all_values()
    if not all_values:
        return []
    header_idx = next(
        (i for i, row in enumerate(all_values) if any(v.strip() for v in row)),
        None,
    )
    if header_idx is None:
        return []
    raw_headers = all_values[header_idx]
    seen: dict[str, int] = {}
    headers: list[str] = []
    for h in raw_headers:
        h = h.strip()
        if h in seen:
            seen[h] += 1
            headers.append(f"{h}_{seen[h]}")
        else:
            seen[h] = 1
            headers.append(h)
    rows = []
    for raw_row in all_values[header_idx + 1:]:
        padded = raw_row + [""] * (len(headers) - len(raw_row))
        row_dict = {headers[i]: padded[i] for i in range(len(headers))}
        if any(v.strip() for v in row_dict.values()):
            rows.append(row_dict)
    return rows


def _normalize_row(row: dict) -> dict:
    """
    Перетворює сирий рядок із таблиці (ключі = заголовки Google Sheets)
    на внутрішній формат бота.
    """
    def pick(*keys: str) -> str:
        for k in keys:
            v = row.get(k, "")
            if v and str(v).strip():
                return str(v).strip()
        return ""

    raw_size    = pick("Größe", "Grosse", "Groesse", "Розмір")
    raw_felgtyp = pick("Felgentyp", "RType")

    if raw_size and not raw_felgtyp:
        raw_size, raw_felgtyp = split_grosse(raw_size)

    return {
        "id":            pick("ID"),
        "status":        pick("Status", "Статус"),
        "marke":         pick("Marke", "Марка"),
        "modell":        pick("Modell", "Модель"),
        "grosse":        raw_size,
        "felgentyp":     raw_felgtyp,
        "dot":           pick("DOT", "Dot"),
        "saison":        pick("Saison", "Сезон"),
        "set":           pick("Set", "Кількість", "Menge"),
        "profil_mm":     pick("Profil", "Ø mm", "Durchschnitt", "Профіль"),
        "felgen":        pick("Felgen"),
        "comment":       pick("Kommentar", "Zustand", "Коментар", "Comment"),
        "einkaufspreis": pick("Einkaufspreis", "Закупка"),
        "preis":         pick("Preis", "Ціна", "Price"),
        "client":        pick("Client", "Клієнт"),
    }


# ── ID ────────────────────────────────────────────────────────────────────────

def get_next_id(sheet: gspread.Worksheet) -> str:
    """
    Генерує наступний ID типу 0047.
    Перевіряє ID одночасно в поточному листі (Tires) і в листі 'Диски',
    щоб уникнути дублікатів між таблицями.
    """
    tires_ids = sheet.col_values(COL_ID)[1:]
    numeric = [int(i) for i in tires_ids if i.strip().isdigit()]

    try:
        felgen_sheet = sheet.spreadsheet.worksheet(FELGEN_SHEET_NAME)
        felgen_ids = felgen_sheet.col_values(FCOL_ID)[1:]
        numeric += [int(i) for i in felgen_ids if i.strip().isdigit()]
    except Exception as e:
        logger.warning(f"get_next_id: не вдалося прочитати лист 'Диски': {e}")

    next_num = (max(numeric) + 1) if numeric else 1
    return str(next_num).zfill(4)


# ── Запис ─────────────────────────────────────────────────────────────────────

def _is_komplett(vision_data: dict) -> bool:
    """True якщо vision_data містить дані диска → це комплект шина+диск."""
    return any(vision_data.get(k) for k in ("pcd", "et", "zoll", "dia", "felgen_marke", "felgen_grosse"))


def add_felgen(
    felgen_data: dict,
    price: str,
    set_count: str,
    felgen_id: str,
    comment: str = "",
) -> None:
    """Додає рядок у лист «Диски»."""
    try:
        client = _get_client()
        sheet  = client.open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)

        next_row = len(sheet.col_values(FCOL_ID)) + 1

        values_by_col = {
            FCOL_ID:         felgen_id,
            FCOL_MARKE:      felgen_data.get("felgen_marke")  or "",
            FCOL_MODELL:     felgen_data.get("felgen_modell") or "",
            FCOL_SET:        set_count,
            FCOL_EINKAUF_PR: f"{price},00€" if price else "",
            FCOL_GROSSE:     felgen_data.get("felgen_grosse") or "",
            FCOL_PCD:        felgen_data.get("pcd")           or "",
            FCOL_ET:         felgen_data.get("et")            or "",
            FCOL_ZOLL:       felgen_data.get("zoll")          or "",
            FCOL_DIA:        felgen_data.get("dia")           or "",
            FCOL_LOECHER:    felgen_data.get("loecher")       or "",
        }

        min_col, max_col = min(values_by_col), max(values_by_col)
        row = [values_by_col.get(col, "") for col in range(min_col, max_col + 1)]

        start_a1 = gspread.utils.rowcol_to_a1(next_row, min_col)
        end_a1   = gspread.utils.rowcol_to_a1(next_row, max_col)
        sheet.update(
            f"{start_a1}:{end_a1}",
            [row],
            value_input_option="USER_ENTERED",
        )
        logger.info(f"Added felgen {felgen_id} to '{FELGEN_SHEET_NAME}' row {next_row} | pcd={felgen_data.get('pcd')!r}")
    except Exception as e:
        logger.error(f"add_felgen error: {e}")


def add_tire(vision_data: dict, price: str, set_count: str, tire_id: str | None = None) -> str:
    """Додає новий рядок в таблицю Tires починаючи з колонки C."""
    sheet = _get_sheet()
    if tire_id is None:
        tire_id = get_next_id(sheet)

    raw_grosse  = vision_data.get("grosse")    or ""
    raw_felgtyp = vision_data.get("felgentyp") or ""

    if raw_grosse and not raw_felgtyp:
        raw_grosse, raw_felgtyp = split_grosse(raw_grosse)

    next_row = len(sheet.col_values(COL_ID)) + 1

    values_by_col = {
        COL_ID:           tire_id,
        COL_MARKE:        vision_data.get("marke")     or "",
        COL_MODELL:       vision_data.get("modell")    or "",
        COL_GROSSE:       raw_grosse,
        COL_FELGENTYP:    raw_felgtyp,
        COL_DOT:          vision_data.get("dot")       or "",
        COL_SAISON:       vision_data.get("saison")    or "",
        COL_SET:          set_count,
        COL_DURCHSCHNITT: vision_data.get("profil_mm") or "",
        COL_FELGEN:       "",
        COL_COMMENT:      vision_data.get("zustand")   or "",
        COL_EINKAUF_PR:   "",
        COL_PREIS:        f"{price},00€" if price else "",
        COL_CLIENT:       "",
    }

    min_col, max_col = min(values_by_col), max(values_by_col)
    row = [values_by_col.get(col, "") for col in range(min_col, max_col + 1)]

    start_a1 = gspread.utils.rowcol_to_a1(next_row, min_col)
    end_a1   = gspread.utils.rowcol_to_a1(next_row, max_col)
    sheet.update(
        f"{start_a1}:{end_a1}",
        [row],
        value_input_option="USER_ENTERED",
    )
    logger.info(f"Added tire {tire_id} row {next_row} | grosse={raw_grosse!r} felgentyp={raw_felgtyp!r}")

    if _is_komplett(vision_data):
        logger.info(f"Komplett detected for {tire_id} — saving felgen to 'Диски'")
        add_felgen(
            felgen_data=vision_data,
            price=price,
            set_count=set_count,
            felgen_id=tire_id,
            comment=vision_data.get("zustand") or "",
        )

    return tire_id


# ── Читання ───────────────────────────────────────────────────────────────────

def get_tire_by_id(tire_id: str) -> Optional[dict]:
    """
    Повертає нормалізований dict по ID або None.
    Шукає в Tires та Диски, за потреби об'єднує дані для комплектів.
    Сумісно з Python 3.9.
    """
    tire_data = None
    felgen_data = None

    # 1. Шукаємо в таблиці Tires
    try:
        sheet = _get_sheet()
        numeric = tire_id.lstrip("0") or "0"
        cell = sheet.find(tire_id, in_column=COL_ID) or sheet.find(numeric, in_column=COL_ID)
        if cell:
            row_vals = sheet.row_values(cell.row)

            def g(col: int) -> str:
                idx = col - 1
                return row_vals[idx] if idx < len(row_vals) else ""

            raw_grosse  = g(COL_GROSSE)
            raw_felgtyp = g(COL_FELGENTYP)

            if raw_grosse and not raw_felgtyp:
                raw_grosse, raw_felgtyp = split_grosse(raw_grosse)

            tire_data = {
                "id":            g(COL_ID),
                "status":        g(COL_STATUS),
                "marke":         g(COL_MARKE),
                "modell":        g(COL_MODELL),
                "grosse":        raw_grosse,
                "felgentyp":     raw_felgtyp,
                "dot":           g(COL_DOT),
                "saison":        g(COL_SAISON),
                "set":           g(COL_SET),
                "profil_mm":     g(COL_DURCHSCHNITT),
                "felgen":        g(COL_FELGEN),
                "comment":       g(COL_COMMENT),
                "einkaufspreis": g(COL_EINKAUF_PR),
                "preis":         g(COL_PREIS),
                "client":        g(COL_CLIENT),
                "verkaufsdatum": g(COL_VERKAUF_DAT),
                "einkaufsdatum": g(COL_EINKAUF_DAT),
                "belastung":     g(COL_BELASTUNG),
                "geschw":        g(COL_GESCHW),
            }
    except Exception as e:
        logger.error(f"get_tire_by_id (Tires search) error: {e}")

    # 2. Шукаємо в таблиці Диски (через існуючу функцію)
    try:
        felgen_data = get_felgen_by_id(tire_id)
    except Exception as e:
        logger.error(f"get_tire_by_id (Felgen search) error: {e}")

    # 3. Логіка об'єднання результатів
    if not tire_data and not felgen_data:
        return None

    if tire_data and not felgen_data:
        return tire_data

    if felgen_data and not tire_data:
        # Чистий диск із листа Диски
        felgen_data["felgen_marke"] = felgen_data.get("marke")
        felgen_data["felgen_modell"] = felgen_data.get("modell")
        felgen_data["hat_felgen"] = True
        return felgen_data

    if tire_data and felgen_data:
        # Комплект — об'єднуємо характеристики
        combined = tire_data.copy()
        combined["felgen_marke"]  = felgen_data.get("marke")
        combined["felgen_modell"] = felgen_data.get("modell")
        combined["pcd"]           = felgen_data.get("pcd")
        combined["et"]            = felgen_data.get("et")
        combined["zoll"]          = felgen_data.get("zoll")
        combined["dia"]           = felgen_data.get("dia")
        combined["loecher"]       = felgen_data.get("loecher")
        combined["hat_felgen"]    = True
        
        if not combined.get("preis") and felgen_data.get("preis"):
            combined["preis"] = felgen_data.get("preis")
            
        return combined


def search_tires(query: str) -> list[dict]:
    """Пошук шин за маркою, моделлю, розміром, типом обода або ID."""
    try:
        sheet = _get_sheet()
        all_rows = _safe_get_all_rows(sheet)
        q = query.strip().lower()
        results = []
        for row in all_rows:
            searchable = " ".join([
                str(row.get("Marke",     "")),
                str(row.get("Modell",    "")),
                str(row.get("Größe",     "") or row.get("Grosse", "")),
                str(row.get("Felgentyp", "")),
                str(row.get("ID",        "")),
            ]).lower()
            if q in searchable:
                results.append(_normalize_row(row))
        return results
    except Exception as e:
        logger.error(f"search_tires error: {e}")
        return []


def get_recent_tires(limit: int = 10) -> list[dict]:
    """Повертає останні N товарів у нормалізованому форматі."""
    try:
        sheet = _get_sheet()
        all_rows = _safe_get_all_rows(sheet)
        return [_normalize_row(r) for r in all_rows[-limit:][::-1]]
    except Exception as e:
        logger.error(f"get_recent_tires error: {e}")
        return []


# ── Диски ─────────────────────────────────────────────────────────────────────

def get_felgen_by_id(felgen_id: str) -> Optional[dict]:
    """Повертає dict диска з листа 'Диски' по ID або None."""
    try:
        client = _get_client()
        sheet  = client.open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
        numeric = felgen_id.lstrip("0") or "0"
        cell = sheet.find(felgen_id, in_column=FCOL_ID) or sheet.find(numeric, in_column=FCOL_ID)
        if not cell:
            return None
        row_vals = sheet.row_values(cell.row)

        def g(col: int) -> str:
            idx = col - 1
            return row_vals[idx] if idx < len(row_vals) else ""

        return {
            "id":            g(FCOL_ID),
            "status":        g(FCOL_STATUS),
            "marke":         g(FCOL_MARKE),
            "modell":        g(FCOL_MODELL),
            "grosse":        g(FCOL_GROSSE),
            "pcd":           g(FCOL_PCD),
            "et":            g(FCOL_ET),
            "zoll":          g(FCOL_ZOLL),
            "dia":           g(FCOL_DIA),
            "loecher":       g(FCOL_LOECHER),
            "set":           g(FCOL_SET),
            "einkaufspreis": g(FCOL_EINKAUF_PR),
            "preis":         g(FCOL_VERKAUF_PR),
            "client":        g(FCOL_CLIENT),
            "verkaufsdatum": g(FCOL_VERKAUF_DAT),
            "einkaufsdatum": g(FCOL_EINKAUF_DAT),
            "item_type":     "felgen",
        }
    except Exception as e:
        logger.error(f"get_felgen_by_id error: {e}")
        return None


def get_felgen_stock() -> list[dict]:
    """Читає лист 'Диски' і повертає список дисків зі складу."""
    try:
        client = _get_client()
        sheet  = client.open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
        rows   = _safe_get_all_rows(sheet)
        result = []
        for row in rows:
            r = {k.strip(): v.strip() if isinstance(v, str) else v for k, v in row.items()}
            if not r.get("PCD"):
                continue
            result.append(r)
        return result
    except Exception as e:
        logger.error(f"get_felgen_stock error: {e}")
        return []


def find_felgen_for_car(pcd: str, et_min: int, et_max: int, zoll_list: list[int]) -> list[dict]:
    """Фільтрує диски зі складу за PCD (точний збіг), ET (±5) та Zoll."""
    stock = get_felgen_stock()
    result = []
    for f in stock:
        if f.get("PCD", "").strip() != pcd:
            continue
        try:
            f_et = int(str(f.get("ET", "")).strip())
        except (ValueError, TypeError):
            continue
        try:
            f_zoll = int(str(f.get("Zoll", "")).strip())
        except (ValueError, TypeError):
            continue
        if et_min - 5 <= f_et <= et_max + 5 and f_zoll in zoll_list:
            result.append(f)
    return result
