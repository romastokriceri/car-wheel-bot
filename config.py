import os
from pathlib import Path
from dotenv import load_dotenv

# Єдине джерело локальних налаштувань — .env у корені проєкту.
# Значення, передані середовищем запуску (наприклад Docker), мають пріоритет.
_ROOT_ENV = Path(__file__).resolve().parent.parent / ".env"
if _ROOT_ENV.is_file():
    load_dotenv(_ROOT_ENV, override=False)

# ── Vercel wheel-ads ──────────────────────────────────────────────────────────
SITE_URL = os.environ.get("SITE_URL", "https://wheel-ads.vercel.app").strip()

# ── Telegram ──────────────────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
BOT_USERNAME       = os.environ.get("BOT_USERNAME", "")  # без @, для QR deeplink

_raw = os.getenv("ALLOWED_USER_IDS", "")
ALLOWED_USER_IDS: list[int] = [
    int(x) for x in _raw.split(",") if x.strip().isdigit()
]
ALLOWED_USER_ID: int = ALLOWED_USER_IDS[0] if ALLOWED_USER_IDS else 0

_raw_voice_chats = os.getenv("VOICE_CHAT_IDS", "")
VOICE_CHAT_IDS: list[int] = [
    int(x) for x in _raw_voice_chats.split(",") if x.strip().lstrip("-").isdigit()
]

WHISPER_MODEL   = os.environ.get("WHISPER_MODEL", "small").strip()
WHISPER_DEVICE  = os.environ.get("WHISPER_DEVICE", "cpu").strip()
# Залишено для сумісності .env; openai-whisper його не використовує.
WHISPER_COMPUTE = os.environ.get("WHISPER_COMPUTE", "int8").strip()
# Порожньо = авто (uk/de/en/ru). Можна зафіксувати: uk, de, en, ru.
WHISPER_LANGUAGE = os.environ.get("WHISPER_LANGUAGE", "").strip() or None

# ── Cloudinary ────────────────────────────────────────────────────────────────
CLOUDINARY_CLOUD_NAME = os.environ["CLOUDINARY_CLOUD_NAME"]
CLOUDINARY_API_KEY    = os.environ["CLOUDINARY_API_KEY"]
CLOUDINARY_API_SECRET = os.environ["CLOUDINARY_API_SECRET"]

# ── Google Sheets ─────────────────────────────────────────────────────────────
GOOGLE_SHEETS_ID        = os.environ["GOOGLE_SHEETS_ID"]
GOOGLE_CREDENTIALS_FILE = os.environ.get("GOOGLE_CREDENTIALS_FILE", "credentials.json")

FELGEN_SHEET_ID = os.environ.get("FELGEN_SHEET_ID", "") or GOOGLE_SHEETS_ID

# ── AI ────────────────────────────────────────────────────────────────────────
# AI endpoint. Supplying GEMINI_API_KEY alone selects Google AI Studio directly;
# AI_PROVIDER can explicitly select "google" or "omnirouter".
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
OMNIROUTER_API_KEY = os.environ.get("OMNIROUTER_API_KEY", "")
OMNIROUTER_BASE_URL = os.environ.get("OMNIROUTER_BASE_URL", "https://omnirouter.li/v1").strip()
AI_PROVIDER = os.environ.get("AI_PROVIDER", "google" if GEMINI_API_KEY else "omnirouter").strip().lower()
if AI_PROVIDER not in ("google", "omnirouter"):
    raise ValueError("AI_PROVIDER must be 'google' or 'omnirouter'")
if AI_PROVIDER == "google":
    if not GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is required when AI_PROVIDER=google")
    AI_API_KEY = GEMINI_API_KEY
    AI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
else:
    AI_API_KEY = OMNIROUTER_API_KEY
    AI_BASE_URL = OMNIROUTER_BASE_URL
