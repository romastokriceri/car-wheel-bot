import logging
import anthropic
from config import ANTHROPIC_API_KEY

logger = logging.getLogger(__name__)

_client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


# ── База автомобілів по PCD + Zoll ────────────────────────────────────────────
CAR_DATABASE: dict[str, list[str]] = {
    "4x100|14": ["VW Polo (6N)", "VW Golf II", "Opel Corsa A/B"],
    "4x100|15": ["VW Golf III/IV", "VW Polo (9N)", "Seat Ibiza II/III", "Skoda Fabia I", "Opel Corsa C"],
    "4x100|16": ["VW Lupo", "Seat Arosa", "Toyota Corolla E11", "Mazda 2 (DE)", "Honda Jazz I"],
    "4x100|17": ["Honda Civic (FK)", "Toyota Yaris (XP10/XP13)", "Mazda 3 (BK)", "Hyundai i30 (FD)", "Kia Ceed I"],

    "5x100|16": ["VW Golf IV", "VW Bora", "Skoda Octavia I", "Audi A3 (8L)", "Seat Leon I"],
    "5x100|17": ["VW Golf IV R32", "Subaru Impreza", "Audi TT (8N)", "Toyota Celica"],

    "5x112|16": ["VW Golf V/VI", "VW Passat B6", "Audi A3 (8P)", "Skoda Octavia II", "Seat Leon II"],
    "5x112|17": ["VW Golf V/VI/VII", "VW Passat B6/B7", "Audi A3/A4 (B7)", "Skoda Superb II", "Seat Leon II/III"],
    "5x112|18": ["VW Golf VII/VIII", "VW Passat B8", "Audi A4/A5 (B8/B9)", "Mercedes C-Klasse (W204/W205)", "Skoda Superb III"],
    "5x112|19": ["Audi A5/A6/A7/Q5", "VW Arteon", "Mercedes E-Klasse (W212/W213)", "Skoda Kodiaq"],
    "5x112|20": ["Audi Q5/Q7 (4M)", "VW Touareg III", "Mercedes GLC/GLE (W253/W166)", "Porsche Macan I"],

    "5x114.3|17": ["Honda Accord (CL)", "Mazda 6 (GG/GH)", "Nissan Qashqai I", "Mitsubishi Lancer X", "Hyundai Tucson I"],
    "5x114.3|18": ["Mazda CX-5 (KE/KF)", "Honda CR-V (RE/RM)", "Kia Sportage III/IV", "Nissan X-Trail T31/T32", "Toyota RAV4 IV"],
    "5x114.3|19": ["Kia Stinger", "Genesis G70/G80", "Hyundai Santa Fe III/IV", "Mitsubishi Outlander III"],
    "5x114.3|20": ["Lexus RX (AL20)", "Toyota Land Cruiser 200", "Nissan Murano Z52"],

    "5x120|17": ["BMW 3er (E46)", "BMW 5er (E39)", "Opel Vectra C", "Opel Astra H OPC"],
    "5x120|18": ["BMW 3er (E90/F30)", "BMW 5er (E60/F10)", "BMW X3 (E83/F25)", "MINI Clubman (R55)"],
    "5x120|19": ["BMW 5er (F10/G30)", "BMW 6er (F12/F13)", "BMW X3 (G01)", "BMW X5 (F15/G05)"],
    "5x120|20": ["BMW X5 (G05)", "BMW X6 (G06)", "BMW 7er (G11/G12)", "BMW X7 (G07)"],

    "5x110|17": ["Opel Astra H", "Opel Zafira B", "Alfa Romeo 147/156", "Saab 9-3 II", "Saab 9-5 I"],
    "5x110|18": ["Opel Insignia A/B", "Opel Astra J/K", "Alfa Romeo 159", "Saab 9-3 (YS3F)", "Fiat Croma II"],

    "5x130|18": ["Porsche 911 (991)", "Porsche Cayenne I (9PA)", "Porsche Panamera I"],
    "5x130|19": ["Porsche 911 (991/992)", "Porsche Cayenne II (92A)", "Porsche Panamera II"],
    "5x130|20": ["Porsche Cayenne III (9YA)", "Porsche Macan II (ab 2024)", "Porsche Panamera III"],
    "5x130|21": ["Porsche 911 GT3", "Porsche Taycan"],

    "5x108|17": ["Ford Focus II/III", "Ford Mondeo IV", "Volvo V40/V60 I", "Peugeot 407/508 I", "Citroën C5 II"],
    "5x108|18": ["Ford Mondeo IV/V", "Volvo V60/S60 II", "Peugeot 508 I/II", "Jaguar XE/XF (X250/X260)"],
    "5x108|19": ["Volvo XC60 I/II", "Volvo XC90 II", "Land Rover Discovery Sport"],

    "4x108|14": ["Peugeot 205/206", "Citroën ZX", "Ford Fiesta IV"],
    "4x108|15": ["Peugeot 207/307", "Citroën C3 I/C4 I", "Ford Focus I"],
    "4x108|16": ["Peugeot 308 I", "Citroën C4 II", "Ford Focus II"],

    "5x127|18": ["Jeep Cherokee (KL)", "Jeep Grand Cherokee (WK2)", "Chrysler 300C II"],
    "5x127|20": ["Jeep Grand Cherokee (WL)", "RAM 1500 Classic", "Dodge Durango III"],

    "6x139.7|16": ["Toyota Land Cruiser 70/80/100", "Mitsubishi Pajero III/IV", "Nissan Patrol Y61"],
    "6x139.7|17": ["Toyota Hilux (AN10/AN20)", "Toyota Land Cruiser 200", "Mitsubishi L200 IV"],
    "6x139.7|18": ["Toyota Hilux (AN120)", "Ford Ranger (T6/T7)", "Mercedes X-Klasse"],
}

