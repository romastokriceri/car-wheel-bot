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
