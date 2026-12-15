from __future__ import annotations

import re
import logging

from ka_templates import fit_title

logger = logging.getLogger(__name__)

# ── OEM-марки ─────────────────────────────────────────────────────────────────

_OEM_BRANDS = {"toyota", "bmw", "vw"}


def _is_oem(marke: str) -> bool:
    return marke.strip().lower() in _OEM_BRANDS


# ── Повний рядок розміру ──────────────────────────────────────────────────────

def _full_grosse(item: dict) -> str:
    """
    Збирає повний рядок розміру шини: "195/60" + "R15C" → "195/60 R15C".
    Якщо felgentyp порожній — повертає тільки grosse.
    """
    from sheets import join_grosse
    return join_grosse(
        str(item.get("grosse")    or ""),
        str(item.get("felgentyp") or ""),
    )


def _felgen_grosse(item: dict) -> str:
    """
    Розмір диска для секції Felgen у комплекті: item["felgen_grosse"] ("7Jx17").
    Якщо порожньо — fallback на zoll ("17 Zoll").
    """
    fg = str(item.get("felgen_grosse") or "").strip()
    if fg:
        return fg
    zoll = str(item.get("zoll") or "").strip()
    return f"{zoll} Zoll" if zoll else ""


# ── Визначення типу ───────────────────────────────────────────────────────────

def _detect_type(item: dict) -> str:
    """Повертає: 'reifen' | 'felgen' | 'komplettraeder'"""
    has_felgen = bool(
        item.get("hat_felgen")
        or item.get("pcd")
        or item.get("zoll")
        or item.get("felgen_marke")
        or item.get("felgen_grosse")
    )
    grosse = str(item.get("grosse") or "")
    looks_like_tire = bool(re.search(r"\d{3}\s*/\s*\d{2}", grosse))
    has_reifen = bool(
        item.get("profil_mm")
        or item.get("dot")
        or item.get("saison")
        or item.get("felgentyp")
        or looks_like_tire
        or (item.get("marke") and not has_felgen)
    )
    if has_felgen and has_reifen:
        return "komplettraeder"
    if has_felgen:
        return "felgen"
    return "reifen"


# ── Нормалізація ET ───────────────────────────────────────────────────────────

def _parse_et(et_raw: str):
    if not et_raw:
        return None
    cleaned = re.sub(r"(?i)^(ET|IS)\s*", "", str(et_raw).strip())
    cleaned = re.sub(r"[^\d\-]", "", cleaned)
    if cleaned.lstrip("-").isdigit():
        return int(cleaned)
    return None


# ── ID без leading zeros ──────────────────────────────────────────────────────

def _fmt_id(tid: str) -> str:
    cleaned = re.sub(r"[^\d]", "", str(tid))
    if cleaned.isdigit():
        return str(int(cleaned))
    return str(tid).strip()


def _listing_id(item: dict) -> str:
    """Canonical, zero-padded inventory ID used in the ad title and body."""
    raw = _fmt_id(item.get("id", ""))
    return raw.zfill(4) if raw.isdigit() else ""


def _title_with_listing_id(title: str, item: dict, limit: int = 65) -> str:
    """Keep the inventory ID visible without exceeding Kleinanzeigen' title limit."""
    post_id = _listing_id(item)
    clean_title = " ".join(str(title or "").split())
    if not post_id:
        return clean_title[:limit].rstrip()

    # Compact common filler first so the ID does not push tire dimensions out.
    clean_title = re.sub(r"\b(\d{2})\s+Zoll\b", r'\1"', clean_title, flags=re.IGNORECASE)
    clean_title = re.sub(r"\s+mit\s+", " ", clean_title, flags=re.IGNORECASE)
    suffix = f" ID {post_id}"
    available = max(0, limit - len(suffix))
    return f"{clean_title[:available].rstrip()}{suffix}"


# ── Список авто з wheel_database ──────────────────────────────────────────────

