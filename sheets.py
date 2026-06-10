from __future__ import annotations
import logging
import re
import gspread
from google.oauth2.service_account import Credentials
from config import (
    GOOGLE_SHEETS_ID, GOOGLE_CREDENTIALS_FILE, SHEET_NAME,
    COL_STATUS, COL_ID, COL_MARKE, COL_MODELL, COL_GROSSE, COL_FELGENTYP,
    COL_DOT, COL_SAISON, COL_SET, COL_DURCHSCHNITT,
    COL_BELASTUNG, COL_GESCHW, COL_FELGEN, COL_COMMENT, COL_PREIS,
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

    grosse    → тільки розмір: "195/60"
    felgentyp → тип обода:    "R15C"

    Зворотна сумісність: якщо kolonka Felgentyp порожня, але Größe містить
    повний рядок ("195/60 R15C") — автоматично розбиває через split_grosse().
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
        "id":        pick("ID"),
        "status":    pick("Status", "Статус"),
        "marke":     pick("Marke", "Марка"),
        "modell":    pick("Modell", "Модель"),
        "grosse":    raw_size,
        "felgentyp": raw_felgtyp,
        "dot":       pick("DOT", "Dot"),
        "saison":    pick("Saison", "Сезон"),
        "set":       pick("Set", "Кількість", "Menge"),
        "profil_mm": pick("Profil", "Ø mm", "Durchschnitt", "Профіль"),
        "belastung": pick("LI", "Belastung", "Belastungsindex"),
        "geschw":    pick("SI", "Geschw", "Geschwindigkeit"),
        "comment":   pick("Kommentar", "Zustand", "Коментар", "Comment"),
        "preis":     pick("Preis", "Ціна", "Price"),
    }


# ── ID ────────────────────────────────────────────────────────────────────────

def get_next_id(sheet: gspread.Worksheet) -> str:
    """
    Генерує наступний ID типу 0047.
    Перевіряє ID одночасно в поточному листі (Tires) і в листі 'Диски',
    щоб уникнути дублікатів між таблицями.
    """
    # ID з поточного листа (Tires)
    tires_ids = sheet.col_values(COL_ID)[1:]
    numeric = [int(i) for i in tires_ids if i.strip().isdigit()]

    # ID з листа Диски
    try:
        felgen_sheet = sheet.spreadsheet.worksheet("Диски")
        felgen_ids = felgen_sheet.col_values(COL_ID)[1:]
        numeric += [int(i) for i in felgen_ids if i.strip().isdigit()]
    except Exception as e:
        logger.warning(f"get_next_id: не вдалося прочитати лист 'Диски': {e}")

    next_num = (max(numeric) + 1) if numeric else 1
    return str(next_num).zfill(4)


# ── Запис ─────────────────────────────────────────────────────────────────────

# Колонки аркуша «Диски» (A=1 … P=16)
_D_STATUS   = 2   # B — Status
_D_ID       = 3   # C — ID
_D_REIFEN   = 4   # D — Marke диска
_D_MODELL   = 5   # E — KBA / Modell
_D_SET      = 6   # F — Anzahl im Set
_D_STANDORT = 7   # G — Standort
_D_PREIS    = 8   # H — Preis
_D_GROSSE   = 9   # I — Größe (напр. "7,5J x 17")
_D_PCD      = 10  # J — PCD
_D_ET       = 11  # K — ET
_D_ZOLL     = 12  # L — Zoll
_D_DIA      = 13  # M — DIA
_D_LOECHER  = 14  # N — Anzahl der Löcher
_D_PHOTO    = 15  # O — Photo_Folder
_D_COMMENT  = 16  # P — Kommentar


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
    """
    Додає рядок у лист «Диски».

    Очікувані ключі felgen_data (всі необов'язкові):
        pcd, et, zoll, dia, loecher,
        felgen_marke, felgen_modell, felgen_grosse
    """
    try:
        client = _get_client()
        sheet  = client.open_by_key(GOOGLE_SHEETS_ID).worksheet("Диски")

        # Визначаємо номер наступного рядку по колонці C (ID)
        next_row = len(sheet.col_values(_D_ID)) + 1

        # Дані пишемо явно з колонки C — A і B не чіпаємо (статус не пишемо)
        data = [
            felgen_id,                               # C  — ID
            felgen_data.get("felgen_marke")  or "",  # D  — Reifen (марка диска)
            felgen_data.get("felgen_modell") or "",  # E  — Modell / KBA
            set_count,                               # F  — Anzahl im Set
            "",                                      # G  — Standort (порожньо)
            f"{price},00€" if price else "",         # H  — Preis
            felgen_data.get("felgen_grosse") or "",  # I  — Größe
            felgen_data.get("pcd")           or "",  # J  — PCD
            felgen_data.get("et")            or "",  # K  — ET
            felgen_data.get("zoll")          or "",  # L  — Zoll
            felgen_data.get("dia")           or "",  # M  — DIA
            felgen_data.get("loecher")       or "",  # N  — Anzahl der Löcher
            "",                                      # O  — Photo_Folder (порожньо)
            comment,                                 # P  — Kommentar
        ]

        # Записуємо рівно в діапазон C{next_row}:P{next_row}
        end_col = chr(ord("C") + len(data) - 1)   # = "P"
        sheet.update(
            f"C{next_row}:{end_col}{next_row}",
            [data],
            value_input_option="USER_ENTERED",
        )
        logger.info(f"Added felgen {felgen_id} to 'Диски' row {next_row} | pcd={felgen_data.get('pcd')!r}")
    except Exception as e:
        logger.error(f"add_felgen error: {e}")


