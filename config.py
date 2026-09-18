import os
from pathlib import Path
from dotenv import load_dotenv

# .env може лежати в app/ або на рівень вище (поруч із .venv)
_CONFIG_DIR = Path(__file__).resolve().parent
_env_candidates = [
    _CONFIG_DIR.parent / ".env",  # ~/.../carwheel-bot/.env
    _CONFIG_DIR / ".env",         # ~/.../carwheel-bot/app/.env
    Path.cwd().parent / ".env",
    Path.cwd() / ".env",
]
_loaded = False
for _env_path in _env_candidates:
    if _env_path.is_file():
        load_dotenv(_env_path, override=False)
        _loaded = True
if not _loaded:
    load_dotenv()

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
GEMINI_API_KEY    = os.environ["GEMINI_API_KEY"]
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
# Дешевше за 2.5-flash: gemini-2.5-flash-lite (гірше читає дрібні штампи).
VISION_MODEL = os.environ.get("VISION_MODEL", "gemini-2.5-flash").strip()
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
COL_PHOTO        = 21  # U  — Photo_Folder
# Ринковий діапазон (AI на «Вірно» або легкий парсер у фоні). Заголовки за іменем.
COL_MARKT_MIN    = 22  # V  — Markt_min
COL_MARKT_ZIEL   = 23  # W  — Markt_ziel
COL_MARKT_MAX    = 24  # X  — Markt_max
COL_MARKT_SRC    = 25  # Y  — Markt_src (gemini / formula / hybrid)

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
FCOL_PHOTO_FOLDER  = 18  # R  — Photo_Folder

# Окремої колонки під коментар у листі "Диски" немає (на відміну від Tires).
# FCOL_KOMMENTAR навмисно прибрано — раніше він помилково вказував на M (DIA)
# і затирав реальні дані диска при кожному додаванні через бота.