def _build_passend_section(item: dict) -> str:
    try:
        from wheel_database import check_fitment
    except ImportError:
        logger.warning("wheel_database не доступна")
        return ""

    pcd_raw  = str(item.get("pcd")  or "").strip()
    et_raw   = str(item.get("et")   or "").strip()
    zoll_raw = str(item.get("zoll") or "").strip()
    dia_raw  = str(item.get("dia")  or "").strip()

    if not pcd_raw or not zoll_raw:
        felgen_str = str(item.get("felgen") or "")
        if not pcd_raw:
            m = re.search(r"(\d+x[\d.]+)", felgen_str)
            if m:
                pcd_raw = m.group(1)
        if not zoll_raw:
            m = re.search(r"(\d{2})\s*Zoll", felgen_str, re.IGNORECASE)
            if not m:
                m = re.search(r"[Jx]\s*(\d{2})\b", felgen_str)
            if m:
                zoll_raw = m.group(1)
        if not et_raw:
            m = re.search(r"(?:ET|IS)\s*(\d+)", felgen_str, re.IGNORECASE)
            if m:
                et_raw = m.group(1)

    pcd_raw = re.sub(r"\s*[Хх×xX]\s*", "x", pcd_raw)
    pcd_raw = re.sub(r"\s+", "", pcd_raw).lower()  # "5X112" → "5x112"

    et_int = _parse_et(et_raw)

    zoll_int = None
    zoll_clean = re.sub(r"[^\d]", "", zoll_raw.split()[0] if zoll_raw else "")
    if zoll_clean.isdigit():
        zoll_int = int(zoll_clean)

    dia_float = None
    dia_clean = re.sub(r"[^\d.]", "", dia_raw.split("/")[0] if dia_raw else "")
    try:
        if dia_clean:
            dia_float = float(dia_clean)
    except ValueError:
        pass

    logger.info(
        f"_build_passend_section: pcd={pcd_raw!r} et={et_raw!r}({et_int}) "
        f"zoll={zoll_raw!r}({zoll_int}) dia={dia_raw!r}({dia_float})"
    )

    if not pcd_raw or et_int is None or zoll_int is None:
        logger.warning(
            f"_build_passend_section: недостатньо даних "
            f"pcd={pcd_raw!r} et={et_raw!r} zoll={zoll_raw!r}"
        )
        return ""

    results = check_fitment(pcd=pcd_raw, et=et_int, zoll=zoll_int, dia=dia_float)
    logger.info(f"check_fitment повернув {len(results)} результатів")

    ok_models   = [r.spec.model for r in results if r.status == "✅"]
    warn_models = [r.spec.model for r in results if r.status == "⚠️"]
    logger.info(f"ok={len(ok_models)} warn={len(warn_models)}")

    def shorten(name: str) -> str:
        return re.sub(r"\s*\([^)]*\)\s*\d{4}.*", "", name).strip()

    all_models = [shorten(r.spec.model) for r in results if r.status in ("✅", "⚠️")]

    result = _group_by_brand(all_models)
    if not result:
        logger.warning("_build_passend_section: check_fitment не знайшов відповідних авто")
        return ""
    return result


def _normalize_grosse(grosse: str) -> str:
    """
    Нормалізує рядок розміру шини до формату з "R":
      "195/60 15"  → "195/60 R15"
      "195/60-15"  → "195/60 R15"
      "195/60 R15C" → без змін
    """
    if not grosse:
        return grosse
    # Якщо вже є R — нічого не міняємо
    if re.search(r"R\s*\d{2}", grosse, re.IGNORECASE):
        return grosse
    # Дефісний або просто пробіл перед числом в кінці: "195/60-15", "195/60 15"
    normalized = re.sub(r"[-\s]+(\d{2})\s*$", r" R\1", grosse.strip())
    return normalized


def _build_passend_reifen(grosse_full: str) -> str:
    """Список авто для шини по повному розміру ("195/60 R15C")."""
    if not grosse_full:
        return ""
    try:
        from wheel_database import check_fitment_by_tyre_size
    except ImportError:
        logger.warning("wheel_database не доступна")
        return ""
    grosse_norm = _normalize_grosse(grosse_full)
    logger.info(f"_build_passend_reifen: grosse_full={grosse_full!r} → normalized={grosse_norm!r}")
    models = check_fitment_by_tyre_size(grosse_norm)
    logger.info(f"_build_passend_reifen: знайдено моделей={len(models)}: {models}")
    if not models:
        return ""
    return _group_by_brand(models)


