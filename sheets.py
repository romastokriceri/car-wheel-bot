from __future__ import annotations
import logging
import math
import re
import gspread
from rapidfuzz import fuzz
from typing import Optional
from google.oauth2.service_account import Credentials
from datetime import date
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
    ACCOUNTING_SHEET_NAME,
    SHEET_HEADER_ROW, SHEET_FIRST_DATA_ROW,
)
from brands import canonicalize_brand

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def format_sheet_date(d: date | None = None) -> str:
    """Дати в таблиці: DD.MM.YYYY (напр. 01.06.2026), не ISO."""
    return (d or date.today()).strftime("%d.%m.%Y")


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


def join_felgen_grosse(width: str, zoll: str) -> str:
    """
    Збирає розмір диска у форматі "6.5J x 16" (ширина обода "x" діаметр
    у дюймах) — саме так, як прийнято позначати розмір диска, на відміну
    від join_grosse() (шини, розмір без "x": "195/60 R15C").

    width: ширина обода, як ввів користувач/розпізнав vision — очікується
           вже з літерою "J" (напр. "6.5J"), поле підписане в UI як
           "Ширина (7J)" саме для цього.
    zoll:  діаметр у дюймах, напр. "16".
    """
    width = (width or "").strip()
    zoll = (zoll or "").strip()
    if width and zoll:
        return f"{width} x {zoll}"
    return width or zoll


# ── Google Sheets клієнт ──────────────────────────────────────────────────────

def _get_client() -> gspread.Client:
    creds = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
    return gspread.authorize(creds)


def _get_sheet() -> gspread.Worksheet:
    return _get_client().open_by_key(GOOGLE_SHEETS_ID).worksheet(SHEET_NAME)


