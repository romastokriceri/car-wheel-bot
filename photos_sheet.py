from __future__ import annotations
import logging
import re
from datetime import datetime, timezone
from typing import Optional
import gspread
from google.oauth2.service_account import Credentials
from config import (
    GOOGLE_CREDENTIALS_FILE,
    PHOTOS_SHEET_ID, PHOTOS_SHEET_NAME,
    PCOL_TIRE_ID, PCOL_TYPE, PCOL_CLOUDINARY_ID,
    PCOL_URL, PCOL_UPLOADED_AT, PCOL_USED_IN_POST, PCOL_INDEX, PCOL_KA_READY,
    PHOTOS_FIRST_DATA_ROW_MIN,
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

_PUBLIC_ID_RE = re.compile(r"^tires/(\d+)/\d+_(quick|\d+)$", re.IGNORECASE)


def _norm_tid(raw) -> str:
    s = str(raw or "").strip()
    if not s or s.lower() in ("tire_id", "id"):
        return ""
    return s.zfill(4) if s.isdigit() else s


def _get_all_records_positional(sheet: gspread.Worksheet) -> list[dict]:
    """
    Заміна gspread.get_all_records(expected_headers=...), яка не залежить
    від тексту в рядку 1 таблиці. Бере всі значення, пропускає порожні /
    заголовкові рядки, і для кожного data-рядка будує dict за PCOL_*.
    """
    values = sheet.get_all_values()
    if not values:
        return []

    records = []
    for sheet_row, row in enumerate(values, start=1):
        record = {}
        for col, name in _HEADERS_BY_COL.items():
            idx = col - 1  # PCOL_* — 1-based номер колонки (A=1)
            record[name] = row[idx] if idx < len(row) else ""
        tid = _norm_tid(record.get("Tire_ID"))
        if not tid:
            continue
        record["Tire_ID"] = tid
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
        tid = _norm_tid(tire_id)

        # Пишемо починаючи з колонки B (PCOL_TIRE_ID=2).
        # append_row + value_range_option вказує стартову колонку явно,
        # щоб не покладатись на leading empty strings.
        row = [
            tid,                                      # B — Tire_ID
            photo_type,                               # C — Type
            cloudinary_id,                            # D — Cloudinary_ID
            url,                                      # E — URL
            _now(),                                   # F — Uploaded_At
            "FALSE",                                  # G — Used_In_Post
            index if photo_type == "gallery" else 0,  # H — Index
            "TRUE" if ka_ready else "FALSE",          # I — KA_Ready
        ]

        # Наступний рядок після останнього Tire_ID, але ніколи вище мінімуму даних
        # і ніколи рядок 1 (службовий / порожній).
        col_vals = sheet.col_values(PCOL_TIRE_ID)
        next_row = max(len(col_vals) + 1, PHOTOS_FIRST_DATA_ROW_MIN)
        # Якщо колонка порожня / лише заголовок — все одно не пишемо в 1–2
        if next_row < PHOTOS_FIRST_DATA_ROW_MIN:
            next_row = PHOTOS_FIRST_DATA_ROW_MIN
        start_cell = f"B{next_row}"
        end_cell   = f"I{next_row}"
        sheet.update(
            range_name=f"{start_cell}:{end_cell}",
            values=[row],
            value_input_option="USER_ENTERED",
        )
        logger.info(f"Photos sheet: added {photo_type} for {tid} (index={index})")
        return True

    except Exception as e:
        logger.error(f"add_photo error: {e}")
        return False


def add_photos_batch(items: list) -> int:
    """
    Додає кілька фото одним запитом до Google Sheets.

    items: [(tire_id, photo_type, url, index, ka_ready), ...]
    Повертає кількість записаних рядків (0 при помилці).
    """
    if not items:
        return 0
    try:
        sheet = _get_sheet()
        now = _now()
        rows = []
        for tire_id, photo_type, url, index, ka_ready in items:
            rows.append([
                _norm_tid(tire_id),
                photo_type,
                _cloudinary_id_from_url(url),
                url,
                now,
                "FALSE",
                index if photo_type == "gallery" else 0,
                "TRUE" if ka_ready else "FALSE",
            ])
        col_vals = sheet.col_values(PCOL_TIRE_ID)
        next_row = max(len(col_vals) + 1, PHOTOS_FIRST_DATA_ROW_MIN)
        end_row = next_row + len(rows) - 1
        sheet.update(
            range_name=f"B{next_row}:I{end_row}",
            values=rows,
            value_input_option="USER_ENTERED",
        )
        logger.info(
            "Photos sheet: added %s rows for %s (batch, rows %s-%s)",
            len(rows), _norm_tid(items[0][0]), next_row, end_row,
        )
        return len(rows)
    except Exception as e:
        logger.error(f"add_photos_batch error: {e}")
        return 0


def get_photos(tire_id: str, photo_type: Optional[str] = None) -> list[dict]:
    """
    Повертає всі фото для tire_id.
    photo_type: "quick" / "gallery" / None (всі)
    Сортування: quick першим, потім gallery за index.
    """
    tid = _norm_tid(tire_id)
    try:
        sheet = _get_sheet()
        all_rows = _get_all_records_positional(sheet)

        def match(r):
            if _norm_tid(r.get("Tire_ID")) != tid:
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
    tid = _norm_tid(tire_id)
    try:
        sheet = _get_sheet()
        all_rows = _get_all_records_positional(sheet)
        for row in all_rows:
            if (_norm_tid(row.get("Tire_ID")) == tid
                    and row.get("Type", "").strip() == "gallery"):
                sheet.update_cell(int(row["_row"]), PCOL_USED_IN_POST, "TRUE")
        logger.info(f"Marked gallery photos as used for {tid}")
        return True
    except Exception as e:
        logger.error(f"mark_used_in_post error: {e}")
        return False


def clear_photos_for_tire(tire_id: str) -> int:
    """
    Видаляє всі рядки Photos для tire_id (знизу вгору).
    Повертає кількість видалених рядків.
    """
    tid = _norm_tid(tire_id)
    try:
        sheet = _get_sheet()
        all_rows = _get_all_records_positional(sheet)
        rows_to_delete = sorted(
            (
                int(r["_row"])
                for r in all_rows
                if _norm_tid(r.get("Tire_ID")) == tid
            ),
            reverse=True,
        )
        for row_num in rows_to_delete:
            sheet.delete_rows(row_num)
        if rows_to_delete:
            logger.info(f"Photos sheet: cleared {len(rows_to_delete)} rows for {tid}")
        return len(rows_to_delete)
    except Exception as e:
        logger.error(f"clear_photos_for_tire error: {e}")
        return 0


def get_photo_coverage() -> dict[str, dict]:
    """
    Індекс по Photos-аркушу: типи / KA_Ready (Cloudinary — джерело наявності файлів).
    {"0082": {"has_quick": True, "gallery_count": 3, "ka_ready": 3}, ...}
    """
    index: dict[str, dict] = {}
    try:
        for row in _get_all_records_positional(_get_sheet()):
            tid = _norm_tid(row.get("Tire_ID"))
            if not tid or not tid.isdigit():
                continue
            entry = index.setdefault(
                tid, {"has_quick": False, "gallery_count": 0, "ka_ready": 0}
            )
            ptype = (row.get("Type") or "").strip()
            ka_raw = str(row.get("KA_Ready") or "").strip().upper()
            # TRUE / розміри 1600x1200 (старі рядки з колонкою Width/Height)
            ka = ka_raw in ("TRUE", "1", "YES") or ka_raw in ("1600X1200", "1600×1200")
            if ptype == "quick":
                entry["has_quick"] = True
            elif ptype == "gallery":
                entry["gallery_count"] += 1
                if ka:
                    entry["ka_ready"] += 1
    except Exception as e:
        logger.error(f"get_photo_coverage error: {e}")
    return index


def _find_header_row(values: list[list]) -> int:
    """1-based номер рядка з Tire_ID у колонці B; якщо немає — 1."""
    for i, row in enumerate(values):
        cell = row[PCOL_TIRE_ID - 1] if len(row) >= PCOL_TIRE_ID else ""
        if str(cell).strip().lower() in ("tire_id", "tire id"):
            return i + 1
    return 1


def _parse_cloudinary_resource(resource: dict) -> list | None:
    """public_id → рядок Photos [Tire_ID..KA_Ready] або None."""
    public_id = str(resource.get("public_id") or "")
    m = _PUBLIC_ID_RE.match(public_id)
    if not m:
        return None
    tire_id = m.group(1).zfill(4)
    suffix = m.group(2)
    photo_type = "quick" if suffix.lower() == "quick" else "gallery"
    index = 0 if photo_type == "quick" else int(suffix)

    created = resource.get("created_at") or ""
    if created:
        # 2026-05-26T20:45:12Z → 2026-05-26 20:45
        created = created.replace("T", " ")[:16]

    w = int(resource.get("width") or 0)
    h = int(resource.get("height") or 0)
    ka_ready = "TRUE" if (w == 1600 and h == 1200) else "FALSE"

    return [
        tire_id,
        photo_type,
        public_id,
        resource.get("secure_url") or "",
        created,
        "FALSE",  # Used_In_Post — підставимо зі старого аркуша нижче
        index,
        ka_ready,
    ]


def sync_photos_from_cloudinary(resources: list[dict]) -> dict:
    """
    Повний перезапис аркуша Photos з Cloudinary (як Apps Script syncPhotosFromCloudinary).
    - Tire_ID завжди 4 цифри
    - KA_Ready з розмірів 1600×1200
    - Used_In_Post зберігається за Cloudinary_ID, якщо рядок уже був
    Повертає {"written": N, "skipped": N, "preserved_used": N}.
    """
    sheet = _get_sheet()
    values = sheet.get_all_values()
    header_row = _find_header_row(values)
    first_data = header_row + 1

    # Зберігаємо Used_In_Post зі старих рядків
    used_by_id: dict[str, str] = {}
    for row in _get_all_records_positional(sheet):
        cid = str(row.get("Cloudinary_ID") or "").strip()
        used = str(row.get("Used_In_Post") or "").strip().upper()
        if cid and used in ("TRUE", "1", "YES"):
            used_by_id[cid] = "TRUE"

    parsed: list[list] = []
    skipped = 0
    preserved = 0
    for res in resources:
        row = _parse_cloudinary_resource(res)
        if not row:
            skipped += 1
            continue
        cid = row[2]
        if used_by_id.get(cid) == "TRUE":
            row[5] = "TRUE"
            preserved += 1
        parsed.append(row)

    parsed.sort(key=lambda r: (int(r[0]), 0 if r[1] == "quick" else 1, int(r[6] or 0)))

    # Рядок 1 ніколи не чіпаємо: заголовок мін. 2, дані мін. 3
    if header_row < 2:
        header_row = 2
    first_data = max(header_row + 1, PHOTOS_FIRST_DATA_ROW_MIN)

    last_row = sheet.get_last_row()
    last_col = max(sheet.get_last_column(), PCOL_KA_READY)
    if last_row >= first_data:
        end_a1 = gspread.utils.rowcol_to_a1(last_row, last_col)
        sheet.batch_clear([f"A{first_data}:{end_a1}"])

    header = [
        "Tire_ID", "Type", "Cloudinary_ID", "URL",
        "Uploaded_At", "Used_In_Post", "Index", "KA_Ready",
    ]
    sheet.update(
        range_name=f"B{header_row}:I{header_row}",
        values=[header],
        value_input_option="USER_ENTERED",
    )

    if parsed:
        end_row = first_data + len(parsed) - 1
        sheet.update(
            range_name=f"B{first_data}:I{end_row}",
            values=parsed,
            value_input_option="USER_ENTERED",
        )

    logger.info(
        "Photos sync: wrote %s rows (skipped %s, preserved Used_In_Post %s)",
        len(parsed), skipped, preserved,
    )
    return {
        "written": len(parsed),
        "skipped": skipped,
        "preserved_used": preserved,
        "header_row": header_row,
    }


def normalize_tire_ids_in_sheet() -> int:
    """Масово переписує Tire_ID у формат 0001. Повертає кількість змінених клітинок."""
    sheet = _get_sheet()
    values = sheet.get_all_values()
    updates = []
    for i, row in enumerate(values):
        if len(row) < PCOL_TIRE_ID:
            continue
        raw = str(row[PCOL_TIRE_ID - 1]).strip()
        if not raw or raw.lower() in ("tire_id", "id"):
            continue
        if raw.isdigit() and raw != raw.zfill(4):
            row_num = i + 1
            if row_num < PHOTOS_FIRST_DATA_ROW_MIN:
                continue
            updates.append({
                "range": f"B{row_num}",
                "values": [[raw.zfill(4)]],
            })
    if updates:
        sheet.batch_update(updates, value_input_option="USER_ENTERED")
    logger.info("Photos: normalized %s Tire_ID cells", len(updates))
    return len(updates)