def _group_by_brand(models: list) -> str:
    """['VW Polo V', 'VW Golf IV', 'BMW 3er'] → '▪ VW Polo, Golf\n▪ BMW 3er'"""
    brand_models: dict = {}
    seen: set = set()
    for name in models:
        parts = name.strip().split(None, 1)
        if not parts:
            continue
        brand = parts[0]
        model_full = parts[1] if len(parts) > 1 else ""
        model_short = model_full.split()[0] if model_full else brand
        key = f"{brand}:{model_short}"
        if key in seen:
            continue
        seen.add(key)
        brand_models.setdefault(brand, []).append(model_short)

    lines = []
    for brand, mods in list(brand_models.items())[:6]:
        lines.append(f"▪ {brand} {', '.join(mods)}")
    return "\n".join(lines)


# ── Zustand варіації ──────────────────────────────────────────────────────────

import hashlib


def _zustand(item_id: str) -> str:
    variants = [
        "Guter gebrauchter Zustand.\nNormale Gebrauchsspuren vorhanden, keine Beschädigungen.",
        "Gepflegter Gebrauchtartikel in gutem Zustand.\nKleinere Gebrauchsspuren sind vorhanden.",
        "Guter Zustand für das Alter.\nNormale Gebrauchsspuren und kleinere Kratzer vorhanden.",
    ]
    idx = int(hashlib.md5(str(item_id).encode()).hexdigest(), 16) % len(variants)
    return variants[idx]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _fmt(val, fallback="") -> str:
    return str(val).strip() if val else fallback


def _get_li(item: dict) -> str:
    """Belastungsindex (колонка T у Sheet)."""
    return _fmt(item.get("belastung"))


def _get_gi(item: dict) -> str:
    """Geschwindigkeitsindex (колонка U у Sheet)."""
    return _fmt(item.get("geschw"))


def _col(label: str, value: str, width: int = 25) -> str:
    """Рядок із вирівняним лейблом: '  Hersteller:            Bridgestone'"""
    if not value:
        return ""
    return f"  {label + ':':<{width}}{value}"


def _passend_lines(passend: str, pcd: str = "") -> str:
    """Форматує блок 'Passend u.a. für' з окремими рядками через тире."""
    if not passend:
        return ""
    cars = [line.lstrip("▪ ").strip() for line in passend.splitlines() if line.strip()]
    lines = "\n".join(f"  — {car}" for car in cars)
    suffix = f"\n  — Weitere Fahrzeuge mit Lochkreis {pcd}" if pcd else ""
    return lines + suffix


# ══════════════════════════════════════════════════════════════════════════════
# ТАЙТЛИ — єдині на тип, використовуються у всіх варіантах
# ══════════════════════════════════════════════════════════════════════════════

def _title_felgen(item: dict, passend: str) -> str:
    """Com4Wheels 15 Zoll Alufelgen 4x108 ET27 Peugeot Citroën Ford"""
    marke    = _fmt(item.get("felgen_marke"))
    zoll     = _fmt(item.get("zoll"))
    pcd      = _fmt(item.get("pcd"))
    et_raw   = _fmt(item.get("et"))
    original = "Original " if _is_oem(marke) else ""
    et_clean = re.sub(r"(?i)^et", "", et_raw).strip()

    car_brands: list[str] = []
    for line in (passend or "").splitlines():
        brand = line.lstrip("▪• ").strip().split()[0] if line.strip() else ""
        if brand and brand not in car_brands:
            car_brands.append(brand)
        if len(car_brands) >= 3:
            break
    cars_str = (" " + " ".join(car_brands)) if car_brands else ""

    return fit_title(f"{original}{marke} {zoll} Zoll Alufelgen {pcd} ET{et_clean}{cars_str}", item.get("id"))


