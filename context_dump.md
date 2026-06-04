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
    "saison":    "Сезон",
    "profil_mm": "Профіль (мм)",
    "belastung": "Belastungsindex",
    "geschw":    "Geschw.index",
    "felgen":    "Диски / Felgen",
}

FIELD_HINTS = {
    "saison":    ["Sommer", "Winter", "Ganzjahres"],
    "profil_mm": ["4", "5", "6", "7", "8", "9", "10"],
    "belastung": ["84", "87", "91", "94", "96", "98", "100", "102", "104", "106"],
    "geschw":    ["H", "T", "V", "W", "Y"],
}


# ── Helpers: видалення повідомлень ────────────────────────────────────────────

async def _delete_msg(bot, chat_id: int, msg_id: int) -> None:
    try:
        await bot.delete_message(chat_id=chat_id, message_id=msg_id)
    except BadRequest:
        pass


async def _cleanup(ctx: ContextTypes.DEFAULT_TYPE, chat_id: int) -> None:
    ids = ctx.user_data.pop("msgs_to_delete", [])
    for mid in ids:
        await _delete_msg(ctx.bot, chat_id, mid)


def _track(ctx: ContextTypes.DEFAULT_TYPE, *msg_ids: int) -> None:
    lst = ctx.user_data.setdefault("msgs_to_delete", [])
    lst.extend(mid for mid in msg_ids if mid)


# ── Меню ──────────────────────────────────────────────────────────────────────

def _menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Додати шину",         callback_data="menu_add")],
        [InlineKeyboardButton("📸 Додати фото",         callback_data="menu_addphoto")],
        [InlineKeyboardButton("🖼 Обробити фото",       callback_data="menu_cropphoto")],
        [InlineKeyboardButton("📝 Створити оголошення", callback_data="menu_post")],
        [InlineKeyboardButton("🔍 Підбір дисків",       callback_data="menu_fitment")],
        [InlineKeyboardButton("🛞 Додати диск",         callback_data="menu_add_felge")],
        [InlineKeyboardButton("📋 Список товарів",      callback_data="menu_list")],
    ])


async def _send_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE,
                     text: str = "🚗 *CarWheel Bot*\nОберіть дію:") -> None:
    chat_id = update.effective_chat.id
    await _cleanup(ctx, chat_id)
    if update.callback_query:
        try:
            await update.callback_query.edit_message_text(
                text, parse_mode="Markdown", reply_markup=_menu_kb()
            )
            return
        except BadRequest:
            pass
    await ctx.bot.send_message(chat_id, text, parse_mode="Markdown", reply_markup=_menu_kb())


def _auth(func):
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if update.effective_user.id != ALLOWED_USER_ID:
            return ConversationHandler.END
        return await func(update, ctx)
    wrapper.__name__ = func.__name__
    return wrapper


# ── /start ────────────────────────────────────────────────────────────────────

@_auth
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    await _send_menu(update, ctx)
    return ConversationHandler.END


# ── /list ─────────────────────────────────────────────────────────────────────

