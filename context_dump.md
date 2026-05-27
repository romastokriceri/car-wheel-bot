# PROJECT CONTEXT — carwheel-bot


## app/bot.py
```python
from __future__ import annotations
import io
import logging
import os
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardRemove,
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ConversationHandler, ContextTypes, filters,
)
from telegram.error import BadRequest
from config import TELEGRAM_BOT_TOKEN, ALLOWED_USER_ID
from vision import analyze_tire_photos, format_tire_summary
from cloudinary_handler import upload_quick_photo, upload_gallery_photo
from sheets import (
    add_tire, get_tire_by_id, get_tire_with_felgen,
    get_recent_tires, get_recent_felgen,
    _get_sheet, get_next_id, _build_felgen_str,
    add_felge, get_next_felge_id, _get_felgen_sheet,
)
from photos_sheet import (
    add_photo, get_quick_url, get_gallery_urls,
    get_gallery_count as photos_gallery_count, mark_used_in_post,
)
from post_generator import generate_kleinanzeigen_post
from wheel_database import format_fitment_report, parse_wheel_string
from image_processor import process_photo

os.makedirs("logs", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("logs/bot.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)

# ── Стани ─────────────────────────────────────────────────────────────────────
(
    ADD_PHOTOS,
    ADD_CONFIRM,
    ADD_EDIT_FIELD,
    ADD_EDIT_VALUE,
    ADD_EDIT_SIZE_R,
    ADD_EDIT_SIZE_WH,
    ADD_FELGEN,
    ADD_FELGEN_VALUE,
    ADD_PRICE,
    ADD_SET,
    GALLERY_ID,
    GALLERY_WAIT,
    POST_ID,        # чекаємо ID для генерації посту
    # ── Додавання диска ──
    FELGE_PCD,
    FELGE_ET,
    FELGE_ZOLL,
    FELGE_DIA,
    FELGE_LOCH,
    FELGE_PRICE,
    FELGE_SET,
    FELGE_CONFIRM,
    CROP_WAIT,       # чекаємо фото для обробки
) = range(22)

# ── Дані для підказок ─────────────────────────────────────────────────────────
BRAND_MODELS: dict[str, list[str]] = {
    "Continental": ["ContiSportContact 5", "ContiSportContact 6", "PremiumContact 6",
                    "PremiumContact 7", "EcoContact 6", "WinterContact TS 860",
                    "WinterContact TS 870", "AllSeasonContact 2"],
    "Michelin":    ["Primacy 4", "Primacy 5", "Pilot Sport 4", "Pilot Sport 4S",
                    "Pilot Sport 5", "CrossClimate 2", "Alpin 6", "e.Primacy"],
    "Pirelli":     ["P Zero", "P Zero PZ4", "Cinturato P7", "Scorpion Verde",
                    "Scorpion Zero", "Winter Sottozero 3", "Ice Zero 2"],
    "Nokian":      ["Hakkapeliitta 9", "Hakkapeliitta R3", "WR D4",
                    "Seasonproof 1", "Powerproof 1", "Hakka Blue 3"],
    "Goodyear":    ["Eagle F1 Asymmetric 5", "Eagle F1 Asymmetric 6",
                    "EfficientGrip 2", "UltraGrip 9+", "UltraGrip Performance+",
                    "Vector 4Seasons Gen-3"],
    "Bridgestone": ["Turanza T005", "Turanza T006", "Potenza Sport",
                    "Blizzak LM005", "Weather Control A005 EVO"],
    "Dunlop":      ["Sport Maxx RT2", "SportMaxx 060+", "Winter Sport 5",
                    "SP Winter Sport 4D", "All Season Maxx AS1"],
    "Hankook":     ["Ventus S1 evo3", "Ventus S1 evo2", "Ventus Prime4",
                    "Kinergy 4S2", "Winter i*cept evo3", "Dynapro AT2"],
    "Falken":      ["Azenis FK520", "Azenis FK510", "Euroall Season AS210",
                    "Eurowinter HS01", "Wildpeak AT3W"],
    "Yokohama":    ["Advan Sport V107", "BluEarth-GT AE51",
                    "BluEarth-4S AW21", "W.Drive V905"],
}

SIZE_BY_R: dict[str, list[str]] = {
    "R15": ["195/65 R15", "205/65 R15", "185/60 R15", "205/60 R15"],
    "R16": ["205/55 R16", "215/55 R16", "205/60 R16", "225/55 R16", "195/55 R16"],
    "R17": ["225/45 R17", "225/50 R17", "215/55 R17", "235/45 R17",
            "205/50 R17", "245/45 R17", "255/40 R17"],
    "R18": ["225/40 R18", "245/40 R18", "225/45 R18", "235/40 R18",
            "255/35 R18", "265/35 R18"],
    "R19": ["245/40 R19", "255/40 R19", "235/35 R19", "275/35 R19"],
    "R20": ["245/35 R20", "255/35 R20", "275/30 R20", "265/35 R20"],
    "R21": ["275/35 R21", "265/35 R21", "255/40 R21"],
}

FELGEN_SIZES = [
    "7J x 17 | 5x112 | ET35",
    "7.5J x 18 | 5x112 | ET35",
    "8J x 18 | 5x114.3 | ET35",
    "7J x 16 | 5x112 | ET38",
    "8.5J x 19 | 5x112 | ET33",
    "8J x 17 | 5x120 | ET34",
    "6.5J x 15 | 4x100 | ET38",
]

FIELD_LABELS = {
    "marke":     "Марка",
    "modell":    "Модель",
    "grosse":    "Розмір",
    "dot":       "DOT",

... [1724 lines truncated]
```