def _title_komplett(item: dict, passend: str) -> str:
    """Audi Alufelgen 17 Zoll 5x112 ET56 mit Winterreifen 225/45 R17 8mm"""
    fmarke   = _fmt(item.get("felgen_marke"))
    zoll     = _fmt(item.get("zoll"))
    pcd      = _fmt(item.get("pcd"))
    et_raw   = _fmt(item.get("et"))
    grosse   = _full_grosse(item)
    saison   = _fmt(item.get("saison"))
    profil   = _fmt(item.get("profil_mm"))
    original = "Original " if _is_oem(fmarke) else ""
    et_clean = re.sub(r"(?i)^et", "", et_raw).strip()

    saison_label = saison + "reifen" if saison else "Reifen"
    profil_str   = f" {profil}mm" if profil else ""

    return fit_title(f"{original}{fmarke} Alufelgen {zoll} Zoll {pcd} ET{et_clean} mit {saison_label} {grosse}{profil_str}", item.get("id"))


def _title_reifen(item: dict) -> str:
    """4x Sommerreifen Continental 215/65 R16 98H"""
    s      = _fmt(item.get("set"), "4")
    marke  = _fmt(item.get("marke"))
    grosse = _full_grosse(item)
    saison = _fmt(item.get("saison"))
    li     = _get_li(item)
    gi     = _get_gi(item)

    saison_label = saison + "reifen" if saison else "Reifen"
    index_str    = f" {li}{gi}" if (li or gi) else ""

    return fit_title(f"{s}x {saison_label} {marke} {grosse}{index_str}", item.get("id"))


# ══════════════════════════════════════════════════════════════════════════════
# ВАРІАНТ A — оригінальний стиль (існуючий)
# ══════════════════════════════════════════════════════════════════════════════

def _post_reifen_a(item: dict, index_str: str) -> str:
    s          = _fmt(item.get("set"), "4")
    marke      = _fmt(item.get("marke"))
    modell     = _fmt(item.get("modell"))
    grosse     = _full_grosse(item)
    saison     = _fmt(item.get("saison"))
    saison_label = saison + "reifen" if saison else "Reifen"
    dot        = _fmt(item.get("dot"))
    profil     = _fmt(item.get("profil_mm"))
    tid        = _fmt_id(item.get("id", ""))

    passend = _build_passend_reifen(grosse)
    if not passend:
        passend = _build_passend_section(item)
    if passend:
        lines = "\n".join(
            f"  — {line.lstrip('▪ ').strip()}"
            for line in passend.splitlines() if line.strip()
        )
        passend_block = f"\nPassend für viele Modelle, z. B.:\n{lines}\n"
    else:
        passend_block = ""

    title = _title_reifen(item)
    return (
        f"{title}\n\n"
        f"Zum Verkauf stehen {s} {saison_label} der Premium-Marke {marke}.\n\n"
        f"{marke} {modell}\n"
        f"{grosse} {index_str}\n"
        f"DOT {dot}\n"
        f"Profil ca. {profil} mm\n\n"
        f"Die Reifen befinden sich in einem sehr guten gebrauchten Zustand.\n\n"
        f"✅ Keine Beschädigungen\n"
        f"✅ Keine Schnitte\n"
        f"✅ Gleichmäßiges Profil\n"
        f"✅ Sofort einsatzbereit\n"
        f"{passend_block}\n"
        f"✅ Montage möglich\n"
        f"✅ Abholung oder Lieferung möglich\n\n"
        f"Außerdem haben wir eine große Auswahl an gebrauchten Reifen und Alufelgen auf Lager – für jedes Budget.\n\n"
        f"Bei Fragen gerne melden.\n"
        f"Schnelle Antwort.\n\n"
        f"{tid}"
    )