@_auth
async def cmd_list(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    tires = get_recent_tires(10)
    if not tires:
        await update.message.reply_text("Таблиця порожня.", reply_markup=_menu_kb())
        return
    lines = ["*Останні товари:*\n"]
    for t in tires:
        raw = str(t.get("ID", "?"))
        tid = raw.zfill(4) if raw.isdigit() else raw
        lines.append(f"🔹 *{tid}* — {t.get('Marke','')} {t.get('Modell','')} "
                     f"{t.get('Größe','')} | {t.get('Preis','')}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown", reply_markup=_menu_kb())


@_auth
async def cmd_info(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if not args:
        await update.message.reply_text("Використання: /info 0021")
        return
    tire_id = args[0].strip().zfill(4)
    tire = get_tire_by_id(tire_id)
    if not tire:
        await update.message.reply_text(f"❌ {tire_id} не знайдено.")
        return
    quick = get_quick_url(tire_id)
    gcnt  = photos_gallery_count(tire_id)
    lines = [
        f"*ID {tire['id']}*",
        f"🔹 {tire['marke']} {tire['modell']} {tire['grosse']}",
        f"🔹 DOT: {tire['dot']} | {tire['saison']} | {tire['set']}x",
        f"🔹 Профіль: {tire['profil_mm']} мм | LI:{tire['belastung']} SI:{tire['geschw']}",
    ]
    if tire.get("felgen"):
        lines.append(f"🔧 Диски: {tire['felgen']}")
    lines += [
        f"💶 {tire['preis']}",
        f"📁 `{tire['folder']}`",
        f"📸 Галерея: {gcnt} фото",
    ]
    if quick:
        lines.append(f"🔗 [Quick photo]({quick})")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown", reply_markup=_menu_kb())


@_auth
async def cmd_post(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if not args:
        await update.message.reply_text("Використання: /post 0021")
        return
    tire_id = args[0].strip().zfill(4)
    tire = get_tire_with_felgen(tire_id)
    if not tire:
        await update.message.reply_text(f"❌ {tire_id} не знайдено.")
        return
    m = await update.message.reply_text("✍️ Генерую...")
    urls = get_gallery_urls(tire_id)
    if urls:
        tire["gallery_urls"] = urls
    post_text = generate_kleinanzeigen_post(tire)
    await m.delete()
    await update.message.reply_text(
        f"```\n{post_text}\n```",
        parse_mode="Markdown",
        reply_markup=_menu_kb(),
    )
    mark_used_in_post(tire_id)


# ═══════════════════════════════════════════════════════════════════════════════
# ADD TIRE
# ═══════════════════════════════════════════════════════════════════════════════

@_auth
async def add_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    ctx.user_data["add_photos"] = []

    chat_id = update.effective_chat.id
    if update.callback_query:
        await update.callback_query.answer()
        m = await update.callback_query.edit_message_text(
            "📸 *Надішли фото шини* (1–3 шт.)\n\n"
            "Telegram групує фото — надішли одне або одразу кілька.\n"
            "Коли всі фото в чаті — натисни *✅ Аналізувати*\n\n"
            "_/cancel — меню_",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Аналізувати", callback_data="photos_done"),
            ]]),
        )
        _track(ctx, m.message_id)
    else:
        m = await update.message.reply_text(
            "📸 *Надішли фото шини* (1–3 шт.)\n\n"
            "Telegram групує фото — надішли одне або одразу кілька.\n"
            "Коли всі фото в чаті — натисни *✅ Аналізувати*\n\n"
            "_/cancel — меню_",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Аналізувати", callback_data="photos_done"),
            ]]),
        )
        _track(ctx, update.message.message_id, m.message_id)

    return ADD_PHOTOS


async def add_got_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    photo_file  = await update.message.photo[-1].get_file()
    photo_bytes = bytes(await photo_file.download_as_bytearray())
    photo_bytes = process_photo(photo_bytes)
    ctx.user_data.setdefault("add_photos", []).append(photo_bytes)
    _track(ctx, update.message.message_id)

    count = len(ctx.user_data["add_photos"])

    status_text = (
        f"📷 *{count} фото* отримано\n\n"
        + "\n".join(f"  {'✅' if i < count else '⬜'} Фото {i+1}" for i in range(max(count, 1)))
        + "\n\n_Надішли ще або натисни Аналізувати_"
    )
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Аналізувати", callback_data="photos_done"),
    ]])

    status_msg_id = ctx.user_data.get("status_msg_id")
    chat_id = update.effective_chat.id

    if status_msg_id:
        try:
            await ctx.bot.edit_message_text(
                chat_id=chat_id,
                message_id=status_msg_id,
                text=status_text,
                parse_mode="Markdown",
                reply_markup=kb,
            )
        except BadRequest:
            m = await update.message.reply_text(status_text, parse_mode="Markdown", reply_markup=kb)
            ctx.user_data["status_msg_id"] = m.message_id
            _track(ctx, m.message_id)
    else:
        m = await update.message.reply_text(status_text, parse_mode="Markdown", reply_markup=kb)
        ctx.user_data["status_msg_id"] = m.message_id
        _track(ctx, m.message_id)

    return ADD_PHOTOS


async def photos_done_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id

    photos = ctx.user_data.get("add_photos", [])
    if not photos:
        await query.answer("Спочатку надішли хоча б одне фото!", show_alert=True)
        return ADD_PHOTOS

    await query.edit_message_text(f"🔍 Аналізую {len(photos)} фото через Gemini...")

    data = await analyze_tire_photos(photos)
    ctx.user_data["vision"] = data or {}

    if not data:
        m = await query.message.reply_text(
            "😕 Не вдалось розпізнати. Надішли інше фото або /cancel"
        )
        _track(ctx, m.message_id)
        ctx.user_data["add_photos"] = []
        return ADD_PHOTOS

    return await _show_confirm(query.message, ctx, edit=True)


# ── Confirm ───────────────────────────────────────────────────────────────────