VISION_MODEL = os.environ.get("VISION_MODEL", "gemini/gemini-3.8-flash").strip()
VISION_PRO_MODEL = os.environ.get("VISION_PRO_MODEL", "gemini/gemini-3.1-pro-preview").strip()
VISION_PARSE_MODEL = os.environ.get("VISION_PARSE_MODEL", "gemini/gemini-3.8-flash").strip()
VALUATION_MODEL = os.environ.get("VALUATION_MODEL", "gemini/gemini-3.1-pro-preview").strip()
VALUATION_TIMEOUT_SECONDS = max(10, int(os.environ.get("VALUATION_TIMEOUT_SECONDS", "35")))
# Older setup notes used `google/…`, and Gemini 2.5 is now access-limited for
# new API users. Migrate the former defaults so an existing local .env works.
def _normalize_gemini_model(model: str) -> str:
    if model.startswith("google/gemini-"):
        model = "gemini/" + model[len("google/"):]
    return {
        "gemini/gemini-2.5-flash": "gemini/gemini-3.8-flash",
        "gemini/gemini-2.5-pro": "gemini/gemini-3.1-pro-preview",
    }.get(model, model)

VISION_MODEL = _normalize_gemini_model(VISION_MODEL)
VISION_PRO_MODEL = _normalize_gemini_model(VISION_PRO_MODEL)
VISION_PARSE_MODEL = _normalize_gemini_model(VISION_PARSE_MODEL)
VALUATION_MODEL = _normalize_gemini_model(VALUATION_MODEL)
if AI_PROVIDER == "google":
    # OmniRouter model IDs may have a provider namespace; Google expects the
    # Gemini model ID itself (for example, gemini-3.8-flash).
    def _google_model_id(model: str) -> str:
        for prefix in ("gemini/", "google/"):
            if model.startswith(prefix):
                return model[len(prefix):]
        return model

    VISION_MODEL = _google_model_id(VISION_MODEL)
    VISION_PRO_MODEL = _google_model_id(VISION_PRO_MODEL)
    VISION_PARSE_MODEL = _google_model_id(VISION_PARSE_MODEL)
    VALUATION_MODEL = _google_model_id(VALUATION_MODEL)
    for _name, _model in (
        ("VISION_MODEL", VISION_MODEL),
        ("VISION_PRO_MODEL", VISION_PRO_MODEL),
        ("VISION_PARSE_MODEL", VISION_PARSE_MODEL),
        ("VALUATION_MODEL", VALUATION_MODEL),
    ):
        if not _model.startswith("gemini-"):
            raise ValueError(
                f"{_name}={_model!r} is not a Google Gemini model ID. "
                "Use a Gemini ID (for example, gemini-3.1-pro-preview) "
                "or set AI_PROVIDER=omnirouter."
            )
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
# Скільки фото одного лота приймаємо й віддаємо у Vision (раніше було жорстко 4).
# 2–9: колаж стає сіткою (2×2 до 4 фото, далі 3×N). Більше 9 — не підтримується.
try:
    MAX_VISION_PHOTOS = max(1, min(9, int(os.environ.get("MAX_VISION_PHOTOS", "8"))))
except ValueError:
    MAX_VISION_PHOTOS = 8
# 2+ фото → один колаж у Flash (1 картинка в білінг). Pro лишає окремі кадри.
VISION_COLLAGE = os.environ.get("VISION_COLLAGE", "1").strip().lower() not in (
    "0", "false", "no", "off",
)

# ═══════════════════════════════════════════════════════════════════════════════
# Аркуш «Tires»
# ═══════════════════════════════════════════════════════════════════════════════
SHEET_NAME       = "Tires"

COL_STATUS       = 2   # B
COL_ID           = 3   # C
COL_MARKE        = 4   # D
COL_MODELL       = 5   # E
COL_GROSSE       = 6   # F  — розмір: "195/60"
COL_FELGENTYP    = 7   # G  — Zoll: "R18"
COL_DOT          = 8   # H
COL_SAISON       = 9   # I
COL_SET          = 10  # J
COL_DURCHSCHNITT = 11  # K  — Протектор
COL_BELASTUNG    = 12  # L  — Lastindex
COL_GESCHW       = 13  # M  — Geschwindigkeit
COL_FELGEN       = 14  # N  — Прив'язка до дисків
COL_COMMENT      = 15  # O  — Coment
COL_EINKAUF_PR   = 16  # P  — Einkaufspreis
COL_PREIS        = 17  # Q  — Preis
COL_CLIENT       = 18  # R  — Client
COL_VERKAUF_DAT  = 19  # S  — Verkaufsdatum
COL_EINKAUF_DAT  = 20  # T  — Einkaufsdatum
COL_PHOTO        = 21  # U  — Notiz (колишній Photo_Folder; шлях більше не пишемо)