def _safe_get_all_rows(sheet: gspread.Worksheet) -> list[dict]:
    """
    Безпечна заміна get_all_records() — не падає на дублікатах заголовків.
    Шукає рядок заголовків з колонкою ID (або Status), не перший «титульний».
    """
    all_values = sheet.get_all_values()
    if not all_values:
        return []

    def _score_header(row: list) -> int:
        cells = [str(c).strip().lower() for c in row if str(c).strip()]
        if not cells:
            return -1
        score = 0
        joined = " ".join(cells)
        if "id" in cells:
            score += 5
        if "status" in cells or "статус" in cells:
            score += 3
        if "marke" in cells or "марка" in cells or "reifen" in cells:
            score += 2
        if "größe" in joined or "grosse" in joined or "preis" in joined:
            score += 1
        return score

    header_idx = None
    best = -1
    # шукаємо в перших 5 рядках
    for i, row in enumerate(all_values[:5]):
        sc = _score_header(row)
        if sc > best:
            best = sc
            header_idx = i
    if header_idx is None or best < 0:
        header_idx = next(
            (i for i, row in enumerate(all_values) if any(str(v).strip() for v in row)),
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
        if any(str(v).strip() for v in row_dict.values()):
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
    raw_felgtyp = pick("Felgentyp", "RType", "Zoll")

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
        "saison":        pick("Saison", "Сезон", "Season"),
        "set":           pick("Set", "Кількість", "Menge"),
        "profil_mm":     pick("Profil", "Ø mm", "Durchschnitt", "Профіль"),
        "felgen":        pick("Felgen"),
        "comment":       pick("Kommentar", "Zustand", "Коментар", "Comment", "Coment"),
        "einkaufspreis": pick("Einkaufspreis", "Закупка"),
        "preis":         pick("Preis", "Ціна", "Price"),
        "client":        pick("Client", "Клієнт"),
        "belastung":     pick("Belastung", "Lastindex", "LI", "Belastungsindex"),
        "geschw":        pick("Geschwindigkeit", "Geschw", "SI", "Geschwindigkeitsindex"),
        "notiz":         pick("Notiz", "Note", "Photo_Folder", "Photo", "Fotos"),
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

def _append_row_no_autodetect(
    sheet: gspread.Worksheet,
    row: list,
    *,
    first_data_row: int = SHEET_FIRST_DATA_ROW,
) -> None:
    """
    Пише новий рядок у явний діапазон A{n}:… — без append_row() (той зсував колонки).

    ВАЖЛИВО: ніколи не пишемо вище first_data_row (зазвичай 3).
    Рядок 1 — службовий, рядок 2 — заголовки. Якщо get_all_values() порожній —
    стартуємо з first_data_row, а не з 1 (раніше лот міг потрапити в рядок 1).
    """
    values = sheet.get_all_values()
    last_occupied = first_data_row - 1  # «нічого» нижче заголовка
    for i in range(first_data_row - 1, len(values)):
        if any(str(c).strip() for c in values[i]):
            last_occupied = i + 1  # 1-based
    next_row = max(last_occupied + 1, first_data_row)

    end_col_a1 = gspread.utils.rowcol_to_a1(1, len(row))
    end_col_letters = "".join(ch for ch in end_col_a1 if ch.isalpha())
    cell_range = f"A{next_row}:{end_col_letters}{next_row}"
    sheet.update(range_name=cell_range, values=[row], value_input_option="USER_ENTERED")
    logger.info("append row → %s!A%s (first_data=%s)", sheet.title, next_row, first_data_row)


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

        values_by_col = {
            # Порожній = «нульовий» статус: «Доступно» ставимо вручну лише після викладки
            FCOL_STATUS:     "",
            FCOL_ID:         felgen_id,
            FCOL_MARKE:      canonicalize_brand(felgen_data.get("felgen_marke") or ""),
            FCOL_MODELL:     felgen_data.get("felgen_modell") or "",
            FCOL_SET:        set_count,
            FCOL_EINKAUF_PR: f"{price},00€" if price else "",
            FCOL_GROSSE:     felgen_data.get("felgen_grosse") or "",
            FCOL_PCD:        felgen_data.get("pcd")           or "",
            FCOL_ET:         felgen_data.get("et")            or "",
            FCOL_ZOLL:       felgen_data.get("zoll")          or "",
            FCOL_DIA:        felgen_data.get("dia")           or "",
            FCOL_LOECHER:    felgen_data.get("loecher")       or "",
            FCOL_EINKAUF_DAT: format_sheet_date(),
        }

        # Повний рядок від колонки A. Пишемо через _append_row_no_autodetect
        # (явний діапазон), а НЕ sheet.append_row() — той дозволяв Sheets API
        # самому вгадувати стартову колонку "таблиці" і при певних збігах
        # зсував запис управо (див. докстрінг _append_row_no_autodetect).
        max_col = max(values_by_col)
        row = [values_by_col.get(col, "") for col in range(1, max_col + 1)]
        _append_row_no_autodetect(sheet, row)
        logger.info(f"Added felgen {felgen_id} to '{FELGEN_SHEET_NAME}' | pcd={felgen_data.get('pcd')!r}")
    except Exception as e:
        logger.error(f"add_felgen error: {e}")


def add_tire(
    vision_data: dict,
    price: str,
    set_count: str,
    tire_id: str | None = None,
    comment: str = "",
) -> str:
    """Додає новий рядок в таблицю Tires починаючи з колонки C."""
    sheet = _get_sheet()
    if tire_id is None:
        tire_id = get_next_id(sheet)

    raw_grosse  = vision_data.get("grosse")    or ""
    raw_felgtyp = vision_data.get("felgentyp") or ""

    if raw_grosse and not raw_felgtyp:
        raw_grosse, raw_felgtyp = split_grosse(raw_grosse)

    comments = [
        str(value).strip()
        for value in (vision_data.get("zustand"), comment)
        if value and str(value).strip()
    ]
    values_by_col = {
        # Порожній = «нульовий» статус: «Доступно» ставимо вручну лише після викладки
        COL_STATUS:       "",
        COL_ID:           tire_id,
        COL_MARKE:        canonicalize_brand(vision_data.get("marke") or ""),
        COL_MODELL:       vision_data.get("modell")    or "",
        COL_GROSSE:       raw_grosse,
        COL_FELGENTYP:    raw_felgtyp,
        COL_DOT:          vision_data.get("dot")       or "",
        COL_SAISON:       vision_data.get("saison")    or "",
        COL_SET:          set_count,
        COL_DURCHSCHNITT: vision_data.get("profil_mm") or "",
        COL_BELASTUNG:    vision_data.get("belastung") or "",
        COL_GESCHW:       vision_data.get("geschw")    or "",
        COL_FELGEN:       "",
        COL_COMMENT:      " | ".join(comments),
        COL_EINKAUF_PR:   "",
        COL_PREIS:        f"{price},00€" if price else "",
        COL_CLIENT:       "",
        COL_EINKAUF_DAT:  format_sheet_date(),
    }

    # Повний рядок від колонки A, запис через явний діапазон
    # (див. докстрінг _append_row_no_autodetect — чому не append_row()).
    max_col = max(values_by_col)
    row = [values_by_col.get(col, "") for col in range(1, max_col + 1)]
    _append_row_no_autodetect(sheet, row)
    logger.info(f"Added tire {tire_id} | grosse={raw_grosse!r} felgentyp={raw_felgtyp!r}")

    # ПРИМІТКА: раніше тут був автовиклик add_felgen(), якщо _is_komplett(vision_data)
    # повертав True. Це дублювало запис у "Диски" — bot.py (гілка item_type ==
    # "komplett") і так явно викликає add_felgen() з правильними felge-даними одразу
    # після add_tire(). Два виклики з однаковим felgen_id = два рядки з тим самим ID
    # у "Диски", і get_felgen_by_id()/пошук могли підхопити невірний (перший,
    # неповний) рядок — звідси "губилися" дані/індекс диска в комплекті. Створення
    # рядка в "Диски" для komplett тепер відповідальність виключно виклику в bot.py.

    return tire_id


# ── Оновлення окремих полів (для /scan) ────────────────────────────────────────

_FIELD_COL_MAP: dict[str, int] = {
    "marke":         COL_MARKE,
    "modell":        COL_MODELL,
    "grosse":        COL_GROSSE,
    "felgentyp":     COL_FELGENTYP,
    "dot":           COL_DOT,
    "saison":        COL_SAISON,
    "set":           COL_SET,
    "profil_mm":     COL_DURCHSCHNITT,
    "felgen":        COL_FELGEN,
    "comment":       COL_COMMENT,
    "einkaufspreis": COL_EINKAUF_PR,
    "preis":         COL_PREIS,
    "client":        COL_CLIENT,
    "verkaufsdatum": COL_VERKAUF_DAT,
    "belastung":     COL_BELASTUNG,
    "geschw":        COL_GESCHW,
}


def update_tire_fields(tire_id: str, updates: dict) -> bool:
    """
    Оновлює вибрані поля ІСНУЮЧОГО запису шини в Tires за ID —
    змінює тільки передані колонки, решта рядка лишається без змін.
    Використовується у /scan, коли ID вже є в базі і бракує лише
    кількох полів (напр. ціни чи профілю).

    updates: dict з ключами як у _FIELD_COL_MAP
             (напр. {"preis": "140", "profil_mm": "6.5"}).
    Порожні/None значення пропускаються. Повертає True при успіху.
    """
    try:
        sheet = _get_sheet()
        numeric = tire_id.lstrip("0") or "0"
        padded = tire_id.zfill(4) if str(tire_id).isdigit() else tire_id
        cell = None
        for cand in (padded, tire_id, numeric):
            found = sheet.find(cand, in_column=COL_ID)
            if found and found.row >= SHEET_FIRST_DATA_ROW:
                cell = found
                break
        if not cell:
            logger.warning(f"update_tire_fields: ID {tire_id} не знайдено в Tires")
            return False

        for field, value in updates.items():
            col = _FIELD_COL_MAP.get(field)
            if not col or value in (None, ""):
                continue
            if field == "preis" and not str(value).rstrip().endswith("€"):
                value = f"{value},00€"
            sheet.update_cell(cell.row, col, value)

        logger.info(f"update_tire_fields: {tire_id} ← {list(updates.keys())}")
        return True
    except Exception as e:
        logger.error(f"update_tire_fields error: {e}")
        return False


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
                "notiz":         g(COL_PHOTO),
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
        felgen_data["felgen_grosse"] = felgen_data.get("grosse") or ""
        felgen_data["lochzahl"] = felgen_data.get("loecher")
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
        combined["lochzahl"]      = felgen_data.get("loecher")
        combined["felgen_grosse"] = felgen_data.get("grosse") or ""
        combined["hat_felgen"]    = True
        
        if not combined.get("preis") and felgen_data.get("preis"):
            combined["preis"] = felgen_data.get("preis")
            
        return combined



# Мапінг українських/розмовних слів → значення в таблиці
_SAISON_ALIASES: dict[str, str] = {
    "зима":     "winter",
    "зимові":   "winter",
    "зимова":   "winter",
    "зимние":   "winter",
    "зимний":   "winter",
    "winter":   "winter",
    "winterreifen": "winter",
    "літо":     "sommer",
    "літні":    "sommer",
    "літня":    "sommer",
    "лето":     "sommer",
    "летние":   "sommer",
    "летняя":   "sommer",
    "летний":   "sommer",
    "sommer":   "sommer",
    "sommerreifen": "sommer",
    "summer":   "sommer",
    "всесезон": "ganzjahres",
    "всесезонні": "ganzjahres",
    "всесезонные": "ganzjahres",
    "ganzjahres": "ganzjahres",
    "ganzjahresreifen": "ganzjahres",
    "all season": "ganzjahres",
    "allseason":  "ganzjahres",
}

_STATUS_ALIASES: dict[str, str] = {
    "продано":   "verkauft",
    "sold":      "verkauft",
    "verkauft":  "verkauft",
    "продан":    "verkauft",
    "доступно":  "lager",
    "склад":     "lager",
    "lager":     "lager",
    "available": "lager",
    "verfügbar": "lager",
    "verfuegbar": "lager",
    "сірий":     "grau",
    "сіре":      "grau",
    "сірі":      "grau",
    "серый":     "grau",
    "серое":     "grau",
    "серые":     "grau",
    "grau":      "grau",
    "gray":      "grau",
    "grey":      "grau",
    "резерв":    "grau",
    "в резерві": "grau",
}


def canon_status(raw: str) -> str:
    """
    Нормалізує статус: Доступно→lager, Сірий→grau, Продано→verkauft.
    Порожнє поле («нульовий» статус до викладки) → "" — НЕ lager.
    """
    s = str(raw or "").strip().lower()
    if not s:
        return ""
    mapped = _STATUS_ALIASES.get(s)
    if mapped:
        return mapped
    if s.startswith("прода"):
        return "verkauft"
    if "сір" in s or "сер" in s or "grau" in s or "grey" in s or "gray" in s or "резерв" in s:
        return "grau"
    if "доступ" in s or "lager" in s:
        return "lager"
    return "other"


def status_label_uk(raw: str) -> str:
    c = canon_status(raw)
    if c == "verkauft":
        return "Продано"
    if c == "grau":
        return "Сірий"
    if c == "lager":
        return "Доступно"
    if c == "pending":
        return "В очікуванні"
    if not c:
        return ""
    return str(raw or "").strip()


def find_size_brand_matches(item_type: str, marke: str, size_full: str, exclude_id: str | None = None) -> list[dict]:
    """
    Попередження про дублікати ("сірий статус"): шукає серед лотів, які ще
    НЕ продані (Tires — для reifen/komplett, Диски — для felge), ті що
    збігаються за маркою + повним розміром. Продані (verkauft) ігноруються
    повністю — вони більше не "зайняті" в цьому розмірі.
    Повертає [{"id":.., "status":"lager"/"grau"/""}], спочатку lager, потім grau,
    потім без статусу.
    """
    marke_n = (marke or "").strip().lower()
    size_n  = (size_full or "").strip().lower().replace(" ", "")
    if not marke_n or not size_n:
        return []

    matches: list[dict] = []
    try:
        if item_type == "felge":
            sheet = _get_client().open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
            for raw in _safe_get_all_rows(sheet):
                r = _normalize_felgen_row(raw)
                if not r["id"] or r["id"] == exclude_id:
                    continue
                r_status = canon_status(r["status"])
                if r_status == "verkauft":
                    continue
                r_size = r["grosse"].strip().lower().replace(" ", "")
                if r["marke"].strip().lower() == marke_n and r_size == size_n:
                    matches.append({"id": r["id"], "status": r_status})
        else:
            sheet = _get_sheet()
            for raw in _safe_get_all_rows(sheet):
                r = _normalize_row(raw)
                if not r["id"] or r["id"] == exclude_id:
                    continue
                r_status = canon_status(r["status"])
                if r_status == "verkauft":
                    continue
                r_size = f"{r['grosse']}{r['felgentyp']}".strip().lower().replace(" ", "")
                if r["marke"].strip().lower() == marke_n and r_size == size_n:
                    matches.append({"id": r["id"], "status": r_status})
    except Exception as e:
        logger.error(f"find_size_brand_matches error: {e}")
        return []

    _rank = {"lager": 0, "grau": 1, "": 2}
    matches.sort(key=lambda m: _rank.get(m["status"], 3))
    return matches


def set_status(item_id: str, status: str) -> bool:
    """
    Пише статус в Tires і/або Диски за ID.
    У таблицю — українські підписи: Доступно / Сірий / Продано.
    Шукає ID з padding і без ("0082" / "82").
    """
    raw = str(item_id or "").strip()
    numeric = raw.lstrip("0") or "0"
    padded = raw.zfill(4) if raw.isdigit() else raw
    candidates = []
    for c in (padded, raw, numeric):
        if c and c not in candidates:
            candidates.append(c)
    label = status_label_uk(status)
    wrote_any = False

    def _find_and_set(sheet, id_col: int, status_col: int) -> bool:
        for cand in candidates:
            # find може знайти збіг у заголовку — пропускаємо рядки < FIRST_DATA
            cells = sheet.findall(cand, in_column=id_col) if hasattr(sheet, "findall") else []
            if not cells:
                cell = sheet.find(cand, in_column=id_col)
                cells = [cell] if cell else []
            for cell in cells:
                if cell and cell.row >= SHEET_FIRST_DATA_ROW:
                    sheet.update_cell(cell.row, status_col, label)
                    return True
        return False

    try:
        sheet = _get_sheet()
        if _find_and_set(sheet, COL_ID, COL_STATUS):
            wrote_any = True
    except Exception as e:
        logger.error(f"set_status (Tires) error: {e}")

    try:
        felgen_sheet = _get_client().open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
        if _find_and_set(felgen_sheet, FCOL_ID, FCOL_STATUS):
            wrote_any = True
    except Exception as e:
        logger.error(f"set_status (Диски) error: {e}")

    if not wrote_any:
        logger.warning(f"set_status: ID {item_id} не знайдено ні в Tires, ні в Диски")
    return wrote_any


# Кирилічні літери, які на вигляд ідентичні латинським і часто потрапляють
# у запит просто тому, що людина набирає на українській розкладці, а автозаміна/
# звичка руки підставляє кирилицю замість латиниці: "16с" замість "16c",
# "р16" замість "r16" і т.д. Без цієї нормалізації такі токени ніколи не
# збігаються з даними (де завжди латиниця), і мовчки випадають з пошуку.
_CYRILLIC_TO_LATIN = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "r", "с": "c", "у": "y", "х": "x",
    "А": "a", "Е": "e", "О": "o", "Р": "r", "С": "c", "У": "y", "Х": "x",
})


