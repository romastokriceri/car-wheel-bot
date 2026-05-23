import re
import logging
import anthropic
from config import ANTHROPIC_API_KEY
from wheel_database import check_fitment

logger = logging.getLogger(__name__)

_client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


# ── Визначення типу ───────────────────────────────────────────────────────────

def _detect_type(item: dict) -> str:
    """Повертає: 'reifen' | 'felgen' | 'komplettraeder'"""
    has_felgen = bool(item.get("hat_felgen") or item.get("pcd") or item.get("zoll"))
    has_reifen = bool(item.get("grosse") or (item.get("marke") and not item.get("felgen_marke")))

    if has_felgen and has_reifen:
        return "komplettraeder"
    if has_felgen:
        return "felgen"
    return "reifen"


# ── Список авто з wheel_database ─────────────────────────────────────────────

def _build_passend_section(item: dict) -> str:
    """
    Генерує блок 'Passend für' використовуючи check_fitment з wheel_database.
    Показує тільки ✅ і ⚠️ моделі (без ❌).
    """
    pcd_raw  = str(item.get("pcd")  or "").strip()
    et_raw   = str(item.get("et")   or "").strip()
    zoll_raw = str(item.get("zoll") or "").strip()
    dia_raw  = str(item.get("dia")  or "").strip()

    # Якщо немає окремих полів — парсимо з рядка felgen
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
            m = re.search(r"ET\s*(\d+)", felgen_str, re.IGNORECASE)
            if m:
                et_raw = m.group(1)

    # Нормалізуємо ET: "ET40" → 40, "IS24" → пропускаємо для VAG бази
    et_int = None
    et_clean = re.sub(r"[^\d]", "", et_raw)
    if et_clean.isdigit():
        et_int = int(et_clean)

    # Нормалізуємо Zoll
    zoll_int = None
    zoll_clean = re.sub(r"[^\d]", "", zoll_raw.split()[0] if zoll_raw else "")
    if zoll_clean.isdigit():
        zoll_int = int(zoll_clean)

    # DIA
    dia_float = None
    dia_clean = re.sub(r"[^\d.]", "", dia_raw.split("/")[0] if dia_raw else "")
    try:
        if dia_clean:
            dia_float = float(dia_clean)
    except ValueError:
        pass

    # Якщо немає мінімальних даних — повертаємо стандартну фразу
    if not pcd_raw or et_int is None or zoll_int is None:
        logger.warning(f"_build_passend_section: недостатньо даних pcd={pcd_raw} et={et_raw} zoll={zoll_raw}")
        return "Bitte selbst prüfen, ob die Felgen zu Ihrem Fahrzeug passen."

    # Запит до wheel_database
    results = check_fitment(pcd=pcd_raw, et=et_int, zoll=zoll_int, dia=dia_float)

    ok_models   = [r.spec.model for r in results if r.status == "✅"]
    warn_models = [r.spec.model for r in results if r.status == "⚠️"]

    # Скорочуємо назви для оголошення: "VW Golf VII (5G) 2012–2020" → "VW Golf VII"
    def shorten(name: str) -> str:
        return re.sub(r"\s*\([^)]*\)\s*\d{4}.*", "", name).strip()

    # Дедупліковуємо скорочені назви
    seen = set()
    cars = []
    for m in ok_models + warn_models:
        short = shorten(m)
        if short not in seen:
            seen.add(short)
            cars.append(short)

    if not cars:
        return "Bitte selbst prüfen, ob die Felgen zu Ihrem Fahrzeug passen."

    lines = ["Passend unter anderem für:"]
    for car in cars[:10]:  # максимум 10 щоб не перевантажувати оголошення
        lines.append(f"▪ {car}")
    lines.append("Bitte selbst prüfen, ob die Felgen zu Ihrem Fahrzeug passen.")
    return "\n".join(lines)


# ── Промпти ───────────────────────────────────────────────────────────────────

