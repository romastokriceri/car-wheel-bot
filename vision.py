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
Du siehst ein Foto eines Reifens oder mehrerer Reifen.
Extrahiere alle sichtbaren Daten und antworte NUR als JSON (kein Markdown, kein Text davor/danach):

{
  "marke": "Michelin",
  "modell": "Primacy 4",
  "grosse": "215/55 R17",
  "dot": "2119",
  "saison": "Sommer",
  "profil_mm": "7",
  "zustand": "gut",
  "belastung": "102",
  "geschw": "V"
}

Regeln:
- saison: nur "Sommer", "Winter" oder "Ganzjahres"
- profil_mm: Zahl als String, z.B. "6" oder "6-7" wenn unterschiedlich
- zustand: "neuwertig", "gut", "gebraucht" oder "schlecht"
- belastung: Lastindex als String, z.B. "102" (steht auf der Reifenflanke nach der Größe)
- geschw: Geschwindigkeitsindex als Buchstabe, z.B. "V", "H", "W"
- Wenn du etwas nicht erkennst: null
- grosse: immer im Format "215/55 R17" (mit Leerzeichen vor R)
"""


async def analyze_tire_photo(photo_bytes: bytes) -> dict:
    """
    Відправляє фото в Gemini Vision та повертає розпізнані дані шини.
    Повертає dict або порожній dict якщо розпізнати не вдалось.
    """
    try:
        image = Image.open(io.BytesIO(photo_bytes))

        # Gemini приймає PIL Image напряму
        response = _model.generate_content([PROMPT, image])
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
        logger.info(f"Vision result: {data}")
        return data

    except json.JSONDecodeError as e:
        logger.error(f"Vision JSON parse error: {e} | raw: {response.text[:200]}")
        return {}
    except Exception as e:
        logger.error(f"Vision error: {e}")
        return {}


def format_tire_summary(data: dict) -> str:
    """Форматує дані шини для показу в Telegram"""
    def v(key, fallback="—"):
        val = data.get(key)
        return str(val) if val else fallback

    lines = [
        f"🔹 Марка:          *{v('marke')}*",
        f"🔹 Модель:         *{v('modell')}*",
        f"🔹 Розмір:         *{v('grosse')}*",
        f"🔹 DOT:            *{v('dot')}*",
        f"🔹 Сезон:          *{v('saison')}*",
        f"🔹 Профіль:        *{v('profil_mm')} мм*",
        f"🔹 Belastungsindex: *{v('belastung')}*",
        f"🔹 Geschw.index:   *{v('geschw')}*",
        f"🔹 Стан:           *{v('zustand')}*",
    ]
    return "\n".join(lines)