def _norm_size(s: str) -> str:
    """
    Прибирає пробіли навколо '/' і між 'r' та числом, щоб порівняння розміру
    не залежало від того, як саме його надрукували в таблиці чи в запиті:
    '225 / 45 R 17', '225/45 R17', '225/45R17' — все стає '225/45 r17'.
    Також зводить кирилічні гомогліфи до латиниці (див. _CYRILLIC_TO_LATIN).
    """
    s = s.lower()
    s = s.translate(_CYRILLIC_TO_LATIN)
    s = re.sub(r"\s*/\s*", "/", s)      # "225 / 45" → "225/45"
    s = re.sub(r"r\s+(\d)", r"r\1", s)  # "r 17"     → "r17"
    return s


def _row_searchable_tires(row: dict) -> str:
    """Збирає пошуковий рядок із сирого рядка таблиці Tires.

    Включає і окремі поля (grosse, felgentyp), і склеєний варіант
    '195/60 r16c' — щоб запит типу 'R16C' або '195/60R16C' знаходився
    незалежно від того, як дані розкладені по колонках.
    """
    grosse = (
        row.get("Größe") or row.get("Grosse") or row.get("Groesse") or
        row.get("Розмір") or ""
    )
    felgtyp = row.get("Felgentyp") or row.get("RType") or row.get("Zoll") or ""
    joined = f"{grosse} {felgtyp}".strip()  # "195/60 R16C" або "195/60R16C"
    status_raw = str(row.get("Status", "") or row.get("Статус", ""))
    return _norm_size(" ".join([
        str(row.get("ID",      "")),
        str(row.get("Marke",   "") or row.get("Марка",  "")),
        str(row.get("Modell",  "") or row.get("Модель", "")),
        str(grosse),
        str(felgtyp),
        str(joined),
        str(row.get("Saison",  "") or row.get("Сезон",  "")),
        status_raw,
        canon_status(status_raw),
        status_label_uk(status_raw),
    ]))