async def _show_confirm(msg, ctx: ContextTypes.DEFAULT_TYPE, edit: bool = False):
    data    = ctx.user_data.get("vision", {})
    summary = format_tire_summary(data)
    text    = f"Знайдено:\n\n{summary}\n\n_Дані вірні?_"
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Вірно",      callback_data="confirm_ok"),
        InlineKeyboardButton("✏️ Виправити", callback_data="confirm_edit"),
    ]])
    if edit:
        try:
            await msg.edit_text(text, parse_mode="Markdown", reply_markup=kb)
            return ADD_CONFIRM
        except BadRequest:
            pass
    m = await msg.reply_text(text, parse_mode="Markdown", reply_markup=kb)
    _track(ctx, m.message_id)
    return ADD_CONFIRM


async def confirm_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "confirm_ok":
        data = ctx.user_data.get("vision", {})
        if not data.get("hat_felgen") and not data.get("felgen_confirmed"):
            await query.edit_message_text(
                "🔧 *На фото є диски (Felgen)?*",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("✅ Так", callback_data="felgen_yes"),
                    InlineKeyboardButton("❌ Ні",  callback_data="felgen_no"),
                ]]),
            )
            return ADD_FELGEN

        await query.edit_message_text(
            "💶 *Введи ціну* (тільки число, напр. `140`)",
            parse_mode="Markdown",
        )
        return ADD_PRICE

    # confirm_edit
    await query.edit_message_text(
        "Яке поле виправити?",
        reply_markup=_field_kb(),
    )
    return ADD_EDIT_FIELD


def _field_kb() -> InlineKeyboardMarkup:
    labels = list(FIELD_LABELS.items())
    rows = []
    for i in range(0, len(labels), 2):
        row = []
        for key, label in labels[i:i+2]:
            row.append(InlineKeyboardButton(label, callback_data=f"field_{key}"))
        rows.append(row)
    return InlineKeyboardMarkup(rows)


# ── Felgen ────────────────────────────────────────────────────────────────────

async def felgen_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "felgen_no":
        ctx.user_data["vision"]["hat_felgen"] = False
        ctx.user_data["vision"]["felgen_confirmed"] = True
        await query.edit_message_text("💶 *Введи ціну* (напр. `140`)", parse_mode="Markdown")
        return ADD_PRICE

    buttons = [[InlineKeyboardButton(s, callback_data=f"fg_{s}")] for s in FELGEN_SIZES]
    buttons.append([InlineKeyboardButton("✏️ Ввести своє", callback_data="fg_custom")])
    await query.edit_message_text(
        "🔧 *Розмір дисків:*",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(buttons),
    )
    return ADD_FELGEN_VALUE


async def felgen_value_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "fg_custom":
        await query.edit_message_text(
            "Введи розмір дисків (напр. `7J x 17 | 5x112 | ET35`):",
            parse_mode="Markdown",
        )
        ctx.user_data["awaiting_felgen_text"] = True
        return ADD_FELGEN_VALUE

    value = query.data[3:]
    ctx.user_data["vision"]["felgen"] = value
    ctx.user_data["vision"]["hat_felgen"] = True
    ctx.user_data["vision"]["felgen_confirmed"] = True
    await query.edit_message_text("💶 *Введи ціну* (напр. `140`)", parse_mode="Markdown")
    return ADD_PRICE


async def felgen_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END
    if not ctx.user_data.get("awaiting_felgen_text"):
        return ADD_FELGEN_VALUE

    value = update.message.text.strip()
    _track(ctx, update.message.message_id)
    ctx.user_data["vision"]["felgen"] = value
    ctx.user_data["vision"]["hat_felgen"] = True

... [1344 lines truncated]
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
    row[cell(COL_GESCHW)]       = vision_data.get("geschw") or ""
    row[cell(COL_FELGEN)]       = felgen_str
    row[cell(COL_COMMENT)]      = vision_data.get("comment") or ""
    row[cell(COL_PREIS)]        = f"{price},00€" if price else ""
    row[cell(COL_PHOTO_FOLDER)] = folder_path

    col_start = _col_letter(COL_ID)
    col_end   = _col_letter(COL_PHOTO_FOLDER)
    next_row  = len(sheet.col_values(COL_ID)) + 1
    range_str = f"{col_start}{next_row}:{col_end}{next_row}"
    sheet.update(range_str, [row], value_input_option="USER_ENTERED")
    logger.info(f"add_tire: {range_str} id={tire_id} felgen='{felgen_str}'")
    return tire_id