def add_tire(vision_data: dict, price: str, set_count: str, tire_id: str | None = None) -> str:
    """
    Додає новий рядок в таблицю Tires починаючи з колонки C.
    A і B (Status dropdown) не чіпаємо — статус виставляється вручну.

    vision_data може містити:
      "grosse"    — тільки розмір ("195/60") або повний рядок ("195/60 R15C")
      "felgentyp" — тип обода ("R15C") — якщо вже розбито Gemini
    Якщо felgentyp відсутній — автоматично розбиває grosse через split_grosse().
    """
    sheet = _get_sheet()
    if tire_id is None:
        tire_id = get_next_id(sheet)

    raw_grosse  = vision_data.get("grosse")    or ""
    raw_felgtyp = vision_data.get("felgentyp") or ""

    if raw_grosse and not raw_felgtyp:
        raw_grosse, raw_felgtyp = split_grosse(raw_grosse)

    # Визначаємо номер наступного рядку по колонці C (ID)
    next_row = len(sheet.col_values(COL_ID)) + 1

    # Пишемо починаючи з C — A і B (Status dropdown) не чіпаємо
    # C=ID  D=Marke  E=Modell  F=Größe  G=Felgentyp  H=DOT  I=Saison
    # J=Set  K=Durchschnitt  L=Belastung  M=Geschw  N=Felgen  O=Comment  P=Preis
    data = [
        tire_id,                                 # C  — ID
        vision_data.get("marke")     or "",      # D  — Marke
        vision_data.get("modell")    or "",      # E  — Modell
        raw_grosse,                              # F  — Größe
        raw_felgtyp,                             # G  — Felgentyp
        vision_data.get("dot")       or "",      # H  — DOT
        vision_data.get("saison")    or "",      # I  — Saison
        set_count,                               # J  — Set
        vision_data.get("profil_mm") or "",      # K  — Durchschnitt
        vision_data.get("belastung") or "",      # L  — Belastung
        vision_data.get("geschw")    or "",      # M  — Geschw
        "",                                      # N  — Felgen (заповнюється окремо для komplett)
        vision_data.get("zustand")   or "",      # O  — Comment
        f"{price},00€" if price else "",         # P  — Preis
    ]

    # C + 14 елементів = C:P
    sheet.update(
        f"C{next_row}:P{next_row}",
        [data],
        value_input_option="USER_ENTERED",
    )
    logger.info(f"Added tire {tire_id} row {next_row} | grosse={raw_grosse!r} felgentyp={raw_felgtyp!r}")

    # ── Якщо комплект — зберігаємо диск у «Диски» з тим самим ID ──────────────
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

def get_tire_by_id(tire_id: str) -> dict | None:
    """Повертає нормалізований dict по ID або None. Шукає і '0039' і '39'."""
    try:
        sheet = _get_sheet()
        numeric = tire_id.lstrip("0") or "0"
        cell = sheet.find(tire_id, in_column=COL_ID) or sheet.find(numeric, in_column=COL_ID)
        if not cell:
            return None
        row_vals = sheet.row_values(cell.row)

        def g(col: int) -> str:
            idx = col - 1
            return row_vals[idx] if idx < len(row_vals) else ""

        raw_grosse  = g(COL_GROSSE)
        raw_felgtyp = g(COL_FELGENTYP)

        # Зворотна сумісність зі старими рядками без колонки Felgentyp
        if raw_grosse and not raw_felgtyp:
            raw_grosse, raw_felgtyp = split_grosse(raw_grosse)

        return {
            "id":        g(COL_ID),
            "status":    g(COL_STATUS),
            "marke":     g(COL_MARKE),
            "modell":    g(COL_MODELL),
            "grosse":    raw_grosse,
            "felgentyp": raw_felgtyp,
            "dot":       g(COL_DOT),
            "saison":    g(COL_SAISON),
            "set":       g(COL_SET),
            "profil_mm": g(COL_DURCHSCHNITT),
            "belastung": g(COL_BELASTUNG),
            "geschw":    g(COL_GESCHW),
            "comment":   g(COL_COMMENT),
            "preis":     g(COL_PREIS),
        }
    except Exception as e:
        logger.error(f"get_tire_by_id error: {e}")
        return None


def search_tires(query: str) -> list[dict]:
    """
    Пошук шин за маркою, моделлю, розміром, типом обода або ID.
    Повертає нормалізовані dict.
    """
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

def get_felgen_stock() -> list[dict]:
    """Читає лист 'Диски' і повертає список дисків зі складу."""
    try:
        client = _get_client()
        sheet  = client.open_by_key(GOOGLE_SHEETS_ID).worksheet("Диски")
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