## app/vision.py
```python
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

... [83 lines truncated]
```


## app/sheets.py
```python
from __future__ import annotations
import logging
import gspread
from google.oauth2.service_account import Credentials
from config import (
    # Tires
    GOOGLE_SHEETS_ID, GOOGLE_CREDENTIALS_FILE, SHEET_NAME, ROW_WIDTH,
    COL_ID, COL_MARKE, COL_MODELL, COL_GROSSE, COL_DOT, COL_SAISON,
    COL_SET, COL_DURCHSCHNITT, COL_BELASTUNG, COL_GESCHW,
    COL_FELGEN, COL_COMMENT, COL_PREIS, COL_AK_LINK, COL_PHOTO_FOLDER,
    # Felgen (Диски)
    FELGEN_SHEET_ID, FELGEN_SHEET_NAME,
    FCOL_ID, FCOL_MARKE, FCOL_MODELL, FCOL_SET, FCOL_STANDORT,
    FCOL_PREIS, FCOL_GROSSE, FCOL_PCD, FCOL_ET, FCOL_ZOLL, FCOL_DIA, FCOL_LOCHZAHL,
    FCOL_COMMENT, FCOL_PHOTO_FOLDER,  # ← додано FCOL_COMMENT
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


# ── Клієнт / підключення ──────────────────────────────────────────────────────

def _get_client() -> gspread.Client:
    creds = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
    return gspread.authorize(creds)


def _get_sheet() -> gspread.Worksheet:
    """Аркуш Tires (головна таблиця шин)."""
    return _get_client().open_by_key(GOOGLE_SHEETS_ID).worksheet(SHEET_NAME)


# ── Допоміжні ─────────────────────────────────────────────────────────────────

def _col_letter(n: int) -> str:
    result = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        result = chr(65 + rem) + result
    return result


def _normalize_id(raw: str) -> str:
    """'47' або '0047' → '0047'"""
    s = str(raw).strip()
    return str(int(s)).zfill(4) if s.isdigit() else s


def _parse_et(raw: str) -> str:
    """'IS 24' → 'IS24', '38' → 'ET38', '' → ''"""
    s = str(raw).strip()
    if not s:
        return ""
    if s.upper().startswith("IS"):
        digits = s.upper().replace("IS", "").strip()
        return f"IS{digits}"
    if s.isdigit():
        return f"ET{s}"
    return s


def _parse_dia(raw: str) -> str:
    """
    '70.0mm X 57.1mm' → '70.1 / 57.1'  (зберігаємо обидва значення)
    '57.1' → '57.1'
    """
    s = str(raw).strip()
    if not s:
        return ""
    if "X" in s.upper():
        parts = [p.strip().lower().replace("mm", "").strip() for p in s.upper().split("X")]
        return " / ".join(p for p in parts if p)
    return s.lower().replace("mm", "").strip()


# ── TIRES таблиця ─────────────────────────────────────────────────────────────

def get_next_id(sheet: gspread.Worksheet) -> str:
    all_vals = sheet.col_values(COL_ID)
    numeric = [int(v) for v in all_vals if str(v).strip().isdigit()]
    next_num = (max(numeric) + 1) if numeric else 1
    result = str(next_num).zfill(4)
    logger.info(f"get_next_id → {result}")
    return result


def _build_felgen_str(vision_data: dict) -> str:
    """В колонку Felgen пишемо тільки матеріал: Alufelge / Stahlfelge."""
    if vision_data.get("felgen"):
        return str(vision_data["felgen"])
    if vision_data.get("hat_felgen"):
        return vision_data.get("felgen_material") or "Ja"
    return ""


def add_tire(vision_data: dict, price: str, set_count: str, tire_id: str) -> str:
    sheet = _get_sheet()
    folder_path = f"tires/{tire_id}"
    felgen_str  = _build_felgen_str(vision_data)

    width = COL_PHOTO_FOLDER - COL_ID + 1
    row   = [""] * width

    def cell(col: int) -> int:
        return col - COL_ID

    row[cell(COL_ID)]           = int(tire_id)
    row[cell(COL_MARKE)]        = vision_data.get("marke") or ""
    row[cell(COL_MODELL)]       = vision_data.get("modell") or ""
    row[cell(COL_GROSSE)]       = vision_data.get("grosse") or ""
    row[cell(COL_DOT)]          = vision_data.get("dot") or ""
    row[cell(COL_SAISON)]       = vision_data.get("saison") or ""
    row[cell(COL_SET)]          = set_count
    row[cell(COL_DURCHSCHNITT)] = vision_data.get("profil_mm") or ""
    row[cell(COL_BELASTUNG)]    = vision_data.get("belastung") or ""

... [319 lines truncated]
```


