import os
from dotenv import load_dotenv

load_dotenv()

# ── Vercel wheel-ads ──────────────────────────────────────────────────────────
SITE_URL = os.environ.get("SITE_URL", " ")

# ── Telegram ──────────────────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
BOT_USERNAME       = os.environ.get("BOT_USERNAME", "")  # без @, для QR deeplink

_raw = os.getenv("ALLOWED_USER_IDS", "")
ALLOWED_USER_IDS: list[int] = [
    int(x) for x in _raw.split(",") if x.strip().isdigit()
]
ALLOWED_USER_ID: int = ALLOWED_USER_IDS[0] if ALLOWED_USER_IDS else 0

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

# ═══════════════════════════════════════════════════════════════════════════════
# Аркуш «Tires»
# ═══════════════════════════════════════════════════════════════════════════════
SHEET_NAME       = "Tires"

COL_STATUS       = 2   # B
COL_ID           = 3   # C
COL_MARKE        = 4   # D
COL_MODELL       = 5   # E
COL_GROSSE       = 6   # F  — розмір: "195/60"
COL_FELGENTYP    = 7   # G  — тип обода / Zoll: "R16"
COL_DOT          = 8   # H
COL_SAISON       = 9   # I
COL_SET          = 10  # J
COL_DURCHSCHNITT = 11  # K  — Протектор (hscl)
COL_FELGEN       = 12  # L  — Прив'язка до дисків (зсунулося вліво)
COL_COMMENT      = 13  # M  — Coment (зсунулося вліво)
COL_EINKAUF_PR   = 14  # N  — Einkaufspreis (Закупка)
COL_PREIS        = 15  # O  — Preis (Продаж)
COL_CLIENT       = 16  # P  — Client (твоє колишнє Coment_2)
COL_VERKAUF_DAT  = 17  # Q  — Verkaufsdatum
COL_EINKAUF_DAT  = 18  # R  — Einkaufsdatum
COL_PHOTO        = 19  # S  — Photo_Folder
COL_BELASTUNG    = 20  # T  — Belastungsindex (Lastindex)
COL_GESCHW       = 21  # U  — Geschwindigkeitsindex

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