def get_tire_by_id(tire_id: str) -> dict | None:
    """Читає рядок з таблиці Tires по ID."""
    try:
        sheet = _get_sheet()
        numeric_id = str(int(tire_id))
        logger.info(f"get_tire_by_id({tire_id}): шукаємо '{numeric_id}' в колонці {COL_ID}")

        # Надійніший пошук через col_values (працює і з числами і з рядками)
        all_ids = sheet.col_values(COL_ID)
        logger.info(f"get_tire_by_id({tire_id}): перші ID в таблиці: {all_ids[1:6]}")

        row_num = None
        for i, val in enumerate(all_ids):
            cleaned = str(val).strip()
            if cleaned in (numeric_id, tire_id):
                row_num = i + 1
                break

        if row_num is None:
            # Fallback через sheet.find
            cell = None
            for val in [numeric_id, tire_id]:
                try:
                    cell = sheet.find(val, in_column=COL_ID)
                    if cell:
                        row_num = cell.row
                        break
                except Exception:
                    continue

        if not row_num:
            logger.warning(f"get_tire_by_id({tire_id}): не знайдено. Перші ID: {all_ids[1:6]}")
            return None

        row_vals = sheet.row_values(row_num)

        def g(col):
            idx = col - 1
            return row_vals[idx] if idx < len(row_vals) else ""

        fmt_id = _normalize_id(g(COL_ID))

        return {
            "id":        fmt_id,
            "marke":     g(COL_MARKE),
            "modell":    g(COL_MODELL),
            "grosse":    g(COL_GROSSE),
            "dot":       g(COL_DOT),
            "saison":    g(COL_SAISON),
            "set":       g(COL_SET),
            "profil_mm": g(COL_DURCHSCHNITT),
            "belastung": g(COL_BELASTUNG),
            "geschw":    g(COL_GESCHW),
            "felgen":    g(COL_FELGEN),
            "comment":   g(COL_COMMENT),
            "preis":     g(COL_PREIS),
            "folder":    g(COL_PHOTO_FOLDER) or f"tires/{fmt_id}",
        }
    except Exception as e:
        logger.error(f"get_tire_by_id({tire_id}): {e}")
        return None


def get_recent_tires(limit: int = 10) -> list[dict]:
    try:
        sheet = _get_sheet()
        all_rows = sheet.get_all_records(
            head=1,
            default_blank="",
            numericise_ignore=["all"],
        )
        valid = [r for r in all_rows if str(r.get("ID", "")).strip().isdigit()]
        return valid[-limit:][::-1]
    except Exception as e:
        logger.error(f"get_recent_tires: {e}")
        return []


# ── FELGEN таблиця (Диски) ────────────────────────────────────────────────────

def _get_felgen_sheet() -> gspread.Worksheet:
    """Аркуш Диски (окремий spreadsheet)."""
    return _get_client().open_by_key(FELGEN_SHEET_ID).worksheet(FELGEN_SHEET_NAME)


def get_next_felge_id(sheet: gspread.Worksheet | None = None) -> str:
    """Повертає наступний ID для таблиці Диски у форматі '0027'."""
    if sheet is None:
        sheet = _get_felgen_sheet()
    all_vals = sheet.col_values(FCOL_ID)
    numeric = [int(v) for v in all_vals if str(v).strip().isdigit()]
    next_num = (max(numeric) + 1) if numeric else 1
    result = str(next_num).zfill(4)
    logger.info(f"get_next_felge_id -> {result}")
    return result


def get_next_global_id() -> str:
    """
    Повертає наступний ID = max(всі ID в Tires, всі ID в Discs) + 1.
    Гарантує унікальність між двома таблицями.
    """
    tire_sheet   = _get_sheet()
    felgen_sheet = _get_felgen_sheet()

    max_id = 0
    for sheet in (tire_sheet, felgen_sheet):
        ids = sheet.col_values(1)[1:]   # перша колонка, пропускаємо заголовок
        for raw in ids:
            try:
                val = int(str(raw).strip())
                if val > max_id:
                    max_id = val
            except (ValueError, TypeError):
                pass

    result = str(max_id + 1).zfill(4)
    logger.info(f"get_next_global_id → {result}")
    return result