def _row_searchable_felgen(row: dict) -> str:
    """Збирає пошуковий рядок із сирого рядка таблиці Диски."""
    status_raw = str(row.get("Status", "") or row.get("Статус", ""))
    return _norm_size(" ".join([
        str(row.get("ID",     "")),
        str(row.get("Marke",  "") or row.get("Марка",  "")),
        str(row.get("Modell", "") or row.get("Модель", "")),
        str(row.get("Reifen", "")),   # у листі «Диски» марка часто в колонці Reifen (як у _normalize_felgen_row)
        str(row.get("Größe",  "") or row.get("Grosse", "") or row.get("Breite", "")),
        str(row.get("PCD",    "")),
        str(row.get("Zoll",   "")),
        str(row.get("ET",     "")),
        status_raw,
        canon_status(status_raw),
        status_label_uk(status_raw),
    ]))


def _normalize_felgen_row(row: dict) -> dict:
    """Нормалізує сирий рядок із листа Диски у внутрішній формат."""
    def pick(*keys: str) -> str:
        for k in keys:
            v = row.get(k, "")
            if v and str(v).strip():
                return str(v).strip()
        return ""
    return {
        "id":            pick("ID"),
        "status":        pick("Status", "Статус"),
        # у листі «Диски» марка часто в колонці Reifen
        "marke":         pick("Reifen", "Marke", "Марка"),
        "modell":        pick("Modell", "Модель"),
        "grosse":        pick("Größe", "Grosse", "Breite"),
        "pcd":           pick("PCD"),
        "et":            pick("ET"),
        "zoll":          pick("Zoll"),
        "dia":           pick("DIA", "Dia"),
        "loecher":       pick("Löcher", "Loecher", "Locher"),
        "set":           pick("Set", "Menge", "Кількість"),
        "einkaufspreis": pick("Einkaufspreis", "Закупка"),
        "preis":         pick("Verkaufspreis", "Preis", "Ціна"),
        "item_type":     "felgen",
        "saison":        "",
    }


def _normalize_query_token(t: str) -> str:
    """
    Нормалізує один токен запиту:
    - нижній регістр
    - видаляє зайві крапки і пробіли
    - 'r 16' → 'r16', 'r16c' → 'r16c' (без змін)
    """
    return t.strip().lower()


def _expand_query(q_raw: str) -> list[str]:
    """
    Розбиває сирий запит на токени з урахуванням:
    - пробілів, ком, крапок з комою → роздільники
    - слеш (/) — НЕ роздільник (225/55 — єдиний токен)
    - 'R16C' поруч з числом без пробілу: '195/55R16' → ['195/55', 'r16']
    - 'R 16' з пробілом → 'r16' (склеюємо R + число)

    Повертає список токенів у нижньому регістрі.
    """
    # 1. Нижній регістр, прибираємо зайві крапки/коми як роздільники,
    #    і той самий "/"/"r"-нормалайзер, що й на боці даних —
    #    щоб '225 / 45 R 17' і '225/45R17' розбивались однаково.
    raw = _norm_size(q_raw.strip())

    # 2. Спліт по пробілах, комах, крапках з комою (але НЕ по '/')
    parts = [p for p in re.split(r"[\s,;]+", raw) if p]

    tokens: list[str] = []
    i = 0
    while i < len(parts):
        p = parts[i]

        # Склеюємо "r" + "16" або "r" + "16c" якщо йдуть підряд
        if re.fullmatch(r"r", p) and i + 1 < len(parts) and re.fullmatch(r"\d{2,3}[a-z]?", parts[i + 1]):
            tokens.append(p + parts[i + 1])
            i += 2
            continue

        # Розбиваємо "195/55r16" або "195/55r16c" на два токени
        m = re.fullmatch(r"(\d{3}/\d{2})(r\d{2,3}[a-z]*)", p)
        if m:
            tokens.append(m.group(1))   # 195/55
            tokens.append(m.group(2))   # r16c
            i += 1
            continue

        tokens.append(p)
        i += 1

    return tokens


# ── Нечіткий (fuzzy) пошук по токенах ───────────────────────────────────────
# Мінімальний score, нижче якого текстовий (fuzzy) токен вважається взагалі
# не знайденим. Стосується ТІЛЬКИ буквених токенів (бренд/модель/сезон) —
# див. _token_match_score.
_MIN_TOKEN_SCORE = 60
# Текстові токени (бренд/модель) без точного підрядка: допускаємо лише одруки (похожість ≥ 80%).
_MIN_FUZZY_RATIO = 80
# Скільки лотів показуємо у одній видачі пошуку.
MAX_FIND_RESULTS = 10
# Слова, які означають ТИП (диски), а не текст для пошуку в полях — вони не мають
# бути обов'язковими для збігу (ГС додає «felgen» для «з дисками»), а лише підвищують диски.
_FELGEN_QUERY_WORDS = frozenset({
    "felgen", "felge", "диск", "диски", "дисками", "дисків", "диска", "disk", "disks", "wheel", "wheels",
})

_DIGIT_RE   = re.compile(r"\d")
_R_DIAM_RE  = re.compile(r"^r(\d{2,3}[a-z]*)$")


def _token_variants(token: str) -> list[str]:
    """
    Еквівалентні форми одного й того самого числового токена — не fuzzy,
    а точні альтернативи запису. Наприклад "r16" → ["r16", "16"], бо диски
    в таблиці іноді записані без літери 'R' у відповідній колонці.
    """
    variants = [token]
    m = _R_DIAM_RE.match(token)
    if m:
        variants.append(m.group(1))
    return variants


def _token_match_score(token: str, searchable: str) -> float:
    """
    Наскільки добре token знайдений у searchable: 0..100.

    Токени з цифрами (розмір "195/60", діаметр "r16", PCD, ET, DOT, ID) —
    ЛИШЕ точний підрядок (з урахуванням еквівалентних форм типу "r16"/"16").
    Жодного fuzzy для чисел: R16 і R15, 195/60 і 195/65 — це РІЗНІ товари,
    близький rapidfuzz-збіг між ними неприпустимий для складу шин.

    Текстові токени (бренд, модель, сезон) — fuzzy proti кожного слова
    в searchable (rapidfuzz.partial_ratio), толерантно до одруків
    ("контіненталь" → "continental").
    """
    if not token:
        return 0.0
    if _DIGIT_RE.search(token):
        for v in _token_variants(token):
            if v in searchable:
                return 100.0
        return 0.0
    if token in searchable:
        return 100.0
    # Короткі токени (<4 символів) — тільки точний підрядок: fuzzy на них дає випадкові збіги.
    if len(token) < 4:
        return 0.0
    words = searchable.split()
    if not words:
        return 0.0
    best = max(fuzz.ratio(token, w) for w in words)
    return best if best >= _MIN_FUZZY_RATIO else 0.0