def _post_felgen_a(item: dict, passend: str) -> str:
    s      = _fmt(item.get("set"), "4")
    marke  = _fmt(item.get("felgen_marke"))
    zoll   = _fmt(item.get("zoll"))
    pcd    = _fmt(item.get("pcd"))
    et     = _fmt(item.get("et"))
    dia    = _fmt(item.get("dia"))
    loch   = _fmt(item.get("lochzahl") or item.get("loecher"))
    kba    = _fmt(item.get("felgen_modell"))
    grosse = _felgen_grosse(item)
    tid    = _fmt_id(item.get("id", ""))

    original = "Original " if _is_oem(marke) else ""
    title    = _title_felgen(item, passend)

    felg_lines = ["Felgendaten:"]
    if marke:
        felg_lines.append(f"{original}{marke} Alufelgen")
    if kba and kba not in ("-", ""):
        kba_label = kba if kba.upper().startswith("KBA") else f"KBA {kba}"
        felg_lines.append(kba_label)
    if zoll:
        felg_lines.append(f"{zoll} Zoll")
    if et:
        felg_lines.append(et)
    if pcd:
        felg_lines.append(pcd)
    felg_lines.append("")
    if dia:
        felg_lines.append(f"DIA {dia}")
    if loch:
        felg_lines.append(f"{loch}-Loch")
    if grosse:
        felg_lines.append(f"Größe: {grosse}")
    felgendaten_block = "\n".join(felg_lines)

    zustand = _zustand(tid)
    passend_block = f"{passend}\n" if passend else ""

    return (
        f"{title}\n\n"
        f"{felgendaten_block}\n\n\n"
        f"Zustand:\n"
        f"{zustand}\n\n\n"
        f"Passend u.a. für:\n"
        f"{passend_block}"
        f"Bitte selbst prüfen, ob die Felgen zu Ihrem Fahrzeug passen.\n\n"
        f"✅ Montage möglich\n\n"
        f"Große Auswahl an gebrauchten Reifen & Alufelgen laufend auf Lager.\n"
        f"Bei Interesse gerne melden — schnelle Antwort!\n\n"
        f"{tid}"
    )


def _post_komplett_a(item: dict, index_str: str, passend: str) -> str:
    s        = _fmt(item.get("set"), "4")
    fmarke   = _fmt(item.get("felgen_marke"))
    fmodell  = _fmt(item.get("felgen_modell"))
    zoll     = _fmt(item.get("zoll"))
    pcd      = _fmt(item.get("pcd"))
    et       = _fmt(item.get("et"))
    dia      = _fmt(item.get("dia"))
    loch     = _fmt(item.get("lochzahl") or item.get("loecher"))
    rmarke   = _fmt(item.get("marke"))
    rmodell  = _fmt(item.get("modell"))
    reifen_grosse = _full_grosse(item)       # розмір шини: "205/45 R17"
    disk_grosse   = _felgen_grosse(item)     # розмір диска: "7Jx17"
    saison   = _fmt(item.get("saison"))
    dot      = _fmt(item.get("dot"))
    profil   = _fmt(item.get("profil_mm"))
    tid      = _fmt_id(item.get("id", ""))

    original     = "Original " if _is_oem(fmarke) else ""
    saison_label = saison + "reifen" if saison else "Reifen"
    title        = _title_komplett(item, passend)

    felg_lines = ["Felgendaten:"]
    if fmarke:
        felg_lines.append(f"{original}{fmarke} Alufelgen")
    if fmodell and fmodell not in ("-", ""):
        kba_label = fmodell if fmodell.upper().startswith("KBA") else f"KBA {fmodell}"
        felg_lines.append(kba_label)
    if zoll:
        felg_lines.append(f"{zoll} Zoll")
    if et:
        felg_lines.append(et)
    if pcd:
        felg_lines.append(pcd)
    felg_lines.append("")
    if dia:
        felg_lines.append(f"DIA {dia}")
    if loch:
        felg_lines.append(f"{loch}-Loch")
    if disk_grosse:
        felg_lines.append(f"Größe: {disk_grosse}")   # 7Jx17, не 205/45 R17
    felgendaten_block = "\n".join(felg_lines)

    passend_block = f"{passend}\n" if passend else ""
    zustand = _zustand(tid)

    return (
        f"{title}\n\n"
        f"{felgendaten_block}\n\n"
        f"Reifen:\n"
        f"{rmarke} {rmodell}\n"
        f"{reifen_grosse} {index_str}\n"
        f"DOT {dot}\n"
        f"Profil: {profil} mm\n\n"
        f"Zustand:\n"
        f"{zustand}\n\n\n"
        f"Passend u.a. für:\n"
        f"{passend_block}"
        f"Bitte selbst prüfen, ob die Felgen zu Ihrem Fahrzeug passen.\n\n"
        f"✅ Montage möglich\n\n"
        f"Große Auswahl an gebrauchten Reifen & Alufelgen laufend auf Lager.\n"
        f"Bei Interesse gerne melden — schnelle Antwort!\n\n"
        f"{tid}"
    )