def add_felge(data: dict, price: str, set_count: str, felge_id: str) -> str:
    """
    Записує новий рядок у таблицю Диски.
    Пише від FCOL_ID(C=3) до FCOL_PHOTO_FOLDER(O=15).
    Колонки A, B — не чіпаємо.
    Повертає felge_id.
    """
    sheet       = _get_felgen_sheet()
    folder_path = f"felgen/{felge_id}"

    width = FCOL_PHOTO_FOLDER - FCOL_ID + 1
    row   = [""] * width

    def cell(col: int) -> int:
        return col - FCOL_ID

    row[cell(FCOL_ID)]           = int(felge_id)
    row[cell(FCOL_MARKE)]        = data.get("felgen_marke") or data.get("marke") or ""
    row[cell(FCOL_MODELL)]       = data.get("felgen_modell") or data.get("modell") or ""
    row[cell(FCOL_SET)]          = set_count
    row[cell(FCOL_STANDORT)]     = data.get("standort") or ""
    row[cell(FCOL_PREIS)]        = f"{price},00€" if price else ""
    row[cell(FCOL_GROSSE)]       = data.get("grosse") or ""          # I: напр. "7,5J x 17"
    row[cell(FCOL_PCD)]          = data.get("pcd") or ""
    row[cell(FCOL_ET)]           = data.get("et") or ""
    row[cell(FCOL_ZOLL)]         = data.get("zoll") or ""
    row[cell(FCOL_DIA)]          = data.get("dia") or ""
    row[cell(FCOL_LOCHZAHL)]     = data.get("lochzahl") or ""
    row[cell(FCOL_PHOTO_FOLDER)] = folder_path

    col_start = _col_letter(FCOL_ID)
    col_end   = _col_letter(FCOL_PHOTO_FOLDER)
    next_row  = len(sheet.col_values(FCOL_ID)) + 1
    range_str = f"{col_start}{next_row}:{col_end}{next_row}"
    sheet.update(range_str, [row], value_input_option="USER_ENTERED")
    logger.info(f"add_felge: {range_str} id={felge_id} pcd={data.get('pcd')} folder={folder_path}")
    return felge_id


def get_felge_by_id(felge_id: str) -> dict | None:
    """
    Шукає рядок у таблиці 'Диски' по ID.
    Повертає dict з даними дисків або None якщо не знайдено.
    """
    try:
        sheet = _get_felgen_sheet()
        numeric_id = str(int(felge_id))

        cell = None
        for val in [numeric_id, felge_id]:
            try:
                cell = sheet.find(val, in_column=FCOL_ID)
                if cell:
                    break
            except Exception:
                continue

        if not cell:
            logger.info(f"get_felge_by_id({felge_id}): not found in Диски")
            return None

        row_vals = sheet.row_values(cell.row)

        def g(col):
            idx = col - 1
            return row_vals[idx] if idx < len(row_vals) else ""

        fmt_id   = _normalize_id(g(FCOL_ID))
        raw_et   = g(FCOL_ET)
        raw_dia  = g(FCOL_DIA)
        raw_zoll = g(FCOL_ZOLL)
        raw_pcd  = g(FCOL_PCD)

        raw_folder = g(FCOL_PHOTO_FOLDER) if FCOL_PHOTO_FOLDER <= len(row_vals) else ""

        result = {
            "id":           fmt_id,
            "hat_felgen":   True,
            "felgen_marke": g(FCOL_MARKE),
            "felgen_modell":g(FCOL_MODELL),
            "set":          g(FCOL_SET),
            "standort":     g(FCOL_STANDORT),
            "preis":        g(FCOL_PREIS),
            "grosse":       g(FCOL_GROSSE),          # I: ширина диска, напр. "7,5J x 17"
            "pcd":          raw_pcd,
            "et":           _parse_et(raw_et),
            "zoll":         raw_zoll,
            "dia":          _parse_dia(raw_dia),
            "lochzahl":     g(FCOL_LOCHZAHL),
            "comment":      g(FCOL_COMMENT),
            "folder":       raw_folder or f"felgen/{fmt_id}",
        }

        # Будуємо зручний рядок felgen для промпту
        # напр: "Autec KBA 52878 | 18 Zoll | 5x112 | ET35 | DIA 57.1 | 5-Loch"
        parts = []
        if result["felgen_marke"]:
            parts.append(result["felgen_marke"])
        if result["felgen_modell"]:
            parts.append(result["felgen_modell"])
        if raw_zoll:
            parts.append(f"{raw_zoll} Zoll")
        if raw_pcd:
            parts.append(raw_pcd)
        if result["et"]:
            parts.append(result["et"])
        if result["dia"]:
            parts.append(f"DIA {result['dia']}")
        if result["lochzahl"]:
            parts.append(f"{result['lochzahl']}-Loch")

        result["felgen"] = " | ".join(p for p in parts if p)

        logger.info(f"get_felge_by_id({felge_id}): found → {result['felgen']}")
        return result

    except Exception as e:
        logger.error(f"get_felge_by_id({felge_id}): {e}")
        return None


