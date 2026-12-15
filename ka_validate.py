"""
ka_validate.py
──────────────
Перевірка лота перед публікацією на Kleinanzeigen. Чиста логіка: без мережі
і без config.py, тому тестується окремо.

Номери колонок аркуша Tires (1-based) дублюють config.py: синхронізувати разом.
  B status, C id, D marke, F grosse, G zoll, H dot, I saison, J set,
  K tread (Durchschnitt), O comment, Q preis
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

TIRE_COLS = {
    "status": 2, "id": 3, "marke": 4, "grosse": 6, "zoll": 7,
    "dot": 8, "saison": 9, "set": 10, "tread": 11, "preis": 17,
}

SIZE_RE = re.compile(r"^\d{3}/\d{2}(?: R?\d{2})?$")
DOT_RE = re.compile(r"^\d{4}$")
SEASONS = {"sommer", "winter", "ganzjahres"}
ALLOWED_STATUS = {"доступно", "lager"}
MIN_TREAD_ROAD_MM = 1.6
MAX_PHOTOS = 10

# Загальна оцінка стану (меню в боті, розділ 4 специфікації)
ZUSTAND_OVERALL = {
    "Gut",
    "Gebrauchsspuren",
    "Mängel kosmetisch",
    "Mängel mit Funktionseinschränkung",
    "Defekt / nicht straßentauglich",
}


@dataclass
class Result:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _cell(row: list, col: int) -> str:
    if col - 1 >= len(row) or row[col - 1] is None:
        return ""
    return str(row[col - 1]).strip()


def parse_price(value) -> float:
    """'80,00€' → 80.0, '1.240,00' → 1240.0, нечитабельне → 0.0."""
    raw = str(value or "").replace("€", "").replace(" ", "")
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return 0.0


def _num(value) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return float(str(value).strip().replace(",", "."))
    except ValueError:
        return None


def row_to_item(row: list) -> dict:
    """Рядок аркуша Tires → словник для validate()."""
    grosse = _cell(row, TIRE_COLS["grosse"])
    zoll_match = re.search(r"\d{2}", _cell(row, TIRE_COLS["zoll"]))
    zoll = int(zoll_match.group(0)) if zoll_match else None

    size = grosse
    if re.fullmatch(r"\d{3}/\d{2}", grosse) and zoll is not None:
        size = f"{grosse} R{zoll}"

    set_raw = _cell(row, TIRE_COLS["set"])
    return {
        "type": "reifen",
        "status": _cell(row, TIRE_COLS["status"]),
        "id": _cell(row, TIRE_COLS["id"]),
        "marke": _cell(row, TIRE_COLS["marke"]),
        "size": size,
        "zoll": zoll,
        "dot": _cell(row, TIRE_COLS["dot"]),
        "saison": _cell(row, TIRE_COLS["saison"]).lower(),
        "set_count": int(set_raw) if set_raw.isdigit() else None,
        "tread": _num(_cell(row, TIRE_COLS["tread"])),
        "price": parse_price(_cell(row, TIRE_COLS["preis"])),
    }


def validate(item: dict, brands: set[str] | None = None, today: date | None = None) -> Result:
    res = Result()
    today = today or date.today()

    if item.get("status", "").lower() not in ALLOWED_STATUS:
        res.errors.append(f"Статус «{item.get('status', '')}»: лот не в статусі «Доступно»")

    if item.get("type", "reifen") == "reifen":
        size = item.get("size", "")
        if not SIZE_RE.match(size):
            res.errors.append(f"Розмір «{size}» не за шаблоном «205/55 R16»")
        if item.get("saison") not in SEASONS:
            res.errors.append("Сезон не визначено (sommer / winter / ganzjahres)")

    zoll = item.get("zoll")
    if zoll is None or not 12 <= zoll <= 24:
        res.errors.append("Діаметр має бути 12–24")

    dot = item.get("dot", "")
    if not dot:
        res.errors.append("DOT відсутній")
    elif dot.isdigit() and len(dot) < 4:
        res.errors.append(f"DOT «{dot}»: втрачено нуль, має бути {dot.zfill(4)} (зберігати як текст)")
    elif not DOT_RE.match(dot):
        res.errors.append(f"DOT «{dot}» має бути 4 цифри, напр. 0320")
    else:
        week, year = int(dot[:2]), 2000 + int(dot[2:])
        if not 1 <= week <= 53 or year > today.year:
            res.errors.append(f"DOT «{dot}»: тиждень 01–53, рік не пізніше {today.year}")

    tread = item.get("tread")
    if tread is None:
        res.errors.append("Протектор не вказано")
    elif not 0 <= tread <= 10:
        res.errors.append("Протектор має бути числом 0–10 мм")
    elif tread < MIN_TREAD_ROAD_MM:
        res.errors.append(
            f"Протектор {tread} мм нижче {MIN_TREAD_ROAD_MM} мм: така шина не публікується"
        )

    if not item.get("price") or item["price"] <= 0:
        res.errors.append("Ціна відсутня або некоректна")

    set_count = item.get("set_count")
    if set_count is None or not 1 <= set_count <= 4:
        res.errors.append("Кількість у наборі має бути 1–4")

    marke = item.get("marke", "")
    if brands is None:
        res.warnings.append("Словник брендів не передано, перевірку марки пропущено")
    elif marke.lower() not in {b.lower() for b in brands}:
        res.errors.append(f"Марка «{marke}» не зі словника (можлива опечатка)")

    photos = item.get("photo_count", 0)
    if photos < 1:
        res.errors.append("Немає фото")
    elif photos > MAX_PHOTOS:
        res.warnings.append(f"Фото {photos}: на Kleinanzeigen беремо перші {MAX_PHOTOS}")

    if item.get("defects") and item.get("flagged_photos", 0) < 1:
        res.errors.append("Є дефекти, але немає фото з позначкою дефектів")

    zustand = item.get("zustand", "")
    if zustand not in ZUSTAND_OVERALL:
        res.errors.append("Стан не вибрано з меню")

    return res