def _min_matched_required(tokens: list[str]) -> int:
    """
    Скільки токенів запиту МІНІМУМ мають збігтись, щоб рядок узагалі
    потрапив у видачу. Раніше вистачало matched >= 1 — через це запит
    із 3 токенів розміру ("205 65 16") показував будь-який рядок, де
    випадково знайшовся хоча б один "205" чи "65" (в ціні, ID, PCD...),
    навіть якщо решта розміру геть інша. Тепер вимагаємо, щоб збіглась
    БІЛЬШІСТЬ токенів запиту — це не заважає одруко-толерантному пошуку
    (для запиту з 1-2 токенів поріг лишається 1), але відсікає сміття
    для багатотокенних запитів на кшталт повного розміру шини.
    """
    if not tokens:
        return 0
    # Суворо: до 3 токенів — мають збігтись ВСІ; для довших запитів — всі, крім одного.
    n = len(tokens)
    return n if n <= 3 else n - 1


def _row_match(tokens: list[str], searchable: str) -> tuple[bool, float, int]:
    """
    Оцінює рядок таблиці проти списку токенів запиту.
    Повертає (full_match, total_score, matched_count):
      full_match    — чи знайдені ВСІ токени (з урахуванням fuzzy-порогу)
      total_score   — сума score по токенах (для ранжування)
      matched_count — скільки токенів знайдено хоча б частково
    """
    total = 0.0
    matched = 0
    for t in tokens:
        s = _token_match_score(t, searchable)
        if s >= _MIN_TOKEN_SCORE:
            matched += 1
            total += s
    full_match = matched == len(tokens) and len(tokens) > 0
    return full_match, total, matched


_OUT_OF_STOCK_PHRASES = (
    "немає на складі",
    "нема на складі",
    "нема в наявності",
    "немає в наявності",
    "не в наявності",
    "no stock",
    "out of stock",
    "sold out",
)


def _is_unavailable(norm_row: dict) -> bool:
    """
    True, якщо лот не варто показувати у видачі пошуку: вже проданий
    (Status → verkauft), або в коментарі прямо написано, що його нема на
    складі (напр. "Немає на складі" — вручну проставлена нотатка, окрема
    від офіційного статусу).
    """
    status_norm = canon_status(norm_row.get("status", ""))
    if status_norm == "verkauft":
        return True
    comment = str(norm_row.get("comment", "")).strip().lower()
    if comment and any(phrase in comment for phrase in _OUT_OF_STOCK_PHRASES):
        return True
    return False


def search_tires(query: str) -> list[dict]:
    """
    Пошук по складу: шукає одночасно в Tires і Диски.
    Підтримує: марку, модель, розмір (225/55, R17, R16C), ID, сезон (зима/літо),
    PCD, ET, Zoll для дисків.

    Нечіткий: якщо не всі частини запиту знайдені в рядку буквально (одруки,
    інший формат запису розміру тощо), рядок все одно потрапляє в результат —
    але нижче, ніж повні збіги. Результат відсортований: спочатку рядки, де
    знайшлись ВСІ токени запиту (за спаданням якості збігу), потім часткові
    збіги (за спаданням кількості й якості знайдених токенів).

    Залишена під старою назвою для зворотної сумісності з bot.py.
    """
    q_raw = query.strip().lower()

    # Розкладаємо запит на токени з розумним розбиттям
    tokens = _expand_query(q_raw)

    # Підміна сезонних аліасів на німецькі значення
    normalized_tokens: list[str] = []
    want_felgen = False
    for t in tokens:
        mapped = _SAISON_ALIASES.get(t, _STATUS_ALIASES.get(t, t))
        if mapped in _FELGEN_QUERY_WORDS:
            want_felgen = True   # це тип, а не текст для збігу
            continue
        normalized_tokens.append(mapped)

    if not normalized_tokens and not want_felgen:
        return []

    seen_ids: set[str] = set()
    direct_results: list[dict] = []
    # (full_match, total_score, matched_count, dict) — сортуємо перед поверненням
    scored_results: list[tuple[bool, float, int, dict]] = []
    min_matched = _min_matched_required(normalized_tokens)

    # ── 0. Прямий пошук за ID ────────────────────────────────────────────────
    # Гарантований збіг за номером, незалежно від того, наскільки повно чи
    # акуратно заповнені решта полів рядка (напр. позиції, додані вручну
    # в таблицю, а не через бота). Завжди йде першим у результатах.
    raw_id_query = query.strip().lstrip("#")
    if raw_id_query.isdigit():
        tire_id = raw_id_query.zfill(4)
        try:
            direct = get_tire_by_id(tire_id)
            if direct and direct.get("id") not in seen_ids:
                seen_ids.add(direct.get("id"))
                direct_results.append(direct)
        except Exception as e:
            logger.error(f"search_tires (прямий ID {tire_id}): {e}", exc_info=True)

    # ── 1. Шукаємо в Tires ───────────────────────────────────────────────────
    try:
        sheet = _get_sheet()
        tires_rows = _safe_get_all_rows(sheet) if normalized_tokens else []
        for row in tires_rows:
            searchable = _row_searchable_tires(row)
            full_match, total, matched = _row_match(normalized_tokens, searchable)
            if matched < min_matched:
                continue
            norm = _normalize_row(row)
            rid = norm.get("id", "")
            if rid in seen_ids:
                continue
            if _is_unavailable(norm):
                continue
            seen_ids.add(rid)
            scored_results.append((full_match, total, matched, norm))
    except Exception as e:
        logger.error(f"search_tires (Tires): {e}", exc_info=True)

    # ── 2. Шукаємо в Диски ───────────────────────────────────────────────────
    # Пропускаємо якщо запит суто сезонний (зима/літо) — дисків це не стосується
    season_only = bool(normalized_tokens) and all(t in _SAISON_ALIASES.values() for t in normalized_tokens)
    if not season_only:
        try:
            client = _get_client()
            felgen_sheet = client.open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
            felgen_rows = _safe_get_all_rows(felgen_sheet)
            for row in felgen_rows:
                searchable = _row_searchable_felgen(row)
                full_match, total, matched = _row_match(normalized_tokens, searchable)
                if matched < min_matched:
                    continue
                norm = _normalize_felgen_row(row)
                rid = norm.get("id", "")
                if rid in seen_ids:
                    continue
                if _is_unavailable(norm):
                    continue
                seen_ids.add(rid)
                scored_results.append((full_match, total, matched, norm))
        except Exception as e:
            logger.error(f"search_tires (Диски): {e}", exc_info=True)

    # Сортуємо: повні збіги перші (за спаданням score), потім часткові
    # (за спаданням кількості знайдених токенів, тоді за score).
    def _felgen_boost(item: dict) -> int:
        # «з дисками»: спочатку диски та комплекти, потім решта
        if want_felgen and (item.get("item_type") == "felgen" or item.get("felgen")):
            return 0
        return 1

    scored_results.sort(key=lambda r: (_felgen_boost(r[3]), not r[0], -r[2], -r[1]))
    results = direct_results + [r[3] for r in scored_results]

    logger.info(
        f"search_tires('{query}') → tokens={normalized_tokens} → "
        f"{len(results)} results ({len(scored_results)} fuzzy-scored)"
    )
    return results