# ══════════════════════════════════════════════════════════════════════════════
# ВАРІАНТ B — новий стиль з вирівняними полями та чіткими розділами
# ══════════════════════════════════════════════════════════════════════════════

def _post_reifen_b(item: dict, index_str: str) -> str:
    s       = _fmt(item.get("set"), "4")
    marke   = _fmt(item.get("marke"))
    modell  = _fmt(item.get("modell"))
    grosse  = _full_grosse(item)
    saison  = _fmt(item.get("saison"))
    dot     = _fmt(item.get("dot"))
    profil  = _fmt(item.get("profil_mm"))
    tid     = _fmt_id(item.get("id", ""))

    li      = _get_li(item)
    gi      = _get_gi(item)

    passend_raw = _build_passend_reifen(grosse)
    if not passend_raw:
        passend_raw = _build_passend_section(item)
    if passend_raw:
        cars = [line.lstrip("▪ ").strip() for line in passend_raw.splitlines() if line.strip()]
        passend_block = "\n".join(f"  — {c}" for c in cars) + "\n  — Weitere Fahrzeuge mit der Reifengröße " + grosse
    else:
        passend_block = f"  — Weitere Fahrzeuge mit der Reifengröße {grosse}"

    w = 26  # ширина колонки лейблів
    title = _title_reifen(item)
    return (
        f"{title}\n"
        f"\n"
        f"Zum Verkauf stehen {s} {saison}reifen der Marke {marke} in gutem Zustand.\n"
        f"\n"
        f"Technische Daten:\n"
        f"{_col('Hersteller', marke, w)}\n"
        f"{_col('Modell', modell, w)}\n"
        f"{_col('Größe', grosse, w)}\n"
        f"{_col('Saison', saison, w)}\n"
        f"{_col('Lastindex / Geschw.', f'{li} / {gi}' if li or gi else '', w)}\n"
        f"{_col('DOT', dot, w)}\n"
        f"{_col('Profil', f'ca. {profil} mm', w)}\n"
        f"\n"
        f"Alle {s} Reifen gleichmäßig abgefahren, keine Flicken, keine Risse.\n"
        f"\n"
        f"Passend u.a. für:\n"
        f"{passend_block}\n"
        f"Kompatibilität bitte vor dem Kauf prüfen.\n"
        f"\n"
        f"Montage möglich.\n"
        f"Bei Interesse oder Fragen gerne melden.\n"
        f"\n"
        f"{tid}"
    )


