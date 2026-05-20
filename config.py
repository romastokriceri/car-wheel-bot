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
# Реальна структура (по скріншоту):
# A(1)=порожня  B(2)=Status  C(3)=ID  D(4)=Marke  E(5)=Modell  F(6)=Größe
# G(7)=Dot  H(8)=Saison  I(9)=Set  J(10)=Durchschnitt  K(11)=Belastungsindex
# L(12)=Geschwindigkeitsindex  M(13)=Felgen  N(14)=Coment  O(15)=Preis
# P(16)=Montage  Q(17)=AK_Link  R(18)=Verkaufsdatum  S(19)=Einkaufspreis
# T(20)=Einkaufsdatum  U(21)=Photo
SHEET_NAME           = "Tires"
SHEET_HEADER_ROW     = 1       # заголовки в рядку 1

COL_STATUS           = 2   # B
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
COL_PHOTO_FOLDER     = 21  # U  (нова — шлях до папки Cloudinary)

# Скільки колонок у рядку даних (від A до U = 21)
ROW_WIDTH            = 21

# ── Таблиця Photos ────────────────────────────────────────────────────────────
# Реальна структура (заголовки в рядку 2, дані з рядка 3):
# A(1)=порожня  B(2)=Tire_ID  C(3)=Type  D(4)=Cloudinary_ID
# E(5)=URL  F(6)=Uploaded_At  G(7)=Used_In_Post  H(8)=Index
# I(9)=Width/Height  J(10)=File_Size_KB  K(11)=Notes
PHOTOS_SHEET_ID      = os.environ["PHOTOS_SHEET_ID"]
PHOTOS_SHEET_NAME    = "Photos"
PHOTOS_HEADER_ROW    = 2       # заголовки в рядку 2 (рядок 1 порожній!)
PHOTOS_DATA_START    = 3       # дані починаються з рядка 3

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