_SAISON_EMOJI = {"Sommer": "☀️", "Winter": "❄️", "Ganzjahres": "🌦"}


def _md_escape(text: str) -> str:
    if not text:
        return text
    for ch in ("*", "_", "`", "["):
        text = text.replace(ch, "\\" + ch)
    return text


_STATUS_ICON = {"lager": "✅", "grau": "🩶", "verkauft": "🔴", "pending": "⏳"}


def _status_text(raw: str) -> str:
    """Статус завжди видно: у лотів без статусу пишемо явно, щоб не було запитань."""
    c = canon_status(raw)
    if not c:
        return "⚪ без статусу"
    return f"{_STATUS_ICON.get(c, '▫️')} {_md_escape(status_label_uk(raw))}"


def format_lot_line(t: dict) -> str:
    """
    Один лот — один абзац, завжди в однаковому порядку полів:
      шина:  Марка · DOT · розмір (сезон) · мм профілю · ціна · к-сть · статус · ID
      диск:  Марка · розмір (J, R) · PCD · ET · DIA · ціна · к-сть · статус · ID
    Порожні поля показуємо як «—», щоб бачити, що саме не заповнено.
    """
    def val(key: str, default: str = "—") -> str:
        s = str(t.get(key, "") or "").strip()
        return _md_escape(s) if s else default

    marke = val("marke", "?")
    preis = str(t.get("preis", "") or "").strip()
    price = f"💶 {_md_escape(preis)}" if preis else "💶 —"
    set_n = str(t.get("set", "") or "").strip()
    qty = f"{_md_escape(set_n)} шт" if set_n else "? шт"
    status = _status_text(t.get("status", ""))
    tid = str(t.get("id", "?")).strip() or "?"

    if t.get("item_type") == "felgen":
        width = val("grosse", "")
        zoll = str(t.get("zoll", "") or "").strip()
        size = " ".join(x for x in (width, f"R{_md_escape(zoll)}" if zoll else "") if x) or "—"
        pcd = f"PCD {val('pcd')}"
        et = f"ET{val('et')}"
        dia = f"DIA {_md_escape(str(t['dia']))}" if t.get("dia") else ""
        parts = [f"🔩 *{marke}*", size, pcd, et]
        if dia:
            parts.append(dia)
        parts += [price, qty, status, f"`{tid}`"]
    else:
        size = _md_escape(join_grosse(str(t.get("grosse", "")), str(t.get("felgentyp", "")))) or "—"
        emoji = _SAISON_EMOJI.get(t.get("saison", ""), "")
        profil = str(t.get("profil_mm", "") or "").strip()
        parts = [
            f"🛞 *{marke}*",
            f"DOT {val('dot')}",
            f"{size} {emoji}".strip(),
            f"{_md_escape(profil)} мм" if profil else "— мм",
            price, qty, status, f"`{tid}`",
        ]
    return " · ".join(parts)


def format_find_results(query: str, results: list[dict] | None = None, limit: int = MAX_FIND_RESULTS) -> str:
    """
    Текст відповіді пошуку по складу (той самий формат, що й голосовий пошук).
    Показує не більше `limit` лотів; якщо results=None — викликає search_tires(query).
    """
    if results is None:
        results = search_tires(query)
    safe_query = _md_escape(query)
    if not results:
        return f"❌ *Не знайдено:* `{safe_query}`\n\nСпробуй інший запит."

    total = len(results)
    shown = results[:limit]
    head = f"🔍 *Знайдено {total}* для `{safe_query}`"
    if total > limit:
        head += f" — показую перші {limit}"
    parts = [head + ":"] + [format_lot_line(t) for t in shown]
    if total > limit:
        parts.append(f"_…ще {total - limit}. Уточни запит: розмір, сезон, марку._")
    return "\n\n".join(parts)


_TIRE_SIZE_RE = re.compile(r"(\d{3})\s*/\s*(\d{2})\s*(?:z?r|-)?\s*(\d{2})\s*(c?)", re.IGNORECASE)


def _tire_size_key(text: str):
    """'205/55 R16' → ('205','55','16', False); вантажні 'R16C' мають True на кінці."""
    m = _TIRE_SIZE_RE.search(_norm_size(text or ""))
    if not m:
        return None
    return (m.group(1), m.group(2), m.group(3), bool(m.group(4)))


def find_tires_for_sizes(sizes: list[str]) -> list[dict]:
    """
    Шини зі складу за списком розмірів («205/55 R16»). Продані / «немає на складі» виключаються,
    активні йдуть перед сірими.
    """
    wanted = {k for k in (_tire_size_key(s) for s in sizes) if k}
    if not wanted:
        return []
    try:
        rows = _safe_get_all_rows(_get_sheet())
    except Exception as e:
        logger.error(f"find_tires_for_sizes: {e}", exc_info=True)
        return []
    out: list[dict] = []
    for row in rows:
        norm = _normalize_row(row)
        if not norm.get("id") or _is_unavailable(norm):
            continue
        key = _tire_size_key(join_grosse(norm.get("grosse", ""), norm.get("felgentyp", "")))
        if key in wanted:
            out.append(norm)
    rank = {"lager": 0, "": 1, "pending": 1, "grau": 2}
    out.sort(key=lambda t: rank.get(canon_status(t.get("status", "")), 3))
    return out


def _format_find_results_legacy(query: str, results: list[dict] | None = None) -> str:
    """
    Текст відповіді пошуку по складу (той самий формат, що й кнопка «Пошук»).
    Якщо results=None — викликає search_tires(query).
    """
    if results is None:
        results = search_tires(query)
    safe_query = _md_escape(query)
    if not results:
        return f"❌ *Не знайдено:* `{safe_query}`\n\nСпробуй інший запит."

    is_fuzzy = bool(results[0].get("_fuzzy"))
    if is_fuzzy:
        lines = [f"🤔 *Точного збігу для* `{safe_query}` *нема, можливо ти мав на увазі:*\n"]
    else:
        lines = [f"🔍 *Знайдено {len(results)} шт. для* `{safe_query}`:\n"]

    for t in results:
        tid    = _md_escape(str(t.get("id", "?")))
        marke  = _md_escape(str(t.get("marke", "")))
        modell = _md_escape(str(t.get("modell", "")))
        status = _md_escape(str(t.get("status", "")))
        preis  = _md_escape(str(t.get("preis", "")))

        if t.get("item_type") == "felgen":
            grosse = _md_escape(str(t.get("grosse", "")))
            pcd    = f" | PCD {_md_escape(str(t['pcd']))}" if t.get("pcd") else ""
            et     = f" | ET {_md_escape(str(t['et']))}"   if t.get("et")  else ""
            zoll   = f" | {_md_escape(str(t['zoll']))}\""  if t.get("zoll") else ""
            dia    = f" | DIA {_md_escape(str(t['dia']))}" if t.get("dia") else ""
            set_info = f" | {_md_escape(str(t['set']))}x"  if t.get("set") else ""
            lines.append(
                f"🔩 *#{tid}* — {marke} {modell}\n"
                f"  {grosse}{zoll}{pcd}{et}{dia}{set_info} | 💶 {preis}"
                + (f" | _{status}_" if status else "")
            )
        else:
            grosse    = str(t.get("grosse", ""))
            felgentyp = str(t.get("felgentyp", ""))
            size_full = _md_escape(join_grosse(grosse, felgentyp))
            emoji     = _SAISON_EMOJI.get(t.get("saison", ""), "")
            profil    = f" | {_md_escape(str(t['profil_mm']))}мм" if t.get("profil_mm") else ""
            set_info  = f" | {_md_escape(str(t['set']))}x" if t.get("set") else ""
            lines.append(
                f"*#{tid}* — {marke} {modell}\n"
                f"  {size_full} {emoji}{profil}{set_info} | 💶 {preis}"
                + (f" | _{status}_" if status else "")
            )

    return "\n".join(lines)