# Tires / Диски: рядок 1 — службовий (НЕ чіпати), рядок 2 — заголовки, дані з 3-го.
# Раніше append міг записати лот у рядок 1, якщо get_all_values() повертав [].
SHEET_GUARD_ROW      = 1  # ніколи не писати лоти / статуси сюди
SHEET_HEADER_ROW     = 2
SHEET_FIRST_DATA_ROW = 3

# ═══════════════════════════════════════════════════════════════════════════════
# Аркуш «Photos»
# ═══════════════════════════════════════════════════════════════════════════════
PHOTOS_SHEET_ID   = os.environ.get("PHOTOS_SHEET_ID", "") or GOOGLE_SHEETS_ID
PHOTOS_SHEET_NAME = "Photos"

PCOL_TIRE_ID       = 2   # B
PCOL_TYPE          = 3   # C
PCOL_CLOUDINARY_ID = 4   # D
PCOL_URL           = 5   # E
PCOL_UPLOADED_AT   = 6   # F
PCOL_USED_IN_POST  = 7   # G
PCOL_INDEX         = 8   # H
PCOL_KA_READY      = 9   # I  — JPEG 1600×1200 4:3 для Kleinanzeigen

# Photos: рядок 1 не чіпати; заголовок зазвичай 2; дані з 3
PHOTOS_FIRST_DATA_ROW_MIN = 3

ACCOUNTING_SHEET_NAME = os.environ.get("ACCOUNTING_SHEET_NAME", "Бухгалтерія")

# ── Kleinanzeigen (чернетка форми) ────────────────────────────────────────────
KA_ZIP = os.environ.get("KA_ZIP", "").strip()
KA_CITY = os.environ.get("KA_CITY", "").strip()
KA_FORM_URL = os.environ.get(
    "KA_FORM_URL",
    "https://www.kleinanzeigen.de/p-anzeige-aufgeben.html",
).strip()

# ═══════════════════════════════════════════════════════════════════════════════
# Аркуш «Диски» (Згідно з твоїм актуальним скріном, де B — це ID)
# ═══════════════════════════════════════════════════════════════════════════════
FELGEN_SHEET_NAME  = "Диски"

FCOL_STATUS        = 2   # B  — Status
FCOL_ID            = 3   # C  — ID
FCOL_MARKE         = 4   # D  — Reifen (Бренд диска)
FCOL_MODELL        = 5   # E  — Modell
FCOL_SET           = 6   # F  — Set
FCOL_EINKAUF_PR    = 7   # G  — Einkaufspreis
FCOL_VERKAUF_PR    = 8   # H  — Preis (продаж)
FCOL_GROSSE        = 9   # I  — Größe
FCOL_PCD           = 10  # J  — PCD
FCOL_ET            = 11  # K  — ET
FCOL_ZOLL          = 12  # L  — Zoll
FCOL_DIA           = 13  # M  — DIA
FCOL_LOECHER       = 14  # N  — Löcher
FCOL_EINKAUF_DAT   = 15  # O  — Einkaufsdatum
FCOL_CLIENT        = 16  # P  — Client
FCOL_VERKAUF_DAT   = 17  # Q  — Verkaufsdatum
FCOL_PHOTO_FOLDER  = 18  # R  — Notiz (колишній Photo_Folder; шлях більше не пишемо)

# Окремої колонки Coment у листі "Диски" немає (на відміну від Tires).
# R використовуємо як вільне поле Notiz. FCOL_KOMMENTAR навмисно не мапимо на DIA.
