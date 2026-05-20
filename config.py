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

# ── Основна таблиця шин ───────────────────────────────────────────────────────
SHEET_NAME           = "Tires"

COL_STATUS           = 1
COL_ID               = 2
COL_MARKE            = 3
COL_MODELL           = 4
COL_GROSSE           = 5
COL_DOT              = 6
COL_SAISON           = 7
COL_SET              = 8
COL_DURCHSCHNITT     = 9
COL_BELASTUNG        = 10
COL_GESCHW           = 11
COL_FELGEN           = 12   # ← диски (було порожнє, тепер заповнюється)
COL_COMMENT          = 13
COL_PREIS            = 14
COL_MONTAGE          = 15
COL_AK_LINK          = 16   # ← тут зберігаємо шлях до папки tires/0050
COL_VERKAUF_DAT      = 17
COL_EINKAUF_PR       = 18
COL_EINKAUF_DAT      = 19

# ── Таблиця фото ─────────────────────────────────────────────────────────────
PHOTOS_SHEET_ID      = os.environ["PHOTOS_SHEET_ID"]
PHOTOS_SHEET_NAME    = "Photos"

PCOL_TIRE_ID         = 2
PCOL_TYPE            = 3
PCOL_CLOUDINARY_ID   = 4
PCOL_URL             = 5
PCOL_UPLOADED_AT     = 6
PCOL_USED_IN_POST    = 7
PCOL_INDEX           = 8