def get_recent_tires(limit: int = 10) -> list[dict]:
    """Повертає останні N товарів у нормалізованому форматі."""
    try:
        sheet = _get_sheet()
        all_rows = _safe_get_all_rows(sheet)
        return [_normalize_row(r) for r in all_rows[-limit:][::-1]]
    except Exception as e:
        logger.error(f"get_recent_tires error: {e}")
        return []


def get_all_ids() -> list[str]:
    """
    Повертає ВСІ ID з Tires і Диски (нормалізовані до 4-значного формату,
    напр. "82" → "0082"), без дублікатів, відсортовані. Використовується
    для діагностики (ℹ️ Інфо) — на відміну від get_recent_tires не обрізає
    список, показує геть усе, що є в базі.
    """
    ids: set[str] = set()

    try:
        sheet = _get_sheet()
        for raw in sheet.col_values(COL_ID)[1:]:
            raw = raw.strip()
            if raw.isdigit():
                ids.add(raw.zfill(4))
    except Exception as e:
        logger.error(f"get_all_ids (Tires) error: {e}")

    try:
        client = _get_client()
        felgen_sheet = client.open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
        for raw in felgen_sheet.col_values(FCOL_ID)[1:]:
            raw = raw.strip()
            if raw.isdigit():
                ids.add(raw.zfill(4))
    except Exception as e:
        logger.error(f"get_all_ids (Диски) error: {e}")

    return sorted(ids)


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
            "notiz":         g(FCOL_PHOTO_FOLDER),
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
    """
    Фільтрує диски зі складу за PCD (точний збіг), ET (±5) та Zoll.
    Продані (verkauft) виключаються повністю — вони не "на складі".
    Активні (lager) йдуть перед сірими (grau), щоб спочатку пропонувати
    те, що вже готове до продажу, а не резерв.
    """
    stock = get_felgen_stock()
    result = []
    for f in stock:
        if f.get("PCD", "").strip() != pcd:
            continue
        status_norm = canon_status(f.get("Status", "") or f.get("Статус", ""))
        if status_norm == "verkauft":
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
            f = dict(f)
            f["_status_norm"] = status_norm  # "" = нульовий статус, не lager
            result.append(f)
    _rank = {"lager": 0, "": 1, "grau": 2}
    result.sort(key=lambda f: _rank.get(f["_status_norm"], 3))
    return result


def clear_stale_photo_folder_paths() -> int:
    """
    Чистить застарілі шляхи tires/XXXX у колонці Notiz (U / R),
    щоб поле можна було використовувати для коментарів.
    Не чіпає рядок 1 і рядок заголовків.
    """
    import re
    pat = re.compile(r"^(tires|felgen)/\d+/?$", re.IGNORECASE)
    cleared = 0

    def _clear_col(sheet, col_idx: int, col_letter: str) -> int:
        n = 0
        col = sheet.col_values(col_idx)
        updates = []
        for i, val in enumerate(col):
            row_num = i + 1
            if row_num < SHEET_FIRST_DATA_ROW:
                continue
            if pat.match(str(val).strip()) or str(val).strip() == "F":
                updates.append({"range": f"{col_letter}{row_num}", "values": [[""]]})
        if updates:
            sheet.batch_update(updates, value_input_option="USER_ENTERED")
            n = len(updates)
        return n

    try:
        sheet = _get_sheet()
        cleared += _clear_col(sheet, COL_PHOTO, "U")
    except Exception as e:
        logger.error(f"clear_stale_photo_folder_paths (Tires): {e}")
    try:
        felgen_sheet = _get_client().open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
        cleared += _clear_col(felgen_sheet, FCOL_PHOTO_FOLDER, "R")
    except Exception as e:
        logger.error(f"clear_stale_photo_folder_paths (Диски): {e}")
    if cleared:
        logger.info("Cleared %s stale Photo_Folder path cells → Notiz free", cleared)
    # Перейменовуємо заголовок Photo_Folder → Notiz у рядку заголовків (не в рядку 1)
    try:
        sheet = _get_sheet()
        headers = sheet.row_values(SHEET_HEADER_ROW)
        if len(headers) >= COL_PHOTO:
            h = str(headers[COL_PHOTO - 1]).strip().lower()
            if h in ("photo_folder", "photo", "fotos"):
                sheet.update_cell(SHEET_HEADER_ROW, COL_PHOTO, "Notiz")
    except Exception as e:
        logger.warning("rename Tires Photo_Folder header: %s", e)
    try:
        felgen_sheet = _get_client().open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
        headers = felgen_sheet.row_values(SHEET_HEADER_ROW)
        if len(headers) >= FCOL_PHOTO_FOLDER:
            h = str(headers[FCOL_PHOTO_FOLDER - 1]).strip().lower()
            if h in ("photo_folder", "photo", "fotos"):
                felgen_sheet.update_cell(SHEET_HEADER_ROW, FCOL_PHOTO_FOLDER, "Notiz")
    except Exception as e:
        logger.warning("rename Диски Photo_Folder header: %s", e)
    return cleared


def _normalize_id(raw) -> str:
    rid = str(raw or "").strip()
    if not rid:
        return ""
    return rid.zfill(4) if rid.isdigit() else rid


def _looks_like_tire(r: dict) -> bool:
    """Чи рядок Tires схожий на шину (а не порожній/помилковий дубль диска)."""
    g = str(r.get("grosse") or "")
    if re.search(r"\d{3}\s*/\s*\d{2}", g):
        return True
    ft = str(r.get("felgentyp") or "")
    if re.search(r"R\s*\d{2}", ft, re.IGNORECASE):
        return True
    if str(r.get("saison") or "").strip():
        return True
    if str(r.get("dot") or "").strip():
        return True
    return False


