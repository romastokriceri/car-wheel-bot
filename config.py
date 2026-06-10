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
#
#   A(1)  — порожня / допоміжна
#   B(2)  — Status
#   C(3)  — ID
#   D(4)  — Marke
#   E(5)  — Modell
#   F(6)  — Größe        ← тільки розмір: "195/60"
#   G(7)  — Felgentyp    ← тип обода: "R15C", "R16", "R17" тощо  ⬅ НОВА КОЛОНКА
#   H(8)  — DOT          (було G7, зсунуто +1)
#   I(9)  — Saison       (було H8)
#   J(10) — Set          (було I9)
#   K(11) — Durchschnitt (було J10)
#   L(12) — Belastungsindex (було K11)
#   M(13) — Geschwindigkeitsindex (було L12)
#   N(14) — Felgen       (було M13)
#   O(15) — Comment      (було N14)
#   P(16) — Preis        (було O15)
#   Q(17) — Montage      (було P16)
#   R(18) — AK_Link      (було Q17)
#   S(19) — Verkaufsdatum (було R18)
#   T(20) — Einkaufspreis (було S19)
#   U(21) — Einkaufsdatum (було T20)
#
# ⚠️  ВАЖЛИВО: перед деплоєм вручну встав у Google Sheets нову колонку G
#     і назви заголовок "Felgentyp". Всі дані в колонках H–U зсуваються автоматично.
# ═══════════════════════════════════════════════════════════════════════════════
SHEET_NAME       = "Tires"

COL_STATUS       = 2   # B
COL_ID           = 3   # C
COL_MARKE        = 4   # D
COL_MODELL       = 5   # E
COL_GROSSE       = 6   # F  — розмір без типу обода: "195/60"
COL_FELGENTYP    = 7   # G  — тип обода: "R15C", "R16"  ⬅ НОВА
COL_DOT          = 8   # H  (було 7)
COL_SAISON       = 9   # I  (було 8)
COL_SET          = 10  # J  (було 9)
COL_DURCHSCHNITT = 11  # K  (було 10)
COL_BELASTUNG    = 12  # L  (було 11)
COL_GESCHW       = 13  # M  (було 12)
COL_FELGEN       = 14  # N  (було 13)
COL_COMMENT      = 15  # O  (було 14)
COL_PREIS        = 16  # P  (було 15)
COL_MONTAGE      = 17  # Q  (було 16)
COL_AK_LINK      = 18  # R  (було 17)
COL_VERKAUF_DAT  = 19  # S  (було 18)
COL_EINKAUF_PR   = 20  # T  (було 19)
COL_EINKAUF_DAT  = 21  # U  (було 20)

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
# Аркуш «Диски»
# ═══════════════════════════════════════════════════════════════════════════════
FELGEN_SHEET_NAME  = "Диски"

FCOL_STATUS        = 2   # B
FCOL_ID            = 3   # C
FCOL_MARKE         = 4   # D
FCOL_MODELL        = 5   # E
FCOL_SET           = 6   # F
FCOL_STANDORT      = 7   # G
FCOL_PREIS         = 8   # H
FCOL_GROSSE        = 9   # I
FCOL_PCD           = 10  # J
FCOL_ET            = 11  # K
FCOL_ZOLL          = 12  # L
FCOL_DIA           = 13  # M
FCOL_LOECHER       = 14  # N
FCOL_PHOTO_FOLDER  = 15  # O
FCOL_KOMMENTAR     = 16  # P
