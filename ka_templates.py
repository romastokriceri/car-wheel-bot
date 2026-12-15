"""
ka_templates.py
───────────────
Вибір шаблону і рендер німецького тексту для Kleinanzeigen.
Стандартний шаблон не тут: він лишається в post_generator.py.
"""
from __future__ import annotations

from ka_validate import ZUSTAND_OVERALL  # noqa: F401  (тримаємо меню стану в одному місці)

GOOD = "Gut"
WEAR = "Gebrauchsspuren"
NOT_ROAD = "Defekt / nicht straßentauglich"

# Фрази, які заборонені для всього, що не «Gut» (розділ 4 специфікації)
FORBIDDEN = ("wie neu", "sehr guter zustand", "neuwertig", "top zustand")

GRADE_TEXT = {
    "Mängel kosmetisch": "kosmetisch",
    "Mängel mit Funktionseinschränkung": "Nutzung eingeschränkt",
    NOT_ROAD: "nicht für den Straßenverkehr",
}

NOUN_BY_TYPE = {
    "reifen": "Reifen",
    "felgen": "Räder",
    "komplettraeder": "Reifen und Räder",
}

TITLE_MAX = 65


def fit_title(base: str, item_id) -> str:
    """Заголовок + ID в кінці: без нулів на початку і без напису «ID». Максимум 65 символів, ID не обрізається."""
    digits = "".join(ch for ch in str(item_id or "") if ch.isdigit())
    tid = str(int(digits)) if digits else ""
    base = " ".join(base.split())
    if not tid:
        return base[:TITLE_MAX].rstrip()
    room = TITLE_MAX - len(tid) - 1
    if len(base) > room:
        cut = base[:room]
        if base[room] != " " and " " in cut:   # не ріжемо слово посередині
            cut = cut.rsplit(" ", 1)[0]
        base = cut.rstrip(" –-,")
    return f"{base} {tid}"


SPARE_TITLE = "Reserverad {size} {pcd} – {kind_title}"
SPARE_TEXT = [
    "{noun} {size} auf {felgenart}.",
    "Lochkreis {pcd}, ET {et}, Mittenloch {dia}.",
    "Profiltiefe {tread} mm gemessen · DOT {dot}",
    "Zustand: {zustand_text}",
    "Passend für: bitte vorab mit dem Fahrzeugschein prüfen.",
    "{hint}",
    "Abholung in Siegen, Montage über unsere Partnerwerkstatt möglich.",
    "Rückgabe möglich. Artikel-ID: {id}",
]
SPARE_HINT_NOTRAD = "Hinweis: Notrad nur für kurze Strecken, Höchstgeschwindigkeit laut Aufdruck beachten."

DEFECT_TITLE = "{n}x {marke} {size} – mit Mängeln, reduzierter Preis"
DEFECT_TEXT = [
    "Gebrauchte {noun} mit sichtbaren Mängeln, deshalb günstiger.",
    "Mängel: {defects}.",
    "Einstufung: {grade}.",
    "Profiltiefe {tread} mm gemessen · DOT {dot}",
    "Alle Mängel sind auf den Fotos markiert, bitte genau ansehen.",
    "{not_road}Abholung in Siegen. Artikel-ID: {id}",
]
DEFECT_NOT_ROAD_LINE = "Nur als Ersatzteil/Bastlerware, nicht für den Straßenverkehr."


def choose_template(item: dict) -> str:
    """'defect' | 'spare' | 'standard'. Дефекти мають пріоритет над запаскою."""
    zustand = item.get("zustand", GOOD)
    if item.get("defects") or zustand not in (GOOD, WEAR):
        return "defect"
    if item.get("spare"):
        return "spare"
    return "standard"


def find_forbidden(text: str) -> list[str]:
    low = text.lower()
    return [phrase for phrase in FORBIDDEN if phrase in low]


def _check_forbidden(item: dict, *texts: str) -> None:
    if item.get("zustand", GOOD) == GOOD:
        return
    hits = [h for t in texts for h in find_forbidden(t)]
    if hits:
        raise ValueError(f"Заборонені фрази для стану «{item['zustand']}»: {sorted(set(hits))}")


def render_spare(item: dict) -> tuple[str, str]:
    notrad = item.get("spare_kind") == "notrad"
    kind_title = "Notrad" if notrad else "Vollrad"
    noun = "Notrad" if notrad else "Reserverad"
    fields = {
        "size": item["size"],
        "pcd": item["pcd"],
        "kind_title": kind_title,
        "id": item["id"],
        "noun": noun,
        "felgenart": item["felgenart"],
        "et": item["et"],
        "dia": item["dia"],
        "tread": item["tread"],
        "dot": item["dot"],
        "zustand_text": item["zustand_text"],
        "hint": SPARE_HINT_NOTRAD if notrad else "",
    }
    title = fit_title(SPARE_TITLE.format_map(fields), item["id"])
    lines = [line.format_map(fields) for line in SPARE_TEXT if "{hint}" not in line or fields["hint"]]
    text = "\n".join(lines)
    _check_forbidden(item, title, text)
    return title, text


def render_defect(item: dict) -> tuple[str, str]:
    zustand = item["zustand"]
    defects = item.get("defects") or []
    not_road = zustand == NOT_ROAD
    fields = {
        "n": item.get("set_count") or 1,
        "marke": item["marke"],
        "size": item["size"],
        "id": item["id"],
        "noun": NOUN_BY_TYPE.get(item.get("type", "reifen"), "Reifen"),
        "defects": ", ".join(defects) if defects else item.get("free_text", ""),
        "grade": GRADE_TEXT.get(zustand, "kosmetisch"),
        "tread": item["tread"],
        "dot": item["dot"],
        "not_road": (DEFECT_NOT_ROAD_LINE + "\n") if not_road else "",
    }
    title = fit_title(DEFECT_TITLE.format_map(fields), item["id"])
    lines = [line.format_map(fields) for line in DEFECT_TEXT if "{not_road}" not in line or fields["not_road"]]
    text = "\n".join(lines)
    _check_forbidden(item, title, text, item.get("free_text", ""))
    return title, text
