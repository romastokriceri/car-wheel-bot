"""Канонічні назви марок шин/дисків для таблиці та оголошень."""
from __future__ import annotations

import re
from rapidfuzz import fuzz

_CANON = {
    "continental": "Continental",
    "kontinental": "Continental",
    "conti": "Continental",
    "michelin": "Michelin",
    "pirelli": "Pirelli",
    "nokian": "Nokian",
    "goodyear": "Goodyear",
    "bridgestone": "Bridgestone",
    "dunlop": "Dunlop",
    "hankook": "Hankook",
    "yokohama": "Yokohama",
    "fulda": "Fulda",
    "semperit": "Semperit",
    "uniroyal": "Uniroyal",
    "barum": "Barum",
    "sava": "Sava",
    "kleber": "Kleber",
    "toyo": "Toyo",
    "falken": "Falken",
    "kumho": "Kumho",
    "nexen": "Nexen",
    "gislaved": "Gislaved",
    "viking": "Viking",
    "laufenn": "Laufenn",
    "firestone": "Firestone",
    "bfgoodrich": "BFGoodrich",
    "bf goodrich": "BFGoodrich",
    "vredestein": "Vredestein",
    "maxxis": "Maxxis",
    "cooper": "Cooper",
    "general": "General",
    "matador": "Matador",
    "debica": "Debica",
    "aeolus": "Aeolus",
    "triangle": "Triangle",
    "linglong": "Linglong",
    "sailun": "Sailun",
    "wanli": "Wanli",
    "goodride": "Goodride",
    "mazda": "Mazda",
    "toyota": "Toyota",
    "bmw": "BMW",
    "audi": "Audi",
    "vw": "VW",
    "volkswagen": "VW",
    "mercedes": "Mercedes",
    "mercedes-benz": "Mercedes",
    "opel": "Opel",
    "ford": "Ford",
    "peugeot": "Peugeot",
    "citroen": "Citroën",
    "citroën": "Citroën",
    "renault": "Renault",
    "skoda": "Škoda",
    "škoda": "Škoda",
    "seat": "SEAT",
    "volvo": "Volvo",
    "hyundai": "Hyundai",
    "kia": "Kia",
    "honda": "Honda",
    "nissan": "Nissan",
    "mazda": "Mazda",
    "suzuki": "Suzuki",
    "mini": "MINI",
    "porsche": "Porsche",
    "alutec": "Alutec",
    "aez": "AEZ",
    "ats": "ATS",
    "bbs": "BBS",
    "borbet": "Borbet",
    "dezent": "Dezent",
    "mak": "MAK",
    "oz": "OZ",
    "rial": "Rial",
    "rcm": "RCM",
    "ronal": "Ronal",
    "enkei": "Enkei",
    "compomotive": "Compomotive",
    "maxtor": "Maxtor",
}


def canonicalize_brand(name: str, extra: list[str] | None = None) -> str:
    raw = (name or "").strip()
    if not raw:
        return raw
    key = re.sub(r"\s+", " ", raw.lower())
    if key in _CANON:
        return _CANON[key]
    compact = key.replace(" ", "")
    if compact in _CANON:
        return _CANON[compact]
    pool = list(_CANON.keys())
    if extra:
        pool.extend(x.lower() for x in extra if x)
    best, score = None, 0
    for cand in pool:
        s = fuzz.ratio(compact, cand.replace(" ", ""))
        if s > score:
            best, score = cand, s
    if best and score >= 88:
        return _CANON.get(best, best.title())
    return raw