def get_tire_with_felgen(tire_id: str) -> dict | None:
    """
    Головна функція для post_generator.
    1. Читає дані шини з Tires
    2. Перевіряє таблицю Диски по тому ж ID
    3. Якщо диск знайдено — мержить дані (Kompletträder)
    4. Якщо тільки диск (шина порожня) — повертає тільки диск
    5. Якщо тільки шина — повертає шину

    Тип визначається автоматично в post_generator._detect_type()
    """
    tire  = get_tire_by_id(tire_id)
    felge = get_felge_by_id(tire_id)

    if tire and felge:
        # Компл. колеса: мержимо, дані дисків мають пріоритет для felgen-полів
        merged = {**tire}
        merged["hat_felgen"]    = True
        merged["felgen"]        = felge["felgen"]
        merged["grosse"]        = felge.get("grosse") or merged.get("grosse") or ""
        merged["pcd"]           = felge["pcd"]
        merged["et"]            = felge["et"]
        merged["zoll"]          = felge["zoll"]
        merged["dia"]           = felge["dia"]
        merged["lochzahl"]      = felge["lochzahl"]
        merged["felgen_marke"]  = felge["felgen_marke"]
        merged["felgen_modell"] = felge["felgen_modell"]
        # comment: якщо є у дисків і немає у шини — беремо з дисків
        if not merged.get("comment") and felge.get("comment"):
            merged["comment"] = felge["comment"]
        # Якщо прайс у дисків заданий окремо — не перетираємо шинний прайс
        if not merged.get("preis") and felge.get("preis"):
            merged["preis"] = felge["preis"]
        logger.info(f"get_tire_with_felgen({tire_id}): Kompletträder")
        return merged

    if tire:
        logger.info(f"get_tire_with_felgen({tire_id}): Reifen only")
        return tire

    if felge:
        logger.info(f"get_tire_with_felgen({tire_id}): Felgen only")
        return felge

    logger.warning(f"get_tire_with_felgen({tire_id}): not found anywhere")
    return None


def get_recent_felgen(limit: int = 10) -> list[dict]:
    """Повертає останні N записів з таблиці Диски."""
    try:
        sheet = _get_felgen_sheet()
        all_rows = sheet.get_all_records(
            head=1,
            default_blank="",
            numericise_ignore=["all"],
        )
        valid = [r for r in all_rows if str(r.get("ID", "")).strip().isdigit()]
        return valid[-limit:][::-1]
    except Exception as e:
        logger.error(f"get_recent_felgen: {e}")
        return []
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


def get_gallery_urls(tire_id: str) -> list[str]:
    return [p["URL"] for p in get_photos(tire_id, "gallery") if p.get("URL")]


def get_quick_url(tire_id: str) -> str:
    photos = get_photos(tire_id, "quick")
    return photos[0]["URL"] if photos else ""


def get_gallery_count(tire_id: str) -> int:
    return len(get_photos(tire_id, "gallery"))


def mark_used_in_post(tire_id: str) -> bool:
    try:
        sheet = _get_sheet()
        tid   = _fmt_id(tire_id)
        all_vals = sheet.get_all_values()  # всі рядки як списки

        for i, row in enumerate(all_vals):
            sheet_row = i + 1
            if sheet_row < PHOTOS_DATA_START:
                continue
            row_tid  = _fmt_id(str(row[PCOL_TIRE_ID - 1]) if len(row) >= PCOL_TIRE_ID else "")
            row_type = row[PCOL_TYPE - 1] if len(row) >= PCOL_TYPE else ""
            if row_tid == tid and row_type == "gallery":
                sheet.update_cell(sheet_row, PCOL_USED_IN_POST, "TRUE")

        logger.info(f"mark_used_in_post: done for {tid}")
        return True
    except Exception as e:
        logger.error(f"mark_used_in_post error: {e}")
        return False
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

    ok_models   = [r.spec.model for r in results if r.status == "✅"]
    warn_models = [r.spec.model for r in results if r.status == "⚠️"]

    logger.info(f"ok={len(ok_models)} warn={len(warn_models)}")

    def shorten(name: str) -> str:
        return re.sub(r"\s*\([^)]*\)\s*\d{4}.*", "", name).strip()

    seen = set()
    cars = []
    for name in ok_models + warn_models:
        short = shorten(name)
        if short not in seen:
            seen.add(short)
            cars.append(short)

    if not cars:
        logger.warning("_build_passend_section: check_fitment не знайшов відповідних авто")
        return ""

    lines = []
    for car in cars[:10]:
        lines.append(f"▪ {car}")
    return "\n".join(lines)