def _build_prompt_reifen(item: dict, index_str: str) -> str:
    return f"""
Erstelle eine Kleinanzeigen-Anzeige für gebrauchte REIFEN auf Deutsch.
Nutze NUR diese Daten — erfinde nichts dazu:

Marke: {item.get("marke", "")}
Modell: {item.get("modell", "")}
Größe: {item.get("grosse", "")}
DOT: {item.get("dot", "")}
Saison: {item.get("saison", "")}
Set: {item.get("set", "4")}x
Profil: {item.get("profil_mm", "")} mm
Lastindex: {index_str}
Preis: {item.get("preis", "")}
Zustand/Kommentar: {item.get("comment", "")}
ID: {item.get("id", "")}

Vorlage (exakt einhalten):
---
{item.get("set", "4")}x [Marke] [Modell] [Größe] [Saison]

Zum Verkauf stehen {item.get("set", "4")} [Marke] Reifen.

Reifendaten:
[Größe] [Lastindex] DOT [DOT] [Saison]
Profil: [Profil] mm

[1–2 ehrliche Sätze zum Zustand aus dem Kommentar. Keine Erfindungen.]

✔ Keine sichtbaren Beschädigungen
✔ Sofort einsatzbereit
✔ Montage möglich

Große Auswahl an gebrauchten Reifen und Alufelgen ständig auf Lager.
Bei Interesse gerne melden. Schnelle Antwort.

ID [ID]
---

Antworte NUR mit dem fertigen Text. Kein Kommentar davor oder danach.
"""


def _build_prompt_felgen(item: dict, passend: str) -> str:
    return f"""
Erstelle eine Kleinanzeigen-Anzeige für gebrauchte FELGEN (OHNE Reifen) auf Deutsch.
Nutze NUR diese Daten — erfinde nichts dazu:

Felgenmarke: {item.get("felgen_marke", "")}
Felgenmodell / KBA: {item.get("felgen_modell", "")}
Felgenbeschreibung: {item.get("felgen", "")}
Zoll: {item.get("zoll", "")}
PCD / Lochkreis: {item.get("pcd", "")}
ET / Einpresstiefe: {item.get("et", "")}
DIA / Nabenbohrung: {item.get("dia", "")}
Anzahl Löcher: {item.get("lochzahl", "")}
Set: {item.get("set", "4")}x
Preis: {item.get("preis", "")}
Zustand/Kommentar: {item.get("comment", "")}
ID: {item.get("id", "")}

Passend-Block (unverändert einfügen):
{passend}

Vorlage (exakt einhalten):
---
{item.get("set", "4")}x [Felgenmarke] [Zoll] Zoll [PCD]

Zum Verkauf stehen {item.get("set", "4")} [Felgenmarke] Felgen.

Felgendaten:
{item.get("felgen_marke", "")} {item.get("felgen_modell", "")}
[Zoll] Zoll | [PCD] | [ET] | DIA [DIA] | [Lochzahl]-Loch
Größe: {item.get("felgen", "")}

[1–2 ehrliche Sätze zum Zustand aus dem Kommentar. Keine Erfindungen.]

[Passend-Block exakt einfügen]

✔ Montage möglich
Große Auswahl an gebrauchten Reifen und Alufelgen ständig auf Lager.
Bei Interesse gerne melden. Schnelle Antwort.

ID [ID]
---

Antworte NUR mit dem fertigen Text. Kein Kommentar davor oder danach.
"""


def _build_prompt_komplett(item: dict, index_str: str, passend: str) -> str:
    return f"""
Erstelle eine Kleinanzeigen-Anzeige für KOMPLETTRÄDER (Felgen MIT Reifen) auf Deutsch.
Nutze NUR diese Daten — erfinde nichts dazu:

Felgenmarke: {item.get("felgen_marke", "")}
Felgenmodell / KBA: {item.get("felgen_modell", "")}
Felgenbeschreibung: {item.get("felgen", "")}
Zoll: {item.get("zoll", "")}
PCD / Lochkreis: {item.get("pcd", "")}
ET / Einpresstiefe: {item.get("et", "")}
DIA / Nabenbohrung: {item.get("dia", "")}
Anzahl Löcher: {item.get("lochzahl", "")}

Reifenmarke: {item.get("marke", "")}
Reifenmodell: {item.get("modell", "")}
Reifengröße: {item.get("grosse", "")}
DOT: {item.get("dot", "")}
Saison: {item.get("saison", "")}
Profil: {item.get("profil_mm", "")} mm
Lastindex: {index_str}

Set: {item.get("set", "4")}x
Preis: {item.get("preis", "")}
Zustand/Kommentar: {item.get("comment", "")}
ID: {item.get("id", "")}

Passend-Block (unverändert einfügen):
{passend}

Vorlage (exakt einhalten):
---
{item.get("set", "4")}x [Felgenmarke] [Zoll] Zoll [PCD] mit [Saison]reifen [Reifengröße]

Zum Verkauf stehen {item.get("set", "4")} [Felgenmarke] Kompletträder mit [Saison]reifen.

Felgendaten:
{item.get("felgen_marke", "")} {item.get("felgen_modell", "")}
[Zoll] Zoll | [PCD] | [ET] | DIA [DIA] | [Lochzahl]-Loch

Reifen:
[Reifenmarke] [Reifenmodell] [Reifengröße] [Lastindex] DOT [DOT] [Saison]
Profil: [Profil] mm

[1–3 ehrliche Sätze zum Zustand von Felgen UND Reifen aus dem Kommentar. Keine Erfindungen.]

[Passend-Block exakt einfügen]

✔ Montage möglich
Große Auswahl an gebrauchten Reifen und Alufelgen ständig auf Lager.
Bei Interesse gerne melden. Schnelle Antwort.

ID [ID]
---

Antworte NUR mit dem fertigen Text. Kein Kommentar davor oder danach.
"""