PCD_TO_DIA: dict[str, str] = {
    "4x100":   "56.6",
    "5x112":   "57.1",
    "5x114.3": "64.1 / 67.1",
    "5x120":   "72.6",
    "5x110":   "65.1",
    "5x130":   "71.6",
    "5x108":   "63.4",
    "4x108":   "65.1",
    "5x100":   "57.1",
    "4x114.3": "67.1",
    "5x127":   "71.5",
    "6x139.7": "106.1",
}


# ── Визначення типу ───────────────────────────────────────────────────────────

def _detect_type(item: dict) -> str:
    """
    Повертає: 'reifen' | 'felgen' | 'komplettraeder'

    Логіка:
    - hat_felgen=True  → є диски
    - grosse або marke → є шини
    - Обидва           → komplettraeder
    """
    has_felgen = bool(item.get("hat_felgen") or item.get("pcd") or item.get("zoll"))
    has_reifen = bool(item.get("grosse") or (item.get("marke") and not item.get("felgen_marke")))

    if has_felgen and has_reifen:
        return "komplettraeder"
    if has_felgen:
        return "felgen"
    return "reifen"


# ── База авто ─────────────────────────────────────────────────────────────────

def _get_car_list(item: dict) -> list[str]:
    pcd  = str(item.get("pcd") or "").strip()
    zoll = str(item.get("zoll") or "").strip()

    # Спробуємо витягти з рядка felgen якщо немає окремих полів
    if not pcd or not zoll:
        import re
        felgen_str = str(item.get("felgen") or "")
        if not pcd:
            m = re.search(r"(\d+x[\d.]+)", felgen_str)
            if m:
                pcd = m.group(1)
        if not zoll:
            m = re.search(r"(\d{2})\s*Zoll", felgen_str, re.IGNORECASE)
            if m:
                zoll = m.group(1)

    key = f"{pcd}|{zoll}"
    return CAR_DATABASE.get(key, [])


def _build_passend_section(item: dict) -> str:
    cars = _get_car_list(item)
    if not cars:
        return "Bitte selbst prüfen, ob die Felgen zu Ihrem Fahrzeug passen."
    lines = ["Passend unter anderem für:"]
    for car in cars:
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
Erstelle eine Kleinanzeigen-Anzeige für gebrauchte ALUFELGEN (OHNE Reifen) auf Deutsch.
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
{item.get("set", "4")}x [Felgenmarke] [KBA] [Zoll] Zoll [PCD]

Zum Verkauf stehen {item.get("set", "4")} [Felgenmarke] Alufelgen.