# ── Zustand варіації ─────────────────────────────────────────────────────────

import hashlib

def _zustand(item_id: str) -> str:
    variants = [
        "Guter gebrauchter Zustand.\nNormale Gebrauchsspuren vorhanden, keine Beschaedigungen.",
        "Gepflegter Gebrauchtartikel in gutem Zustand.\nKleinere Gebrauchsspuren sind vorhanden.",
        "Guter Zustand fuer das Alter.\nNormale Gebrauchsspuren und kleinere Kratzer vorhanden.",
    ]
    idx = int(hashlib.md5(str(item_id).encode()).hexdigest(), 16) % len(variants)
    return variants[idx]


# ── Шаблонна генерація ────────────────────────────────────────────────────────

def _fmt(val, fallback="") -> str:
    return str(val).strip() if val else fallback


def _post_reifen(item: dict, index_str: str) -> str:
    s       = _fmt(item.get("set"), "4")
    marke   = _fmt(item.get("marke"))
    modell  = _fmt(item.get("modell"))
    grosse  = _fmt(item.get("grosse"))
    saison  = _fmt(item.get("saison"))
    dot     = _fmt(item.get("dot"))
    profil  = _fmt(item.get("profil_mm"))
    tid     = _fmt_id(item.get("id", ""))
    comment = _fmt(item.get("comment"))

    comment_block = f"\n{comment}\n" if comment else ""

    # Список авто для Reifen (inline через кому)
    passend = _build_passend_section(item)
    if passend:
        cars_inline = ", ".join(
            line.lstrip("▪ ").strip() for line in passend.splitlines() if line.strip()
        )
        passend_block = f"\nPassend fuer viele Modelle, z. B.:\n{cars_inline} u. a.\n"
    else:
        passend_block = ""

    return (
        f"{s}x {marke} {modell} {grosse} {saison}\n\n"
        f"Zum Verkauf stehen {s} Sommerreifen der Premium-Marke {marke}.\n\n"
        f"{marke} {modell}\n"
        f"{grosse} {index_str}\n"
        f"DOT {dot}\n"
        f"Profil ca. {profil} mm\n"
        f"{comment_block}\n"
        f"Die Reifen befinden sich in einem sehr guten gebrauchten Zustand.\n\n"
        f"✅ Keine Beschaedigungen\n"
        f"✅ Keine Schnitte\n"
        f"✅ Gleichmaessiges Profil\n"
        f"✅ Sofort einsatzbereit\n"
        f"{passend_block}\n"
        f"✅ Montage moeglich\n"
        f"✅ Abholung oder Lieferung moeglich\n\n"
        f"Ausserdem haben wir eine grosse Auswahl an gebrauchten Reifen und Alufelgen auf Lager — fuer jedes Budget.\n\n"
        f"Bei Fragen gerne melden.\n"
        f"Schnelle Antwort.\n\n"
        f"{tid}"
    )


def _post_felgen(item: dict, passend: str) -> str:
    s      = _fmt(item.get("set"), "4")
    marke  = _fmt(item.get("felgen_marke"))
    zoll   = _fmt(item.get("zoll"))
    pcd    = _fmt(item.get("pcd"))
    et     = _fmt(item.get("et"))
    dia    = _fmt(item.get("dia"))
    loch   = _fmt(item.get("lochzahl"))
    kba    = _fmt(item.get("felgen_modell"))
    grosse = _fmt(item.get("grosse"))
    tid    = _fmt_id(item.get("id", ""))

    # ── Тайтл ──
    original = "Original " if _is_oem(marke) else ""
    title = f"{marke} Alufelgen {zoll}\" — {s} Stück"

    # ── Felgendaten блок ──
    felg_lines = ["Felgendaten:"]
    if marke:
        felg_lines.append(f"{original}{marke} Alufelgen")
    if kba and kba not in ("-", ""):
        kba_label = kba if kba.upper().startswith("KBA") else f"KBA {kba}"
        felg_lines.append(kba_label)
    if zoll:
        felg_lines.append(f"{zoll} Zoll")
    if et:
        felg_lines.append(et)
    if pcd:
        felg_lines.append(pcd)
    felg_lines.append("")
    if dia:
        felg_lines.append(f"DIA {dia}")
    if loch:
        felg_lines.append(f"{loch}-Loch")
    if grosse:
        felg_lines.append(f"Groesse: {grosse}")
    felgendaten_block = "\n".join(felg_lines)

    zustand = _zustand(tid)
    passend_block = f"{passend}\n" if passend else ""

    return (
        f"{title}\n\n"
        f"{felgendaten_block}\n\n\n"
        f"Zustand:\n"
        f"{zustand}\n\n\n"
        f"Passend u.a. fuer:\n"
        f"{passend_block}"
        f"Bitte selbst pruefen, ob die Felgen zu Ihrem Fahrzeug passen.\n\n"
        f"✅ Montage moeglich\n\n"
        f"Grosse Auswahl an gebrauchten Reifen & Alufelgen laufend auf Lager.\n"
        f"Bei Interesse gerne melden — schnelle Antwort!\n\n"
        f"{tid}"
    )