def _post_felgen_b(item: dict, passend: str) -> str:
    marke  = _fmt(item.get("felgen_marke"))
    pcd    = _fmt(item.get("pcd"))
    et     = _fmt(item.get("et"))
    dia    = _fmt(item.get("dia"))
    kba    = _fmt(item.get("felgen_modell"))
    grosse = _felgen_grosse(item)
    tid    = _fmt_id(item.get("id", ""))

    original = "Original " if _is_oem(marke) else ""
    title    = _title_felgen(item, passend)

    # Форматуємо KBA
    kba_line = ""
    if kba and kba not in ("-", ""):
        kba_str = kba if kba.upper().startswith("KBA") else f"KBA: {kba}"
        kba_line = f"• {kba_str}\n"

    # Форматуємо DIA
    dia_line = f"• Nabenbohrung (DIA): {dia} mm\n" if dia else ""

    # Форматуємо список авто
    passend_lines = ""
    if passend:
        cars = [line.lstrip("▪ ").strip() for line in passend.splitlines() if line.strip()]
        passend_lines = "\n".join(f"• {car}" for car in cars) + "\n\n"

    pcd_text = pcd if pcd else "Ihres Fahrzeugs"
    passend_lines += f"• Weitere Modelle mit Lochkreis {pcd_text}\n"

    return (
        f"{title}\n"
        f"\n"
        f"{original}{marke} Alufelgen in gutem gebrauchtem Zustand.\n"
        f"Normale Gebrauchsspuren vorhanden, keine Beschädigungen.\n"
        f"\n"
        f"Technische Daten:\n"
        f"\n"
        f"• Hersteller: {original}{marke}\n"
        f"{kba_line}"
        f"• Größe: {grosse}\n"
        f"\n"
        f"• Lochkreis: {pcd}\n"
        f"• ET{et}\n"
        f"{dia_line}"
        f"\n\n"
        f"Passend für:\n"
        f"\n"
        f"{passend_lines}"
        f" \n"
        f"Auf Wunsch können passende Sommer-, Winter- oder Ganzjahresreifen montiert werden.\n"
        f"\n"
        f"Bitte prüfen Sie selbst, ob die Felgen für Ihr Fahrzeug geeignet sind.\n"
        f"Weitere Räder und Fahrzeugteile finden Sie in unseren anderen Anzeigen.\n"
        f"\n"
        f"Bei Interesse gern melden – schnelle Antwort!\n"
        f"\n"
        f"ID: {tid}"
    )


def _post_komplett_b(item: dict, index_str: str, passend: str) -> str:
    s       = _fmt(item.get("set"), "4")
    fmarke  = _fmt(item.get("felgen_marke"))
    fmodell = _fmt(item.get("felgen_modell"))
    zoll    = _fmt(item.get("zoll"))
    pcd     = _fmt(item.get("pcd"))
    et      = _fmt(item.get("et"))
    dia     = _fmt(item.get("dia"))
    loch    = _fmt(item.get("lochzahl") or item.get("loecher"))
    rmarke  = _fmt(item.get("marke"))
    rmodell = _fmt(item.get("modell"))
    reifen_grosse = _full_grosse(item)       # розмір шини: "205/45 R17"
    disk_grosse   = _felgen_grosse(item)     # розмір диска: "7Jx17"
    saison  = _fmt(item.get("saison"))
    dot     = _fmt(item.get("dot"))
    profil  = _fmt(item.get("profil_mm"))
    tid     = _fmt_id(item.get("id", ""))

    original     = "Original " if _is_oem(fmarke) else ""
    saison_label = saison + "reifen" if saison else "Reifen"
    kba_str      = (fmodell if fmodell.upper().startswith("KBA") else f"KBA {fmodell}") if fmodell and fmodell not in ("-", "") else ""
    title        = _title_komplett(item, passend)

    li = _get_li(item)
    gi = _get_gi(item)

    # Розмір диска: якщо є felgen_grosse ("7Jx17") — показуємо його,
    # інакше fallback на "zoll Zoll"
    disk_grosse_display = disk_grosse if disk_grosse else f"{zoll} Zoll"

    passend_block = _passend_lines(passend, pcd)
    zustand       = _zustand(tid)

    w = 22
    return (
        f"{title}\n"
        f"\n"
        f"{original}{fmarke} Alufelgen mit montierten {rmarke} {saison_label} —\n"
        f"kompletter {saison}satz, direkt fahrbereit.\n"
        f"\n"
        f"Felgen:\n"
        f"{_col('Hersteller', original + fmarke, w)}\n"
        + (f"{_col('Teilenummer', kba_str, w)}\n" if kba_str else "")
        + f"{_col('Größe', disk_grosse_display, w)}\n"   # 7Jx17, не 205/45 R17
        f"{_col('Lochkreis', pcd, w)}\n"
        f"{_col('Einpresstiefe', f'ET{et}', w)}\n"
        + (f"{_col('Nabenbohrung', f'{dia} mm', w)}\n" if dia else "")
        + (f"{_col('Lochanzahl', f'{loch}-Loch', w)}\n" if loch else "")
        + f"\n"
        f"Reifen:\n"
        f"{_col('Hersteller', rmarke, w)}\n"
        f"{_col('Modell', rmodell, w)}\n"
        f"{_col('Größe', reifen_grosse, w)}\n"           # 205/45 R17
        f"{_col('Saison', saison, w)}\n"
        + (f"{_col('Lastindex / Geschw.', f'{li} / {gi}', w)}\n" if li or gi else "")
        + f"{_col('DOT', dot, w)}\n"
        f"{_col('Profil', f'ca. {profil} mm', w)}\n"
        f"\n"
        f"Zustand:\n"
        f"{zustand}\n"
        f"\n"
        f"Passend u.a. für:\n"
        f"{passend_block}\n"
        f"Kompatibilität bitte vor dem Kauf prüfen.\n"
        f"\n"
        f"Montage möglich.\n"
        f"Bei Interesse gerne melden.\n"
        f"\n"
        f"{tid}"
    )


