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
Du siehst ein oder mehrere Fotos von Reifen und/oder Felgen.
Deine ERSTE Aufgabe: Bestimme den product_type anhand dieser visuellen Merkmale:

  "tire"            — Nur ein Reifen (Gummi) ohne Felge. Erkennbar an:
                      schwarzem Gummi, sichtbarer Lauffläche/Profil, Seitenwand mit
                      Aufschriften (Marke, Größe, DOT). Kein Metall/Speichen sichtbar.

  "tire_with_felge" — Reifen ist auf eine Felge aufgezogen (komplettes Rad).
                      Erkennbar daran, dass Gummi UND Metallfelge zusammen sichtbar
                      sind — Speichen, Nabenloch oder Felgenhorn sind durch/neben
                      dem Reifen erkennbar.

  "felge"           — Nur eine Felge / ein Rad ohne Reifen. Erkennbar an:
                      freiliegendem Metall (Alu oder Stahl), sichtbaren Speichen,
                      Schraubenlöchern, Nabenloch. Kein Gummi/Lauffläche sichtbar.

Antworte NUR als JSON (kein Markdown, kein Text davor/danach):

{
  "product_type": "tire",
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
  "felgen_material": "Alufelge",
  "felgen_dia": null,
  "kba": "0588 AMF"
}

Regeln:
- product_type: PFLICHTFELD — genau einer der drei oben beschriebenen Werte
- hat_felgen: true bei "tire_with_felge" oder "felge", sonst false
- saison: nur "Sommer", "Winter" oder "Ganzjahres" — nur bei Reifen befüllbar
- profil_mm: Zahl als String, z.B. "6" oder "6-7" wenn unterschiedlich — nur bei Reifen
- belastung: Lastindex als String, z.B. "102" — nur bei Reifen
- geschw: Geschwindigkeitsindex als Buchstabe, z.B. "V", "H", "W" — nur bei Reifen
- grosse: immer im Format "215/55 R17" (mit Leerzeichen vor R) — NUR für Reifen
- felgen_grosse: Felgenbreite × Durchmesser, z.B. "7J x 17" oder "8,5J x 18", null wenn nicht erkennbar
- felgen_lochkreis: z.B. "5x112", null wenn nicht erkennbar
- felgen_einpresstiefe: z.B. "ET35" oder "IS24" (BMW), null wenn nicht erkennbar
- felgen_material: "Alufelge" oder "Stahlfelge", null wenn nicht erkennbar
- felgen_dia: Nabenbohrung als String z.B. "57.1", null wenn nicht erkennbar
- kba: KBA-Schlüsselnummer im Format "HSN TSN", z.B. "0588 AMF" oder "1234 XYZ".
       HSN = 4-stellige Herstellerschlüsselnummer, TSN = 3-stellige Typschlüsselnummer.
       Erkennbar auf Reifenetiketten, Felgenaufklebern oder eingestanzten Zahlen.
       null wenn nicht erkennbar.
- Wenn du etwas nicht erkennst: null
- Kein Feld "zustand"
- Bei "felge": marke/modell/grosse/dot/saison/profil_mm/belastung/geschw sind null
- Bei "tire": alle felgen_* Felder sind null, hat_felgen ist false
"""


async def analyze_tire_photos(photos: list[bytes]) -> dict:
    """
    Відправляє одне або кілька фото в Gemini Vision та повертає розпізнані дані.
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
        data.pop("zustand", None)

        # Гарантуємо наявність product_type
        if "product_type" not in data or data["product_type"] not in ("tire", "tire_with_felge", "felge"):
            has_tire_data  = bool(data.get("marke") or data.get("grosse") or data.get("modell")
                                  or data.get("dot") or data.get("profil_mm"))
            has_felge_data = bool(data.get("felgen_lochkreis") or data.get("felgen_grosse")
                                  or data.get("felgen_einpresstiefe") or data.get("felgen_material"))
            hat_felgen     = bool(data.get("hat_felgen"))

            if has_tire_data and (has_felge_data or hat_felgen):
                data["product_type"] = "tire_with_felge"
            elif has_felge_data and not has_tire_data:
                data["product_type"] = "felge"
            elif hat_felgen and not has_tire_data:
                data["product_type"] = "felge"
            else:
                data["product_type"] = "tire"
            logger.warning(f"product_type missing — inferred: {data['product_type']}")

        # Нормалізуємо KBA: очищаємо пробіли, перевіряємо формат HSN(4) + TSN(3)
        kba_raw = data.get("kba")
        if kba_raw and isinstance(kba_raw, str):
            kba_clean = kba_raw.strip().upper()
            parts = kba_clean.split()
            if len(parts) == 2 and len(parts[0]) == 4 and len(parts[1]) == 3:
                data["kba"] = f"{parts[0]} {parts[1]}"
            else:
                # Спроба витягти без пробілу: "0588AMF" → "0588 AMF"
                kba_nospace = kba_clean.replace(" ", "")
                if len(kba_nospace) == 7:
                    data["kba"] = f"{kba_nospace[:4]} {kba_nospace[4:]}"
                else:
                    logger.warning(f"KBA format unrecognized, setting null: {kba_raw!r}")
                    data["kba"] = None
        else:
            data["kba"] = None

        # Синхронізуємо hat_felgen та зайві поля з product_type
        if data["product_type"] == "tire":
            data["hat_felgen"] = False
            for key in ("felgen_grosse", "felgen_lochkreis", "felgen_einpresstiefe",
                        "felgen_material", "felgen_dia"):
                data[key] = None
        elif data["product_type"] == "felge":
            data["hat_felgen"] = True
            for key in ("marke", "modell", "grosse", "dot", "saison",
                        "profil_mm", "belastung", "geschw"):
                data.setdefault(key, None)
        elif data["product_type"] == "tire_with_felge":
            data["hat_felgen"] = True

        logger.info(f"Vision result ({len(photos)} photos): {data}")
        return data

    except json.JSONDecodeError as e:
        logger.error(f"Vision JSON parse error: {e} | raw: {response.text[:200]}")
        return {}
    except Exception as e:
        logger.error(f"Vision error: {e}")
        return {}


async def analyze_tire_photo(photo_bytes: bytes) -> dict:
    return await analyze_tire_photos([photo_bytes])


def format_tire_summary(data: dict) -> str:
    """Форматує дані для показу в Telegram"""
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

    if data.get("kba"):
        lines.append(f"🔹 KBA:             *{data['kba']}*")

    if data.get("hat_felgen"):
        lines.append("")
        lines.append("🔧 *Felgen erkannt:*")
        if data.get("felgen_grosse"):
            lines.append(f"   Größe:         *{data['felgen_grosse']}*")
        if data.get("felgen_lochkreis"):
            lines.append(f"   Lochkreis:     *{data['felgen_lochkreis']}*")
        if data.get("felgen_einpresstiefe"):
            lines.append(f"   Einpresstiefe: *{data['felgen_einpresstiefe']}*")
        if data.get("felgen_material"):
            lines.append(f"   Material:      *{data['felgen_material']}*")
        if data.get("felgen_dia"):
            lines.append(f"   DIA:           *{data['felgen_dia']}*")

    return "\n".join(lines)