def _post_komplett(item: dict, index_str: str, passend: str) -> str:
    s        = _fmt(item.get("set"), "4")
    fmarke   = _fmt(item.get("felgen_marke"))
    fmodell  = _fmt(item.get("felgen_modell"))
    zoll     = _fmt(item.get("zoll"))
    pcd      = _fmt(item.get("pcd"))
    et       = _fmt(item.get("et"))
    dia      = _fmt(item.get("dia"))
    loch     = _fmt(item.get("lochzahl"))
    rmarke   = _fmt(item.get("marke"))
    rmodell  = _fmt(item.get("modell"))
    grosse   = _fmt(item.get("grosse"))
    saison   = _fmt(item.get("saison"))
    dot      = _fmt(item.get("dot"))
    profil   = _fmt(item.get("profil_mm"))
    tid      = _fmt_id(item.get("id", ""))
    comment  = _fmt(item.get("comment"))

    # ── Тайтл ──
    original = "Original " if _is_oem(fmarke) else ""
    saison_label = saison + "reifen" if saison else "Reifen"
    title = f"{s}x {original}{fmarke} Alufelgen {zoll} Zoll {saison_label} {grosse}"

    # ── Felgendaten блок ──
    felg_lines = ["Felgendaten:"]
    if fmarke:
        felg_lines.append(f"{original}{fmarke} Alufelgen")
    if fmodell and fmodell not in ("-", ""):
        kba_label = fmodell if fmodell.upper().startswith("KBA") else f"KBA {fmodell}"
        felg_lines.append(kba_label)
    if zoll:
        felg_lines.append(f"{zoll} Zoll")
    if et:
        felg_lines.append(et)
    if pcd:
        felg_lines.append(pcd)
    felg_lines.append("")
    if dia:
        felg_lines.append(f"DIA {dia}")
    if loch:
        felg_lines.append(f"{loch}-Loch")
    if grosse:
        felg_lines.append(f"Groesse: {grosse}")
    felgendaten_block = "\n".join(felg_lines)

    comment_block = f"\n{comment}\n" if comment else ""
    passend_block = f"{passend}\n" if passend else ""
    zustand = _zustand(tid)

    return (
        f"{title}\n\n"
        f"{felgendaten_block}\n\n"
        f"Reifen:\n"
        f"{rmarke} {rmodell}\n"
        f"{grosse} {index_str}\n"
        f"DOT {dot}\n"
        f"Profil: {profil} mm\n"
        f"{comment_block}\n\n"
        f"Zustand:\n"
        f"{zustand}\n\n\n"
        f"Passend u.a. fuer:\n"
        f"{passend_block}"
        f"Bitte selbst pruefen, ob die Felgen zu Ihrem Fahrzeug passen.\n\n"
        f"✅ Montage moeglich\n\n"
        f"Grosse Auswahl an gebrauchten Reifen & Alufelgen laufend auf Lager.\n"
        f"Bei Interesse gerne melden — schnelle Antwort!\n\n"
        f"{tid}"
    )


# ── Головна функція ───────────────────────────────────────────────────────────

def generate_kleinanzeigen_post(item: dict) -> str:
    belastung = item.get("belastung") or ""
    geschw    = item.get("geschw")    or ""
    index_str = f"{belastung}{geschw}".strip()

    item_type = _detect_type(item)

    logger.info(
        f"generate_kleinanzeigen_post: ID={item.get('id')} type={item_type} "
        f"pcd={item.get('pcd')!r} et={item.get('et')!r} zoll={item.get('zoll')!r}"
    )

    passend = ""
    if item_type in ("felgen", "komplettraeder"):
        passend = _build_passend_section(item)

    if item_type == "reifen":
        text = _post_reifen(item, index_str)
    elif item_type == "felgen":
        text = _post_felgen(item, passend)
    else:
        text = _post_komplett(item, index_str, passend)

    logger.info(f"Post generated: ID={item.get('id')} type={item_type}")
    return text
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