def get_inventory_lots(include_sold: bool = True) -> list[dict]:
    """
    Усі лоти: Tires + Диски.
    kind:
      - reifen   — лише в Tires (і схоже на шину)
      - komplett — є і в Tires (шина), і в Диски
      - felgen   — лише в Диски, АБО в Диски + «порожній» дубль в Tires
    """
    tires_by_id: dict[str, dict] = {}
    felgen_by_id: dict[str, dict] = {}

    try:
        for raw in _safe_get_all_rows(_get_sheet()):
            r = _normalize_row(raw)
            rid = _normalize_id(r.get("id"))
            if not rid:
                continue
            tires_by_id[rid] = r
    except Exception as e:
        logger.error(f"get_inventory_lots (Tires): {e}")

    try:
        felgen_sheet = _get_client().open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
        for raw in _safe_get_all_rows(felgen_sheet):
            r = _normalize_felgen_row(raw)
            rid = _normalize_id(r.get("id"))
            if not rid:
                continue
            felgen_by_id[rid] = r
    except Exception as e:
        logger.error(f"get_inventory_lots (Диски): {e}")

    lots: list[dict] = []
    for rid in sorted(set(tires_by_id) | set(felgen_by_id)):
        t = tires_by_id.get(rid)
        f = felgen_by_id.get(rid)
        tire_ok = bool(t) and _looks_like_tire(t)

        if f and not tire_ok:
            # чистий диск (навіть якщо в Tires випадково є рядок без розміру/сезону)
            src = f
            kind = "felgen"
            st_raw = f.get("status", "")
        elif t and f and tire_ok:
            src = t
            kind = "komplett"
            st_raw = t.get("status") or f.get("status") or ""
            # ціна: з шини, інакше з диска
            if not str(t.get("preis") or "").strip() and f.get("preis"):
                src = dict(t)
                src["preis"] = f.get("preis")
        elif t:
            src = t
            # колонка Felgen заповнена → комплект навіть без рядка в «Диски»
            kind = "komplett" if t.get("felgen") else "reifen"
            st_raw = t.get("status", "")
        else:
            continue

        st = canon_status(st_raw)
        if not include_sold and st == "verkauft":
            continue

        if kind == "felgen":
            grosse = src.get("grosse") or ""
            saison = ""
            marke = src.get("marke")
            modell = src.get("modell")
        else:
            grosse = join_grosse(src.get("grosse", ""), src.get("felgentyp", ""))
            saison = src.get("saison") or ""
            marke = src.get("marke")
            modell = src.get("modell")
            if kind == "komplett" and f:
                if not marke:
                    marke = f.get("marke")
                if not modell:
                    modell = f.get("modell")

        lots.append({
            "id": rid,
            "status": st,
            "status_label": status_label_uk(st_raw),
            "kind": kind,
            "marke": marke,
            "modell": modell,
            "grosse": grosse,
            "saison": saison,
            "preis": src.get("preis") or (f.get("preis") if f else ""),
            "einkaufspreis": src.get("einkaufspreis") or (f.get("einkaufspreis") if f else ""),
        })

    return lots


def _parse_preis_num(raw) -> float:
    """'250,00€' / '250' / 250 → float; порожнє → 0."""
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).strip().replace("€", "").replace(" ", "").replace(",", ".")
    s = re.sub(r"[^\d.]", "", s)
    if not s:
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def _is_winter_saison(raw: str, marke: str = "", modell: str = "") -> bool:
    blob = " ".join([str(raw or ""), str(marke or ""), str(modell or "")]).strip().lower()
    if not blob:
        return False
    # aliases з пошуку
    for token in re.split(r"[\s,/|_-]+", blob):
        if _SAISON_ALIASES.get(token) == "winter":
            return True
    if any(k in blob for k in (
        "winter", "зима", "зимов", "зимн", "winterreifen", "wintercontact",
        "winterreifen", "м+s", "m+s", "m&s",
    )):
        return True
    return False


def get_winter_top_by_price(include_sold: bool = False) -> list[dict]:
    """
    Зимові лоти (шини/комплекти) від найвищої Preis до найнижчої.
    Без проданих за замовчуванням. Чисті диски пропускаємо.
    """
    out: list[dict] = []
    for lot in get_inventory_lots(include_sold=include_sold):
        if lot.get("kind") == "felgen":
            continue
        if not _is_winter_saison(lot.get("saison", ""), lot.get("marke", ""), lot.get("modell", "")):
            continue
        if not include_sold and lot.get("status") == "verkauft":
            continue
        item = dict(lot)
        item["preis_num"] = _parse_preis_num(lot.get("preis"))
        out.append(item)
    out.sort(key=lambda x: (-x["preis_num"], x.get("id") or ""))
    logger.info("get_winter_top_by_price → %s шт.", len(out))
    return out


def get_stock_stats() -> dict:
    """
    Статистика складу з Tires (+ унікальні диски без шини з листа «Диски»).
    «Доступно» → lager, «Сірий» → grau, «Продано» → verkauft.
    """
    stats = {
        "total": 0,
        "lager": 0,
        "grau": 0,
        "verkauft": 0,
        "empty": 0,
        "other": 0,
        "komplett": 0,
        "reifen": 0,
        "felgen_only": 0,
        "grau_items": [],
        "active_ids": [],  # не продані — для фото-статистики
    }

    for lot in get_inventory_lots(include_sold=True):
        stats["total"] += 1
        st = lot["status"]
        if not st:
            stats["empty"] += 1
        else:
            stats[st] = stats.get(st, 0) + 1
        if lot["kind"] == "komplett":
            stats["komplett"] += 1
        elif lot["kind"] == "felgen":
            stats["felgen_only"] += 1
        else:
            stats["reifen"] += 1
        if st == "grau":
            stats["grau_items"].append(lot)
        if st != "verkauft":
            stats["active_ids"].append(lot["id"])

    return stats


def _get_accounting_sheet() -> gspread.Worksheet:
    ss = _get_client().open_by_key(GOOGLE_SHEETS_ID)
    try:
        return ss.worksheet(ACCOUNTING_SHEET_NAME)
    except Exception:
        ws = ss.add_worksheet(title=ACCOUNTING_SHEET_NAME, rows=2000, cols=6)
        ws.update(
            range_name="A1:F1",
            values=[["Date", "Type", "Item_ID", "Amount", "Note", "Status"]],
        )
        return ws


def add_expense(
    amount: str,
    exp_type: str = "anzeige",
    item_id: str = "",
    note: str = "",
    status: str = "",
) -> bool:
    """
    Витрата на оголошення / буст / закупку.
    Type: anzeige | boost | einkauf | sonstiges
    """
    try:
        ws = _get_accounting_sheet()
        ws.append_row(
            [
                date.today().isoformat(),
                exp_type,
                item_id,
                amount,
                note,
                status,
            ],
            value_input_option="USER_ENTERED",
        )
        return True
    except Exception as e:
        logger.error(f"add_expense error: {e}")
        return False


def list_recent_expenses(limit: int = 15) -> list[dict]:
    try:
        ws = _get_accounting_sheet()
        rows = ws.get_all_values()
        out = []
        for row in rows[1:][-limit:][::-1]:
            padded = row + [""] * 6
            out.append({
                "date": padded[0],
                "type": padded[1],
                "item_id": padded[2],
                "amount": padded[3],
                "note": padded[4],
                "status": padded[5],
            })
        return out
    except Exception as e:
        logger.error(f"list_recent_expenses error: {e}")
        return []