# ── Головна функція ───────────────────────────────────────────────────────────

def generate_kleinanzeigen_post(item: dict) -> str:
    """
    Генерує текст оголошення для Kleinanzeigen.
    item — dict з get_tire_with_felgen().
    Автоматично визначає тип: reifen / felgen / komplettraeder.
    """
    belastung = item.get("belastung") or ""
    geschw    = item.get("geschw")    or ""
    index_str = f"{belastung}{geschw}".strip()

    item_type = _detect_type(item)
    passend   = _build_passend_section(item) if item_type in ("felgen", "komplettraeder") else ""

    logger.info(f"Generating post: ID={item.get('id')} type={item_type} passend_lines={passend.count(chr(10))}")

    if item_type == "reifen":
        prompt = _build_prompt_reifen(item, index_str)
    elif item_type == "felgen":
        prompt = _build_prompt_felgen(item, passend)
    else:
        prompt = _build_prompt_komplett(item, index_str, passend)

    try:
        response = _client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=900,
            messages=[{"role": "user", "content": prompt}],
        )
        text = response.content[0].text.strip()
        logger.info(f"Post generated: ID={item.get('id')} type={item_type}")
        return text

    except Exception as e:
        logger.error(f"Post generation error: {e}")
        return _fallback_post(item, item_type, index_str, passend)


# ── Fallback (без API) ────────────────────────────────────────────────────────

def _fallback_post(item: dict, item_type: str, index_str: str, passend: str) -> str:
    s      = item.get("set", "4")
    tid    = item.get("id", "")
    comment = item.get("comment", "")

    footer = (
        f"\n{passend}\n\n" if passend else "\n"
    ) + (
        "✔ Montage möglich\n"
        "Große Auswahl an gebrauchten Reifen und Alufelgen ständig auf Lager.\n"
        "Bei Interesse gerne melden. Schnelle Antwort.\n\n"
        f"ID {tid}"
    )

    if item_type == "reifen":
        return (
            f"{s}x {item.get('marke','')} {item.get('modell','')} {item.get('grosse','')} {item.get('saison','')}\n\n"
            f"Zum Verkauf stehen {s} {item.get('marke','')} Reifen.\n\n"
            f"Reifendaten:\n"
            f"{item.get('grosse','')} {index_str} DOT {item.get('dot','')} {item.get('saison','')}\n"
            f"Profil: {item.get('profil_mm','')} mm\n\n"
            f"{comment}\n"
            + footer
        )
    elif item_type == "felgen":
        return (
            f"{s}x {item.get('felgen_marke','')} {item.get('zoll','')} Zoll {item.get('pcd','')}\n\n"
            f"Zum Verkauf stehen {s} {item.get('felgen_marke','')} Felgen.\n\n"
            f"Felgendaten:\n{item.get('felgen','')}\n\n"
            f"{comment}\n"
            + footer
        )
    else:
        return (
            f"{s}x {item.get('felgen_marke','')} {item.get('zoll','')} Zoll {item.get('pcd','')} "
            f"mit {item.get('saison','')}reifen {item.get('grosse','')}\n\n"
            f"Zum Verkauf stehen {s} Kompletträder.\n\n"
            f"Felgendaten:\n{item.get('felgen','')}\n\n"
            f"Reifen:\n"
            f"{item.get('marke','')} {item.get('modell','')} {item.get('grosse','')} "
            f"{index_str} DOT {item.get('dot','')} {item.get('saison','')}\n"
            f"Profil: {item.get('profil_mm','')} mm\n\n"
            f"{comment}\n"
            + footer
        )
