from __future__ import annotations

import re
from typing import Any

from config import KA_CITY, KA_FORM_URL, KA_ZIP
from post_generator import (
    _detect_type,
    kleinanzeigen_description,
    kleinanzeigen_title,
)

KA_CATEGORY_ID = 223  # Autoteile & Reifen → Reifen & Felgen
KA_CATEGORY_NAME = "Autoteile & Reifen → Reifen & Felgen"

_SUBTYPE_HINT = {
    "reifen": "Підтип: PKW Reifen (ohne Felgen)",
    "felgen": "Підтип: PKW Felgen (ohne Reifen)",
    "komplettraeder": "Підтип: PKW Kompletträder",
}


def parse_price_number(val: Any) -> int:
    """'70,00€' / '1.240,00' → 70 / 1240."""
    s = re.sub(r"[^\d,.\-]", "", str(val or "").strip())
    if not s:
        return 0
    if s.count(",") == 1 and s.count(".") >= 1:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(",") == 1:
        s = s.replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        return int(round(float(s)))
    except ValueError:
        return 0


def build_kleinanzeigen_draft(item: dict, photo_urls: list[str] | None = None) -> dict:
    item_type = _detect_type(item)
    tire_id = str(item.get("id") or "").strip().zfill(4)
    price = parse_price_number(item.get("preis"))
    urls = [u for u in (photo_urls or item.get("gallery_urls") or []) if u][:10]
    # kleinanzeigen_title reserves room for the inventory ID within 65 chars.
    title = kleinanzeigen_title(item)
    description = kleinanzeigen_description(item)

    saison = str(item.get("saison") or "").strip().lower()
    if "winter" in saison:
        season_label = "Winterreifen"
    elif "ganz" in saison or "all" in saison:
        season_label = "Ganzjahresreifen"
    elif saison:
        season_label = "Sommerreifen"
    else:
        season_label = ""

    return {
        "v": 1,
        "source": "carwheel-bot",
        "id": tire_id,
        "type": item_type,
        "form_url": KA_FORM_URL,
        "category_id": KA_CATEGORY_ID,
        "category_name": KA_CATEGORY_NAME,
        "category_hint": _SUBTYPE_HINT.get(item_type, ""),
        "title": title,
        "description": description,
        "price": price,
        "price_type": "VB",
        "currency": "EUR",
        "zip": KA_ZIP,
        "city": KA_CITY,
        "shipping": "Abholung und Versand möglich",
        "condition": "Gebraucht",
        "season": season_label,
        "photos": urls,
        "attributes": {
            "marke": str(item.get("marke") or item.get("felgen_marke") or ""),
            "grosse": str(item.get("grosse") or ""),
            "zoll": str(item.get("zoll") or item.get("felgentyp") or ""),
            "set": str(item.get("set") or ""),
        },
    }