# ══════════════════════════════════════════════════════════════════════════════
# Головна функція — повертає обидва варіанти
# ══════════════════════════════════════════════════════════════════════════════

def generate_kleinanzeigen_post(item: dict) -> str:
    """
    Повертає текст оголошення — рандомно варіант A (оригінальний)
    або B (вирівняні поля). Повертає str, сумісно з bot.py.
    """
    import random

    belastung = _get_li(item)
    geschw    = _get_gi(item)
    index_str = f"{belastung}{geschw}".strip()

    item_type = _detect_type(item)

    logger.info(
        f"generate_kleinanzeigen_post: ID={item.get('id')} type={item_type} "
        f"grosse={item.get('grosse')!r} felgentyp={item.get('felgentyp')!r} "
        f"pcd={item.get('pcd')!r} et={item.get('et')!r} zoll={item.get('zoll')!r}"
    )

    passend = ""
    if item_type in ("felgen", "komplettraeder"):
        passend = _build_passend_section(item)

    if item_type == "reifen":
        variants = [
            _post_reifen_a(item, index_str),
            _post_reifen_b(item, index_str),
        ]
    elif item_type == "felgen":
        variants = [
            _post_felgen_a(item, passend),
            _post_felgen_b(item, passend),
        ]
    else:
        variants = [
            _post_komplett_a(item, index_str, passend),
            _post_komplett_b(item, index_str, passend),
        ]

    chosen = random.choice(variants)
    variant_label = "A" if chosen is variants[0] else "B"
    logger.info(f"Post generated: ID={item.get('id')} type={item_type} variant={variant_label}")
    post_id = _listing_id(item)
    if post_id:
        # Use the same title in generated text and in the browser draft payload.
        lines = chosen.split("\n", 1)
        body = lines[1] if len(lines) > 1 else ""
        chosen = kleinanzeigen_title(item) + (f"\n{body}" if body else "")
        # Keep the inventory reference as a distinct final line for quick lookup.
        chosen = re.sub(r"\n+\s*(?:ID\s*[:#]?\s*)?\d+\s*$", "", chosen, flags=re.IGNORECASE)
        chosen = chosen.rstrip() + f"\n\nID: {post_id}"
    return chosen


def kleinanzeigen_title(item: dict) -> str:
    """Окремий Titel для форми KA (без тіла оголошення)."""
    item_type = _detect_type(item)
    if item_type == "felgen":
        title = _title_felgen(item, _build_passend_section(item))
    elif item_type == "komplettraeder":
        title = _title_komplett(item, _build_passend_section(item))
    else:
        title = _title_reifen(item)
    return _title_with_listing_id(title, item)


def kleinanzeigen_description(item: dict) -> str:
    """Текст без першого рядка-тайтла — у формі KA title окреме поле."""
    full = generate_kleinanzeigen_post(item)
    lines = full.splitlines()
    if not lines:
        return full
    title = kleinanzeigen_title(item)
    if lines[0].strip() == title.strip():
        rest = "\n".join(lines[1:]).lstrip()
        return rest or full
    return full
