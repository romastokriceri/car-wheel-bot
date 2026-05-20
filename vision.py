from __future__ import annotations
import json
import logging
import google.generativeai as genai
from PIL import Image
import io
from config import GEMINI_API_KEY

logger = logging.getLogger(__name__)

genai.configure(api_key=GEMINI_API_KEY)
_model = genai.GenerativeModel("gemini-2.5-flash")

PROMPT = """
Du siehst ein oder mehrere Fotos von Reifen (möglicherweise mit Felgen).
Extrahiere alle sichtbaren Daten und antworte NUR als JSON (kein Markdown, kein Text davor/danach):

{
  "marke": "Michelin",
  "modell": "Primacy 4",
  "grosse": "215/55 R17",
  "dot": "2119",
  "saison": "Sommer",
  "profil_mm": "7",
  "belastung": "102",
  "geschw": "V",
  "hat_felgen": true,
  "felgen_grosse": "7J x 17",
  "felgen_lochkreis": "5x112",
  "felgen_einpresstiefe": "ET35",
  "felgen_material": "Alufelge"
}

Regeln:
- saison: nur "Sommer", "Winter" oder "Ganzjahres"
- profil_mm: Zahl als String, z.B. "6" oder "6-7" wenn unterschiedlich
- belastung: Lastindex als String, z.B. "102"
- geschw: Geschwindigkeitsindex als Buchstabe, z.B. "V", "H", "W"
- grosse: immer im Format "215/55 R17" (mit Leerzeichen vor R)
- hat_felgen: true wenn Felgen sichtbar sind, sonst false
- felgen_grosse: z.B. "7J x 17" (Breite x Durchmesser), null wenn nicht erkennbar
- felgen_lochkreis: z.B. "5x112", null wenn nicht erkennbar
- felgen_einpresstiefe: z.B. "ET35", null wenn nicht erkennbar
- felgen_material: "Alufelge" oder "Stahlfelge", null wenn nicht erkennbar
- Wenn du etwas nicht erkennst: null
- Kein Feld "zustand"
"""


async def analyze_tire_photos(photos: list[bytes]) -> dict:
    """
    Відправляє одне або кілька фото в Gemini Vision та повертає розпізнані дані шини.
    Групує всі фото в один запит для кращого розпізнавання.
    """
    try:
        images = []
        for pb in photos:
            img = Image.open(io.BytesIO(pb))
            images.append(img)

        content = [PROMPT] + images
        response = _model.generate_content(content)
        raw = response.text.strip()

        # Чистимо від можливих ```json ... ``` блоків
        if "```" in raw:
            parts = raw.split("```")
            for part in parts:
                part = part.strip()
                if part.startswith("json"):
                    part = part[4:].strip()
                if part.startswith("{"):
                    raw = part
                    break

        data = json.loads(raw)
        # Видаляємо zustand на випадок якщо model поверне
        data.pop("zustand", None)
        logger.info(f"Vision result ({len(photos)} photos): {data}")
        return data

    except json.JSONDecodeError as e:
        logger.error(f"Vision JSON parse error: {e} | raw: {response.text[:200]}")
        return {}
    except Exception as e:
        logger.error(f"Vision error: {e}")
        return {}


# Залишаємо для сумісності (один фото)
async def analyze_tire_photo(photo_bytes: bytes) -> dict:
    return await analyze_tire_photos([photo_bytes])


def format_tire_summary(data: dict) -> str:
    """Форматує дані шини для показу в Telegram"""
    def v(key, fallback="—"):
        val = data.get(key)
        return str(val) if val else fallback

    lines = [
        f"🔹 Марка:           *{v('marke')}*",
        f"🔹 Модель:          *{v('modell')}*",
        f"🔹 Розмір:          *{v('grosse')}*",
        f"🔹 DOT:             *{v('dot')}*",
        f"🔹 Сезон:           *{v('saison')}*",
        f"🔹 Профіль:         *{v('profil_mm')} мм*",
        f"🔹 Belastungsindex: *{v('belastung')}*",
        f"🔹 Geschw.index:    *{v('geschw')}*",
    ]

    if data.get("hat_felgen"):
        lines.append("")
        lines.append("🔧 *Felgen erkannt:*")
        if data.get("felgen_grosse"):
            lines.append(f"   Größe:        *{data['felgen_grosse']}*")
        if data.get("felgen_lochkreis"):
            lines.append(f"   Lochkreis:    *{data['felgen_lochkreis']}*")
        if data.get("felgen_einpresstiefe"):
            lines.append(f"   Einpresstiefe: *{data['felgen_einpresstiefe']}*")
        if data.get("felgen_material"):
            lines.append(f"   Material:     *{data['felgen_material']}*")

    return "\n".join(lines)
