from __future__ import annotations

import re
import logging

logger = logging.getLogger(__name__)

# ── OEM-марки ─────────────────────────────────────────────────────────────────

_OEM_BRANDS = {"toyota", "bmw", "vw"}


def _is_oem(marke: str) -> bool:
    return marke.strip().lower() in _OEM_BRANDS


# ── Повний рядок розміру ──────────────────────────────────────────────────────

def _full_grosse(item: dict) -> str:
    """
    Збирає повний рядок розміру з двох полів: "195/60" + "R15C" → "195/60 R15C".
    Якщо felgentyp порожній — повертає тільки grosse.
    """
    from sheets import join_grosse
    return join_grosse(
        str(item.get("grosse")    or ""),
        str(item.get("felgentyp") or ""),
    )


# ── Визначення типу ───────────────────────────────────────────────────────────

def _detect_type(item: dict) -> str:
    """Повертає: 'reifen' | 'felgen' | 'komplettraeder'"""
    has_felgen = bool(item.get("hat_felgen") or item.get("pcd") or item.get("zoll") or item.get("felgen_marke"))
    has_reifen = bool(
        (item.get("marke") and not item.get("felgen_marke"))
        or item.get("profil_mm")
        or item.get("dot")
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


# ── Список авто з wheel_database ─────────────────────────────────────────────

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
    pcd_raw = re.sub(r"\s+", "", pcd_raw)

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

    seen = set()
    cars = []
    for name in ok_models + warn_models:
        short = shorten(name)
        if short not in seen:
            seen.add(short)
            cars.append(short)

    if not cars:
        logger.warning("_build_passend_section: check_fitment не знайшов відповідних авто")
        return ""

    return "\n".join(f"▪ {car}" for car in cars[:10])


def _build_passend_reifen(grosse_full: str) -> str:
    """Список авто для шини по повному розміру ("195/60 R15C")."""
    if not grosse_full:
        return ""
    try:
        from wheel_database import check_fitment_by_tyre_size
    except ImportError:
        logger.warning("wheel_database не доступна")
        return ""
    models = check_fitment_by_tyre_size(grosse_full)
    if not models:
        return ""
    return ", ".join(models) + " u. a."


# ── Zustand варіації ──────────────────────────────────────────────────────────

import hashlib


def _zustand(item_id: str) -> str:
    variants = [
        "Guter gebrauchter Zustand.\nNormale Gebrauchsspuren vorhanden, keine Beschaedigungen.",
        "Gepflegter Gebrauchtartikel in gutem Zustand.\nKleinere Gebrauchsspuren sind vorhanden.",
        "Guter Zustand fuer das Alter.\nNormale Gebrauchsspuren und kleinere Kratzer vorhanden.",
    ]
    idx = int(hashlib.md5(str(item_id).encode()).hexdigest(), 16) % len(variants)
    return variants[idx]


# ── Шаблонна генерація ────────────────────────────────────────────────────────

def _fmt(val, fallback="") -> str:
    return str(val).strip() if val else fallback


def _post_reifen(item: dict, index_str: str) -> str:
    s          = _fmt(item.get("set"), "4")
    marke      = _fmt(item.get("marke"))
    modell     = _fmt(item.get("modell"))
    grosse     = _full_grosse(item)          # "195/60 R15C"
    saison     = _fmt(item.get("saison"))
    dot        = _fmt(item.get("dot"))
    profil     = _fmt(item.get("profil_mm"))
    tid        = _fmt_id(item.get("id", ""))
    comment    = _fmt(item.get("comment"))

    comment_block = f"\n{comment}\n" if comment else ""

    passend = _build_passend_reifen(grosse)
    if passend:
        passend_block = f"\nPassend fuer viele Modelle, z. B.:\n{passend}\n"
    else:
        passend_block = _build_passend_section(item)
        if passend_block:
            cars_inline = ", ".join(
                line.lstrip("▪ ").strip() for line in passend_block.splitlines() if line.strip()
            )
            passend_block = f"\nPassend fuer viele Modelle, z. B.:\n{cars_inline} u. a.\n"

    return (
        f"{s}x {marke} {modell} {grosse} {saison}\n\n"
        f"Zum Verkauf stehen {s} Sommerreifen der Premium-Marke {marke}.\n\n"
        f"{marke} {modell}\n"
        f"{grosse} {index_str}\n"
        f"DOT {dot}\n"
        f"Profil ca. {profil} mm\n"
        f"{comment_block}\n"
        f"Die Reifen befinden sich in einem sehr guten gebrauchten Zustand.\n\n"
        f"✅ Keine Beschaedigungen\n"
        f"✅ Keine Schnitte\n"
        f"✅ Gleichmaessiges Profil\n"
        f"✅ Sofort einsatzbereit\n"
        f"{passend_block}\n"
        f"✅ Montage moeglich\n"
        f"✅ Abholung oder Lieferung moeglich\n\n"
        f"Ausserdem haben wir eine grosse Auswahl an gebrauchten Reifen und Alufelgen auf Lager — fuer jedes Budget.\n\n"
        f"Bei Fragen gerne melden.\n"
        f"Schnelle Antwort.\n\n"
        f"{tid}"
    )


def _post_felgen(item: dict, passend: str) -> str:
    s      = _fmt(item.get("set"), "4")
    marke  = _fmt(item.get("felgen_marke"))
    zoll   = _fmt(item.get("zoll"))
    pcd    = _fmt(item.get("pcd"))
    et     = _fmt(item.get("et"))
    dia    = _fmt(item.get("dia"))
    loch   = _fmt(item.get("lochzahl"))
    kba    = _fmt(item.get("felgen_modell"))
    grosse = _full_grosse(item)              # "195/60 R15C" якщо є шина
    tid    = _fmt_id(item.get("id", ""))

    original = "Original " if _is_oem(marke) else ""
    title = f"{marke} Alufelgen {zoll}\" — {s} Stück"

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
        felg_lines.append(f"Groesse: {grosse}")
    felgendaten_block = "\n".join(felg_lines)

    zustand = _zustand(tid)
    passend_block = f"{passend}\n" if passend else ""

    return (
        f"{title}\n\n"
        f"{felgendaten_block}\n\n\n"
        f"Zustand:\n"
        f"{zustand}\n\n\n"
        f"Passend u.a. fuer:\n"
        f"{passend_block}"
        f"Bitte selbst pruefen, ob die Felgen zu Ihrem Fahrzeug passen.\n\n"
        f"✅ Montage moeglich\n\n"
        f"Grosse Auswahl an gebrauchten Reifen & Alufelgen laufend auf Lager.\n"
        f"Bei Interesse gerne melden — schnelle Antwort!\n\n"
        f"{tid}"
    )


def _post_komplett(item: dict, index_str: str, passend: str) -> str:
    s        = _fmt(item.get("set"), "4")
    fmarke   = _fmt(item.get("felgen_marke"))
    fmodell  = _fmt(item.get("felgen_modell"))
    zoll     = _fmt(item.get("zoll"))
    pcd      = _fmt(item.get("pcd"))
    et       = _fmt(item.get("et"))
    dia      = _fmt(item.get("dia"))
    loch     = _fmt(item.get("lochzahl"))
    rmarke   = _fmt(item.get("marke"))
    rmodell  = _fmt(item.get("modell"))
    grosse   = _full_grosse(item)            # "195/60 R15C"
    saison   = _fmt(item.get("saison"))
    dot      = _fmt(item.get("dot"))
    profil   = _fmt(item.get("profil_mm"))
    tid      = _fmt_id(item.get("id", ""))
    comment  = _fmt(item.get("comment"))

    original    = "Original " if _is_oem(fmarke) else ""
    saison_label = saison + "reifen" if saison else "Reifen"
    title = f"{s}x {original}{fmarke} Alufelgen {zoll} Zoll {saison_label} {grosse}"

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
    if grosse:
        felg_lines.append(f"Groesse: {grosse}")
    felgendaten_block = "\n".join(felg_lines)

    comment_block = f"\n{comment}\n" if comment else ""
    passend_block = f"{passend}\n" if passend else ""
    zustand = _zustand(tid)

    return (
        f"{title}\n\n"
        f"{felgendaten_block}\n\n"
        f"Reifen:\n"
        f"{rmarke} {rmodell}\n"
        f"{grosse} {index_str}\n"
        f"DOT {dot}\n"
        f"Profil: {profil} mm\n"
        f"{comment_block}\n\n"
        f"Zustand:\n"
        f"{zustand}\n\n\n"
        f"Passend u.a. fuer:\n"
        f"{passend_block}"
        f"Bitte selbst pruefen, ob die Felgen zu Ihrem Fahrzeug passen.\n\n"
        f"✅ Montage moeglich\n\n"
        f"Grosse Auswahl an gebrauchten Reifen & Alufelgen laufend auf Lager.\n"
        f"Bei Interesse gerne melden — schnelle Antwort!\n\n"
        f"{tid}"
    )


# ── Головна функція ───────────────────────────────────────────────────────────

def generate_kleinanzeigen_post(item: dict) -> str:
    belastung = item.get("belastung") or ""
    geschw    = item.get("geschw")    or ""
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
        text = _post_reifen(item, index_str)
    elif item_type == "felgen":
        text = _post_felgen(item, passend)
    else:
        text = _post_komplett(item, index_str, passend)

    logger.info(f"Post generated: ID={item.get('id')} type={item_type}")
    return text
