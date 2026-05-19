import logging
import anthropic
from config import ANTHROPIC_API_KEY

logger = logging.getLogger(__name__)

_client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


def generate_kleinanzeigen_post(tire: dict) -> str:
    """
    Генерує готовий текст оголошення для Kleinanzeigen.
    tire — dict з даними шини з Google Sheets.
    """
    comment   = tire.get("comment") or ""
    set_count = tire.get("set") or "4"
    profil    = tire.get("profil_mm") or ""
    belastung = tire.get("belastung") or ""
    geschw    = tire.get("geschw") or ""
    index_str = f"{belastung}{geschw}".strip()

    prompt = f"""
Erstelle eine Kleinanzeigen-Anzeige für gebrauchte Reifen auf Deutsch.
Nutze NUR diese Daten:

Marke: {tire.get("marke", "")}
Modell: {tire.get("modell", "")}
Größe: {tire.get("grosse", "")}
DOT: {tire.get("dot", "")}
Saison: {tire.get("saison", "")}
Set: {set_count}x
Profil: {profil} mm
Lastindex: {index_str}
Preis: {tire.get("preis", "")}
Zustand/Kommentar: {comment}
ID: {tire.get("id", "")}

Vorlage (halte dich genau daran):
---
[Set]x [Marke] [Modell] [Größe]

Beschreibung
Zum Verkauf stehen [Set] [Marke] Reifen.

Reifendaten:
[Größe] [Lastindex] DOT [DOT] [Saison]
Profil: [Profil] mm

[Kurze ehrliche Beschreibung des Zustands, 1-2 Sätze]

Montage möglich
Große Auswahl an gebrauchten Reifen und Alufelgen ständig auf Lager.
Bei Interesse gerne melden. Schnelle Antwort.

ID [ID]
---

Antworte NUR mit dem fertigen Anzeigentext. Kein "Hier ist..." davor.
"""

    try:
        response = _client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=800,
            messages=[{"role": "user", "content": prompt}],
        )
        text = response.content[0].text.strip()
        logger.info(f"Post generated for tire {tire.get('id')}")
        return text

    except Exception as e:
        logger.error(f"Post generation error: {e}")
        return _fallback_post(tire)


def _fallback_post(tire: dict) -> str:
    """Простий шаблон якщо Claude недоступний"""
    profil    = tire.get("profil_mm") or ""
    belastung = tire.get("belastung") or ""
    geschw    = tire.get("geschw") or ""
    index_str = f"{belastung}{geschw}".strip()

    return (
        f"{tire.get('set', '4')}x {tire.get('marke', '')} "
        f"{tire.get('modell', '')} {tire.get('grosse', '')}\n\n"
        f"Beschreibung\n"
        f"Zum Verkauf stehen {tire.get('set', '4')} {tire.get('marke', '')} Reifen.\n\n"
        f"Reifendaten:\n"
        f"{tire.get('grosse', '')} {index_str} DOT {tire.get('dot', '')} {tire.get('saison', '')}\n"
        f"Profil: {profil} mm\n\n"
        f"{tire.get('comment', '')}\n\n"
        f"Montage möglich\n"
        f"Bei Interesse gerne melden. Schnelle Antwort.\n\n"
        f"ID {tire.get('id', '')}"
    )