## app/photos_sheet.py
```python
from __future__ import annotations
import logging
from datetime import datetime, timezone
from typing import Optional
import gspread
from google.oauth2.service_account import Credentials
from config import (
    GOOGLE_CREDENTIALS_FILE,
    GOOGLE_SHEETS_ID,           # Photos — той самий spreadsheet!
    PHOTOS_SHEET_ID,
    PHOTOS_SHEET_NAME, PHOTOS_DATA_START,
    PCOL_TIRE_ID, PCOL_TYPE, PCOL_CLOUDINARY_ID,
    PCOL_URL, PCOL_UPLOADED_AT, PCOL_USED_IN_POST, PCOL_INDEX,
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def _get_sheet() -> gspread.Worksheet:
    creds  = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
    client = gspread.authorize(creds)
    # Photos завжди в тому самому spreadsheet що й Tires
    spreadsheet = client.open_by_key(GOOGLE_SHEETS_ID)
    try:
        return spreadsheet.worksheet(PHOTOS_SHEET_NAME)
    except gspread.WorksheetNotFound:
        available = [ws.title for ws in spreadsheet.worksheets()]
        logger.error(
            f"Аркуш '{PHOTOS_SHEET_NAME}' не знайдено. "
            f"Доступні аркуші: {available}"
        )
        raise


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def _cloudinary_id_from_url(url: str) -> str:
    try:
        path = url.split("/upload/")[-1]
        parts = path.split("/")
        if parts[0].startswith("v") and parts[0][1:].isdigit():
            parts = parts[1:]
        parts[-1] = parts[-1].rsplit(".", 1)[0]
        return "/".join(parts)
    except Exception:
        return url


def _fmt_id(tire_id: str) -> str:
    try:
        return str(int(tire_id)).zfill(4)
    except ValueError:
        return tire_id


def add_photo(tire_id: str, photo_type: str, url: str,
              index: int = 0, public_id: str = "") -> bool:
    """
    Додає рядок в Photos. Колонки B..H:
    B=Tire_ID, C=Type, D=Cloudinary_ID, E=URL,
    F=Uploaded_At, G=Used_In_Post, H=Index
    """
    try:
        sheet = _get_sheet()
        tid   = _fmt_id(tire_id)
        cid   = public_id if public_id else _cloudinary_id_from_url(url)

        all_b    = sheet.col_values(PCOL_TIRE_ID)
        next_row = max(len(all_b) + 1, PHOTOS_DATA_START)

        row = [tid, photo_type, cid, url, _now(), "FALSE",
               index if photo_type == "gallery" else 0]

        sheet.update(
            f"B{next_row}:H{next_row}",
            [row],
            value_input_option="USER_ENTERED",
        )
        logger.info(f"Photos: row {next_row} | {photo_type} tire={tid} idx={index} cid={cid}")
        return True

    except Exception as e:
        logger.error(f"add_photo error: {e}", exc_info=True)
        return False


def get_photos(tire_id: str, photo_type: Optional[str] = None) -> list[dict]:
    """Повертає фото для tire_id. Заголовки в рядку 2 → head=2."""
    try:
        sheet = _get_sheet()
        tid   = _fmt_id(tire_id)

        all_rows = sheet.get_all_records(
            head=2,
            default_blank="",
            numericise_ignore=["all"],
        )

        def match(r):
            return (
                _fmt_id(str(r.get("Tire_ID", ""))) == tid
                and (not photo_type or r.get("Type", "") == photo_type)
            )

        rows = [r for r in all_rows if match(r)]
        rows.sort(key=lambda r: (0, 0) if r.get("Type") == "quick" else (1, int(r.get("Index", 0) or 0)))
        return rows

    except Exception as e:
        logger.error(f"get_photos error: {e}")
        return []



... [33 lines truncated]
```