Felgendaten:
[Felgenmarke] [KBA]
[Zoll] Zoll | [PCD] | [ET] | DIA [DIA] | [Lochzahl]-Loch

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
Erstelle eine Kleinanzeigen-Anzeige für KOMPLETTRÄDER (Alufelgen MIT Reifen) auf Deutsch.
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
{item.get("set", "4")}x [Felgenmarke] [KBA] [Zoll] Zoll [PCD] mit [Saison]reifen [Reifengröße]

Zum Verkauf stehen {item.get("set", "4")} [Felgenmarke] Kompletträder mit [Saison]reifen.

Felgendaten:
[Felgenmarke] [KBA]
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
    item — dict з get_tire_with_felgen() (вже змержені дані шини + диску).
    Автоматично визначає тип: reifen / felgen / komplettraeder.
    """
    belastung = item.get("belastung") or ""
    geschw    = item.get("geschw") or ""
    index_str = f"{belastung}{geschw}".strip()

    item_type = _detect_type(item)
    passend   = _build_passend_section(item) if item_type in ("felgen", "komplettraeder") else ""

    if item_type == "reifen":
        prompt = _build_prompt_reifen(item, index_str)
    elif item_type == "felgen":
        prompt = _build_prompt_felgen(item, passend)
    else:
        prompt = _build_prompt_komplett(item, index_str, passend)

    logger.info(f"Generating post: ID={item.get('id')} type={item_type}")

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


# ── Fallback ──────────────────────────────────────────────────────────────────

def _fallback_post(item: dict, item_type: str, index_str: str, passend: str) -> str:
    s       = item.get("set", "4")
    tid     = item.get("id", "")
    comment = item.get("comment", "")
    preis   = item.get("preis", "")

    footer = (
        f"{passend}\n\n" if passend else ""
    ) + (
        "✔ Montage möglich\n"
        "Große Auswahl an gebrauchten Reifen und Alufelgen ständig auf Lager.\n"
        "Bei Interesse gerne melden. Schnelle Antwort.\n\n"
        f"ID {tid}"
    )

    if item_type == "reifen":
        marke   = item.get("marke", "")
        modell  = item.get("modell", "")
        grosse  = item.get("grosse", "")
        dot     = item.get("dot", "")
        saison  = item.get("saison", "")
        profil  = item.get("profil_mm", "")
        return (
            f"{s}x {marke} {modell} {grosse} {saison}\n\n"
            f"Zum Verkauf stehen {s} {marke} Reifen.\n\n"
            f"Reifendaten:\n"
            f"{grosse} {index_str} DOT {dot} {saison}\n"
            f"Profil: {profil} mm\n\n"
            f"{comment}\n\n"
            + footer
        )

    elif item_type == "felgen":
        felgen  = item.get("felgen", "")
        fm      = item.get("felgen_marke", "")
        fmod    = item.get("felgen_modell", "")
        zoll    = item.get("zoll", "")
        pcd     = item.get("pcd", "")
        return (
            f"{s}x {fm} {fmod} {zoll} Zoll {pcd}\n\n"
            f"Zum Verkauf stehen {s} {fm} Alufelgen.\n\n"
            f"Felgendaten:\n{felgen}\n\n"
            f"{comment}\n\n"
            + footer
        )

    else:  # komplettraeder
        felgen  = item.get("felgen", "")
        fm      = item.get("felgen_marke", "")
        fmod    = item.get("felgen_modell", "")
        zoll    = item.get("zoll", "")
        pcd     = item.get("pcd", "")
        marke   = item.get("marke", "")
        modell  = item.get("modell", "")
        grosse  = item.get("grosse", "")
        dot     = item.get("dot", "")
        saison  = item.get("saison", "")
        profil  = item.get("profil_mm", "")
        return (
            f"{s}x {fm} {fmod} {zoll} Zoll {pcd} mit {saison}reifen {grosse}\n\n"
            f"Zum Verkauf stehen {s} {fm} Kompletträder mit {saison}reifen.\n\n"
            f"Felgendaten:\n{felgen}\n\n"
            f"Reifen:\n"
            f"{marke} {modell} {grosse} {index_str} DOT {dot} {saison}\n"
            f"Profil: {profil} mm\n\n"
            f"{comment}\n\n"
            + footer
        )
