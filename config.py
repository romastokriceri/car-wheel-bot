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

# Колонки (1-based):
# A=Status, B=ID, C=Marke, D=Modell, E=Größe, F=Dot, G=Saison,
# H=Set, I=Durchschnitt, J=Belastungsindex, K=Geschwindigkeitsindex,
# L=Felgen, M=Coment, N=Preis, O=Montage, P=AK_Link,
# Q=Verkaufsdatum, R=Einkaufspreis, S=Einkaufsdatum
COL_STATUS           = 1   # A
COL_ID               = 2   # B
COL_MARKE            = 3   # C
COL_MODELL           = 4   # D
COL_GROSSE           = 5   # E
COL_DOT              = 6   # F
COL_SAISON           = 7   # G
COL_SET              = 8   # H  ← кількість шин
COL_DURCHSCHNITT     = 9   # I  ← середній залишок профілю (мм)
COL_BELASTUNG        = 10  # J  ← Belastungsindex (напр. 102)
COL_GESCHW           = 11  # K  ← Geschwindigkeitsindex (напр. V)
COL_FELGEN           = 12  # L  ← чи є диски
COL_COMMENT          = 13  # M
COL_PREIS            = 14  # N
COL_MONTAGE          = 15  # O
COL_AK_LINK          = 16  # P
COL_VERKAUF_DAT      = 17  # Q
COL_EINKAUF_PR       = 18  # R
COL_EINKAUF_DAT      = 19  # S

# ── Таблиця фото (окремий spreadsheet) ───────────────────────────────────────
PHOTOS_SHEET_ID      = os.environ["PHOTOS_SHEET_ID"]   # 1ut80gviv1U2TaTi2SnvYUhVKemJkAIQOnVWAvsvV-sI
PHOTOS_SHEET_NAME    = "Photos"                         # назва аркуша

# Колонки photos-таблиці (1-based):
# A=row#(auto), B=Tire_ID, C=Type, D=Cloudinary_ID, E=URL,
# F=Uploaded_At, G=Used_In_Post, H=Index
PCOL_TIRE_ID         = 2   # B
PCOL_TYPE            = 3   # C  ← "quick" або "gallery"
PCOL_CLOUDINARY_ID   = 4   # D
PCOL_URL             = 5   # E
PCOL_UPLOADED_AT     = 6   # F
PCOL_USED_IN_POST    = 7   # G
PCOL_INDEX           = 8   # H  ← порядок в галереї (1, 2, 3...)