## app/cloudinary_handler.py
```python
import logging
import cloudinary
import cloudinary.uploader
import cloudinary.api
from config import CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, CLOUDINARY_API_SECRET

logger = logging.getLogger(__name__)

cloudinary.config(
    cloud_name=CLOUDINARY_CLOUD_NAME,
    api_key=CLOUDINARY_API_KEY,
    api_secret=CLOUDINARY_API_SECRET,
    secure=True,
)

FOLDER_BASE = "tires"


def _folder(tire_id: str) -> str:
    return f"{FOLDER_BASE}/{tire_id}"


def _public_id(tire_id: str, index: int) -> str:
    # БЕЗ папки в public_id — тільки ім'я файлу
    return f"{tire_id}_{index}"


def _upload(photo_bytes: bytes, tire_id: str, filename: str) -> tuple[str, str]:
    """Базовий upload — folder окремо, filename окремо."""
    result = cloudinary.uploader.upload(
        photo_bytes,
        public_id=filename,          # тільки ім'я: "0052_1"
        folder=_folder(tire_id),     # тільки папка: "tires/0052"
        overwrite=True,
        resource_type="image",
        quality="auto",
        fetch_format="auto",
        use_filename=False,
    )
    url = result["secure_url"]
    logger.info(f"Uploaded {filename} → {url}")
    return url, result["public_id"]


def upload_quick_photo(photo_bytes: bytes, tire_id: str) -> tuple[str, str]:
    return _upload(photo_bytes, tire_id, f"{tire_id}_quick")


def upload_gallery_photo(photo_bytes: bytes, tire_id: str, index: int) -> tuple[str, str]:
    return _upload(photo_bytes, tire_id, f"{tire_id}_{index}")


def get_all_photo_urls(tire_id: str) -> list[str]:
    try:
        result = (
            cloudinary.Search()
            .expression(f"folder:{_folder(tire_id)}")
            .with_field("secure_url")
            .max_results(20)
            .execute()
        )

        resources = result.get("resources", [])

        def sort_key(r):
            pid = r["public_id"].split("/")[-1]
            if pid.endswith("_quick"):
                return (0, 0)
            try:
                n = int(pid.rsplit("_", 1)[-1])
                return (1, n)
            except ValueError:
                return (2, 0)

        resources.sort(key=sort_key)
        urls = [r["secure_url"] for r in resources]
        logger.info(f"Found {len(urls)} photos for {tire_id}")
        return urls

    except Exception as e:
        logger.error(f"Cloudinary list error for {tire_id}: {e}")
        return []


def get_gallery_count(tire_id: str) -> int:
    urls = get_all_photo_urls(tire_id)
    return sum(1 for u in urls if "_quick" not in u)
```


## app/post_generator.py
```python
from __future__ import annotations

import re
import logging

logger = logging.getLogger(__name__)

# ── OEM-марки (додавати "Original" в тайтл) ──────────────────────────────────

_OEM_BRANDS = {"toyota", "bmw", "vw"}


def _is_oem(marke: str) -> bool:
    return marke.strip().lower() in _OEM_BRANDS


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


# ── Нормалізація ET (BMW: IS24 → 24) ─────────────────────────────────────────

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
    """'0021' → '21', '013' → '13', '5' → '5'"""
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

... [246 lines truncated]
```


## app/config.py
```python
from __future__ import annotations
import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN       = os.environ["TELEGRAM_BOT_TOKEN"]
ALLOWED_USER_ID          = int(os.environ["ALLOWED_USER_ID"])

CLOUDINARY_CLOUD_NAME    = os.environ["CLOUDINARY_CLOUD_NAME"]
CLOUDINARY_API_KEY       = os.environ["CLOUDINARY_API_KEY"]
CLOUDINARY_API_SECRET    = os.environ["CLOUDINARY_API_SECRET"]

GOOGLE_SHEETS_ID         = os.environ["GOOGLE_SHEETS_ID"]
GOOGLE_CREDENTIALS_FILE  = os.environ.get("GOOGLE_CREDENTIALS_FILE", "credentials.json")

GEMINI_API_KEY           = os.environ["GEMINI_API_KEY"]
ANTHROPIC_API_KEY        = os.environ["ANTHROPIC_API_KEY"]

# ── Головна таблиця Tires ─────────────────────────────────────────────────────
# A(1) = Status  ← ТІЛЬКИ РУЧНА
# B(2) = Status (dropdown) ← ТІЛЬКИ РУЧНА
# C(3) = ID
# D(4) = Marke
# E(5) = Modell
# F(6) = Größe
# G(7) = Dot
# H(8) = Saison
# I(9) = Set
# J(10)= Durchschnitt (Profil mm)
# K(11)= Belastungsindex
# L(12)= Geschwindigkeitsindex
# M(13)= Felgen
# N(14)= Comment
# O(15)= Preis
# P(16)= Montage
# Q(17)= AK_Link
# R(18)= Verkaufsdatum
# S(19)= Einkaufspreis
# T(20)= Einkaufsdatum
# U(21)= Photo_Folder
SHEET_NAME           = "Tires"

COL_ID               = 3   # C
COL_MARKE            = 4   # D
COL_MODELL           = 5   # E
COL_GROSSE           = 6   # F
COL_DOT              = 7   # G
COL_SAISON           = 8   # H
COL_SET              = 9   # I
COL_DURCHSCHNITT     = 10  # J
COL_BELASTUNG        = 11  # K
COL_GESCHW           = 12  # L
COL_FELGEN           = 13  # M
COL_COMMENT          = 14  # N
COL_PREIS            = 15  # O
COL_MONTAGE          = 16  # P
COL_AK_LINK          = 17  # Q
COL_VERKAUF_DAT      = 18  # R
COL_EINKAUF_PR       = 19  # S
COL_EINKAUF_DAT      = 20  # T
COL_PHOTO_FOLDER     = 21  # U

ROW_WIDTH            = 21

# ── Таблиця Photos ────────────────────────────────────────────────────────────
PHOTOS_SHEET_ID      = os.environ["PHOTOS_SHEET_ID"]
PHOTOS_SHEET_NAME    = "Photos"
PHOTOS_DATA_START    = 3

PCOL_TIRE_ID         = 2   # B
PCOL_TYPE            = 3   # C
PCOL_CLOUDINARY_ID   = 4   # D
PCOL_URL             = 5   # E
PCOL_UPLOADED_AT     = 6   # F
PCOL_USED_IN_POST    = 7   # G
PCOL_INDEX           = 8   # H
PCOL_WIDTH_HEIGHT    = 9   # I
PCOL_FILE_SIZE       = 10  # J
PCOL_NOTES           = 11  # K

# ── Таблиця Диски (окремий spreadsheet) ───────────────────────────────────────
# A(1)  = порожня
# B(2)  = порожня
# C(3)  = ID
# D(4)  = Reifen  (марка диску, напр. "Autec", "BMW")
# E(5)  = Modell  (KBA номер, напр. "KBA 52878")
# F(6)  = Anzahl im Set
# G(7)  = Standort
# H(8)  = Preis
# I(9)  = Größe   (напр. "7,5J x 17") ← раніше порожня
# J(10) = PCD     (напр. "5x112")
# K(11) = ET      (напр. "35" або "IS 24")
# L(12) = Zoll    (напр. "18")
# M(13) = DIA     (напр. "57.1" або "70.0mm X 57.1mm")
# N(14) = Anzahl der Löcher
# O(15) = Photo_Folder  (напр. "felgen/0022")
# P(16) = Kommentar     ← НОВА КОЛОНКА
FELGEN_SHEET_ID      = os.environ.get("FELGEN_SHEET_ID", "1ut80gviv1U2TaTi2SnvYUhVKemJkAIQOnVWAvsvV-sI")
FELGEN_SHEET_NAME    = "Диски"

FCOL_ID              = 3   # C
FCOL_MARKE           = 4   # D
FCOL_MODELL          = 5   # E
FCOL_SET             = 6   # F
FCOL_STANDORT        = 7   # G
FCOL_PREIS           = 8   # H
FCOL_GROSSE          = 9   # I  ← Größe диску (напр. "7,5J x 17")
FCOL_PCD             = 10  # J
FCOL_ET              = 11  # K
FCOL_ZOLL            = 12  # L
FCOL_DIA             = 13  # M
FCOL_LOCHZAHL        = 14  # N
FCOL_PHOTO_FOLDER    = 15  # O
FCOL_COMMENT         = 16  # P  ← НОВА КОНСТАНТА
```


## requirements.txt
```
python-telegram-bot==21.5
google-generativeai==0.8.3
gspread==6.1.4
google-auth==2.35.0
cloudinary==1.41.0
anthropic==0.40.0
Pillow==11.0.0
python-dotenv==1.0.1
aiohttp==3.11.7
aiofiles==24.1.0
```
