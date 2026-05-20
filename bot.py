from __future__ import annotations
import logging
import os
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, ReplyKeyboardRemove,
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ConversationHandler, ContextTypes, filters,
)
from config import TELEGRAM_BOT_TOKEN, ALLOWED_USER_ID
from vision import analyze_tire_photos, format_tire_summary
from cloudinary_handler import upload_quick_photo, upload_gallery_photo
from sheets import add_tire, get_tire_by_id, get_recent_tires, _get_sheet, get_next_id, _build_felgen_str
from photos_sheet import (
    add_photo, get_quick_url, get_gallery_urls,
    get_gallery_count as photos_gallery_count, mark_used_in_post,
)
from post_generator import generate_kleinanzeigen_post

# ── Logging ───────────────────────────────────────────────────────────────────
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
    ADD_PHOTOS,          # збір фото (можна кілька)
    ADD_CONFIRM,         # підтвердження / редагування
    ADD_EDIT_FIELD,      # вибір поля для редагування
    ADD_EDIT_VALUE,      # введення нового значення
    ADD_EDIT_SIZE_R,     # вибір R (діаметр) при редагуванні розміру
    ADD_EDIT_SIZE_WH,    # вибір ширини/профілю після R
    ADD_FELGEN,          # питання про диски (якщо не розпізнано)
    ADD_FELGEN_VALUE,    # введення розміру дисків
    ADD_PRICE,
    ADD_SET,
    GALLERY_ID,
    GALLERY_WAIT,
) = range(12)

# ── Моделі шин по марках ─────────────────────────────────────────────────────
BRAND_MODELS: dict[str, list[str]] = {
    "Continental": [
        "ContiSportContact 5", "ContiSportContact 6", "PremiumContact 6",
        "PremiumContact 7", "EcoContact 6", "WinterContact TS 860",
        "WinterContact TS 870", "AllSeasonContact 2", "VanContact 200",
        "ContiCrossContact ATR",
    ],
    "Michelin": [
        "Primacy 4", "Primacy 5", "Pilot Sport 4", "Pilot Sport 4S",
        "Pilot Sport 5", "CrossClimate 2", "Alpin 6", "Agilis 3",
        "e.Primacy", "Latitude Sport 3",
    ],
    "Pirelli": [
        "P Zero", "P Zero PZ4", "Cinturato P7", "Cinturato P1",
        "Scorpion Verde", "Scorpion Zero", "Winter Sottozero 3",
        "Ice Zero 2", "Cinturato All Season SF2",
    ],
    "Nokian": [
        "Hakkapeliitta 9", "Hakkapeliitta R3", "WR D4", "WR Snowproof P",
        "Seasonproof 1", "Powerproof 1", "Hakka Blue 3",
    ],
    "Goodyear": [
        "Eagle F1 Asymmetric 5", "Eagle F1 Asymmetric 6",
        "EfficientGrip 2", "EfficientGrip Performance 2",
        "UltraGrip 9+", "UltraGrip Performance+",
        "Vector 4Seasons Gen-3", "Wrangler AT Adventure",
    ],
    "Bridgestone": [
        "Turanza T005", "Turanza T006", "Potenza Sport",
        "Potenza S007", "Blizzak LM005", "Blizzak DM-V3",
        "Weather Control A005 EVO", "Duravis R660",
    ],
    "Dunlop": [
        "Sport Maxx RT2", "Sport Maxx Race 2",
        "SportMaxx 060+", "Street Response 2",
        "Winter Sport 5", "SP Winter Sport 4D",
        "All Season Maxx AS1",
    ],
    "Hankook": [
        "Ventus S1 evo3", "Ventus S1 evo2", "Ventus Prime4",
        "Kinergy 4S2", "Winter i*cept evo3", "Winter i*Pike RS2",
        "Dynapro AT2", "Dynapro HP2",
    ],
    "Falken": [
        "Azenis FK520", "Azenis FK510", "Euroall Season AS210",
        "Eurowinter HS01", "Wildpeak AT3W", "Sincera SN110",
    ],
    "Yokohama": [
        "Advan Sport V107", "Advan Fleva V701", "BluEarth-GT AE51",
        "BluEarth-4S AW21", "W.Drive V905", "Geolandar A/T G015",
    ],
}

# ── Популярні розміри по діаметрах ───────────────────────────────────────────
SIZE_BY_R: dict[str, list[str]] = {
    "R15": ["195/65 R15", "205/65 R15", "185/60 R15", "195/55 R15", "205/60 R15"],
    "R16": ["205/55 R16", "215/55 R16", "205/60 R16", "215/60 R16", "225/55 R16", "195/55 R16"],
    "R17": ["225/45 R17", "225/50 R17", "215/55 R17", "235/45 R17", "205/50 R17", "245/45 R17", "255/40 R17"],
    "R18": ["225/40 R18", "245/40 R18", "225/45 R18", "235/40 R18", "255/35 R18", "235/45 R18", "265/35 R18"],
    "R19": ["245/40 R19", "255/40 R19", "235/35 R19", "275/35 R19", "265/35 R19", "225/40 R19"],
    "R20": ["245/35 R20", "255/35 R20", "275/30 R20", "265/35 R20", "235/35 R20", "285/30 R20"],
    "R21": ["275/35 R21", "265/35 R21", "255/40 R21", "295/30 R21"],
}

# ── Популярні розміри дисків ─────────────────────────────────────────────────
FELGEN_SIZES = [
    "7J x 17 | 5x112 | ET35",
    "7.5J x 18 | 5x112 | ET35",
    "8J x 18 | 5x114.3 | ET35",
    "7J x 16 | 5x112 | ET38",
    "8.5J x 19 | 5x112 | ET33",
    "8J x 17 | 5x120 | ET34",
    "9J x 20 | 5x112 | ET33",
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

FIELD_SIMPLE_HINTS = {
    "saison":    ["Sommer", "Winter", "Ganzjahres"],
    "profil_mm": ["4", "5", "6", "7", "8", "9", "10"],
    "belastung": ["84", "87", "91", "94", "96", "98", "100", "102", "104", "106", "108"],
    "geschw":    ["H", "T", "V", "W", "Y"],
}


# ── Головне меню ──────────────────────────────────────────────────────────────
def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Додати шину",    callback_data="menu_add")],
        [InlineKeyboardButton("📸 Додати фото",    callback_data="menu_addphoto")],
        [InlineKeyboardButton("📋 Список товарів", callback_data="menu_list")],
    ])


async def show_main_menu(update: Update, text: str = "🚗 *CarWheel Bot*\nОберіть дію:") -> None:
    if update.callback_query:
        await update.callback_query.edit_message_text(
            text, parse_mode="Markdown", reply_markup=main_menu_keyboard()
        )
    else:
        await update.message.reply_text(
            text, parse_mode="Markdown", reply_markup=main_menu_keyboard()
        )


# ── Guard ─────────────────────────────────────────────────────────────────────
def auth(func):
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if not user or user.id != ALLOWED_USER_ID:
            if update.message:
                await update.message.reply_text("⛔ Немає доступу.")
            return ConversationHandler.END
        return await func(update, ctx)
    wrapper.__name__ = func.__name__
    return wrapper


# ── /start ────────────────────────────────────────────────────────────────────
@auth
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await show_main_menu(update)


# ── Callback: меню ────────────────────────────────────────────────────────────
async def menu_list_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "menu_back":
        await show_main_menu(update)
        return

    if query.data == "menu_list":
        tires = get_recent_tires(10)
        if not tires:
            await query.edit_message_text("Таблиця порожня.", reply_markup=main_menu_keyboard())
            return
        lines = ["*Останні товари:*\n"]
        for t in tires:
            lines.append(
                f"🔹 *{t.get('ID','?')}* — {t.get('Marke','')} {t.get('Modell','')} "
                f"{t.get('Größe','')} | {t.get('Preis','')} | {t.get('Status','')}"
            )
        await query.edit_message_text(
            "\n".join(lines),
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("◀️ Меню", callback_data="menu_back")
            ]]),
        )


# ── /list /info /post ─────────────────────────────────────────────────────────
@auth
async def cmd_list(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    tires = get_recent_tires(10)
    if not tires:
        await update.message.reply_text("Таблиця порожня.")
        return
    lines = ["*Останні товари:*\n"]
    for t in tires:
        lines.append(
            f"🔹 *{t.get('ID','?')}* — {t.get('Marke','')} {t.get('Modell','')} "
            f"{t.get('Größe','')} | {t.get('Preis','')} | {t.get('Status','')}"
        )
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@auth
async def cmd_info(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if not args:
        await update.message.reply_text("Використання: /info 0021")
        return
    tire_id     = args[0].strip().zfill(4)
    tire        = get_tire_by_id(tire_id)
    if not tire:
        await update.message.reply_text(f"❌ Товар {tire_id} не знайдено.")
        return
    quick_url   = get_quick_url(tire_id)
    gallery_cnt = photos_gallery_count(tire_id)
    photo_line  = f"🔗 [Quick photo]({quick_url})" if quick_url else "📷 Фото відсутнє"
    folder_line = f"📁 Папка: `{tire.get('folder','—')}`"
    felgen_line = f"🔧 Диски: {tire['felgen']}" if tire.get("felgen") else ""
    text = (
        f"*ID {tire['id']}* — {tire['status']}\n"
        f"🔹 {tire['marke']} {tire['modell']} {tire['grosse']}\n"
        f"🔹 DOT: {tire['dot']} | {tire['saison']} | {tire['set']}x\n"
        f"🔹 Профіль: {tire['profil_mm']} мм | LI: {tire['belastung']} | SI: {tire['geschw']}\n"
        + (f"{felgen_line}\n" if felgen_line else "")
        + f"🔹 Ціна: {tire['preis']}\n"
        f"📸 Галерея: {gallery_cnt} фото\n"
        f"{folder_line}\n"
        f"{photo_line}"
    )
    await update.message.reply_text(text, parse_mode="Markdown", disable_web_page_preview=False)


@auth
async def cmd_post(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if not args:
        await update.message.reply_text("Використання: /post 0021")
        return
    tire_id      = args[0].strip().zfill(4)
    tire         = get_tire_by_id(tire_id)
    if not tire:
        await update.message.reply_text(f"❌ Товар {tire_id} не знайдено.")
        return
    gallery_urls = get_gallery_urls(tire_id)
    if not gallery_urls:
        await update.message.reply_text(
            f"⚠️ Для посту потрібні гарні фото!\nДодай: /addphoto {tire_id}"
        )
        return
    await update.message.reply_text("✍️ Генерую текст посту...")
    tire["gallery_urls"] = gallery_urls
    post_text = generate_kleinanzeigen_post(tire)
    await update.message.reply_text(f"```\n{post_text}\n```", parse_mode="Markdown")
    mark_used_in_post(tire_id)
    await update.message.reply_text(
        f"📸 {len(gallery_urls)} фото готові для посту.\nПозначено як Used_In_Post ✅",
        reply_markup=main_menu_keyboard(),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ADD TIRE — CONVERSATION
# ═══════════════════════════════════════════════════════════════════════════════

@auth
async def add_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    ctx.user_data["add_photos"] = []   # список bytes зібраних фото

    text = (
        "📸 *Надішли фото шини* (1–3 фото).\n"
        "Gemini розпізнає дані з усіх фото разом.\n\n"
        "Коли всі фото надіслані — натисни *✅ Аналізувати*\n\n"
        "_/cancel — повернутись у меню_"
    )
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Аналізувати", callback_data="photos_done"),
    ]])

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, parse_mode="Markdown", reply_markup=kb)
    else:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)
    return ADD_PHOTOS


async def add_got_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Отримали одне фото — додаємо до буферу."""
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    photo_file  = await update.message.photo[-1].get_file()
    photo_bytes = bytes(await photo_file.download_as_bytearray())
    ctx.user_data.setdefault("add_photos", []).append(photo_bytes)

    count = len(ctx.user_data["add_photos"])
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Аналізувати", callback_data="photos_done"),
        InlineKeyboardButton("➕ Ще фото",     callback_data="photos_more"),
    ]])
    await update.message.reply_text(
        f"📷 Фото {count} додано.\n"
        f"{'Можна надіслати ще або натисни Аналізувати.' if count < 3 else 'Максимум 3 фото — натисни Аналізувати.'}",
        reply_markup=kb,
    )
    return ADD_PHOTOS


async def add_photos_done_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Юзер натиснув Аналізувати."""
    query = update.callback_query
    await query.answer()

    photos = ctx.user_data.get("add_photos", [])
    if not photos:
        await query.edit_message_text(
            "Надішли хоча б одне фото!",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Аналізувати", callback_data="photos_done"),
            ]]),
        )
        return ADD_PHOTOS

    await query.edit_message_text(f"🔍 Аналізую {len(photos)} фото...")

    data = await analyze_tire_photos(photos)
    ctx.user_data["vision"] = data or {}

    if not data:
        await query.message.reply_text(
            "😕 Не вдалось розпізнати. Надішли інше фото або /cancel"
        )
        ctx.user_data["add_photos"] = []
        return ADD_PHOTOS

    return await _show_confirm(query.message, ctx, edit=False)


async def add_photos_more_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Юзер хоче ще фото."""
    query = update.callback_query
    await query.answer()
    count = len(ctx.user_data.get("add_photos", []))
    if count >= 3:
        await query.answer("Максимум 3 фото", show_alert=True)
        return ADD_PHOTOS
    await query.edit_message_text(
        f"📷 Вже є {count} фото. Надішли ще одне:",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Аналізувати", callback_data="photos_done"),
        ]]),
    )
    return ADD_PHOTOS


# ── Confirm / Edit ────────────────────────────────────────────────────────────

async def _show_confirm(msg, ctx: ContextTypes.DEFAULT_TYPE, edit: bool = False):
    data    = ctx.user_data.get("vision", {})
    summary = format_tire_summary(data)
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Вірно",      callback_data="confirm_ok"),
        InlineKeyboardButton("✏️ Виправити", callback_data="confirm_edit"),
    ]])
    text = f"Знайдено:\n\n{summary}\n\n_Дані вірні?_"

    if edit and hasattr(msg, "edit_text"):
        await msg.edit_text(text, parse_mode="Markdown", reply_markup=keyboard)
    else:
        await msg.reply_text(text, parse_mode="Markdown", reply_markup=keyboard)

    # Перевіряємо диски
    if data.get("hat_felgen") and not data.get("felgen_confirmed"):
        return ADD_CONFIRM   # спочатку підтверджуємо основні дані
    return ADD_CONFIRM


async def add_confirm_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "confirm_ok":
        data = ctx.user_data.get("vision", {})
        has_felgen = data.get("hat_felgen", False)

        # Якщо є диски — вже є дані, якщо ні — питаємо
        if not has_felgen and not data.get("felgen_confirmed"):
            kb = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("✅ Так, є диски", callback_data="felgen_yes"),
                    InlineKeyboardButton("❌ Без дисків",   callback_data="felgen_no"),
                ],
            ])
            await query.edit_message_text(
                "🔧 *На фото є диски (Felgen)?*",
                parse_mode="Markdown",
                reply_markup=kb,
            )
            return ADD_FELGEN

        await query.edit_message_text(
            "💶 Введи ціну (тільки число, наприклад: `140`)",
            parse_mode="Markdown",
        )
        return ADD_PRICE

    # confirm_edit
    labels = list(FIELD_LABELS.values())
    rows   = [labels[i:i+2] for i in range(0, len(labels), 2)]
    await query.message.reply_text(
        "Яке поле виправити?",
        reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
    )
    return ADD_EDIT_FIELD


# ── Felgen ────────────────────────────────────────────────────────────────────

async def add_felgen_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "felgen_no":
        ctx.user_data["vision"]["hat_felgen"] = False
        ctx.user_data["vision"]["felgen_confirmed"] = True
        await query.edit_message_text(
            "💶 Введи ціну (тільки число, наприклад: `140`)",
            parse_mode="Markdown",
        )
        return ADD_PRICE

    # felgen_yes — пропонуємо популярні розміри
    rows = [[s] for s in FELGEN_SIZES]
    rows.append(["✏️ Ввести своє"])
    await query.edit_message_text(
        "🔧 Оберіть розмір дисків або введіть своє:",
        parse_mode="Markdown",
    )
    await query.message.reply_text(
        "Популярні розміри:",
        reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
    )
    return ADD_FELGEN_VALUE


async def add_felgen_value_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    value = update.message.text.strip()
    if value == "✏️ Ввести своє":
        await update.message.reply_text(
            "Введи розмір дисків (наприклад: `7J x 17 | 5x112 | ET35`):",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove(),
        )
        return ADD_FELGEN_VALUE

    ctx.user_data["vision"]["felgen"] = value
    ctx.user_data["vision"]["hat_felgen"] = True
    ctx.user_data["vision"]["felgen_confirmed"] = True

    await update.message.reply_text(
        "💶 Введи ціну (тільки число, наприклад: `140`)",
        parse_mode="Markdown",
        reply_markup=ReplyKeyboardRemove(),
    )
    return ADD_PRICE


# ── Edit field / value ────────────────────────────────────────────────────────

async def add_edit_field_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    chosen_label = update.message.text.strip()
    field = next((k for k, v in FIELD_LABELS.items() if v == chosen_label), None)
    if not field:
        labels = list(FIELD_LABELS.values())
        rows   = [labels[i:i+2] for i in range(0, len(labels), 2)]
        await update.message.reply_text(
            "Оберіть поле зі списку 👇",
            reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
        )
        return ADD_EDIT_FIELD

    ctx.user_data["edit_field"] = field
    current = ctx.user_data.get("vision", {}).get(field) or "—"
    label   = FIELD_LABELS[field]

    # ── Розмір — двохкроковий вибір ──
    if field == "grosse":
        r_keys = list(SIZE_BY_R.keys())
        rows = [r_keys[i:i+4] for i in range(0, len(r_keys), 4)]
        rows.append(["✏️ Ввести своє"])
        await update.message.reply_text(
            f"*{label}*\nЗараз: `{current}`\n\nОберіть діаметр (R):",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
        )
        return ADD_EDIT_SIZE_R

    # ── Марка → показуємо список марок ──
    if field == "marke":
        brands = list(BRAND_MODELS.keys())
        rows = [brands[i:i+2] for i in range(0, len(brands), 2)]
        rows.append(["✏️ Ввести своє"])
        await update.message.reply_text(
            f"*{label}*\nЗараз: `{current}`\n\nОберіть марку:",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
        )
        return ADD_EDIT_VALUE

    # ── Модель → показуємо за поточною маркою ──
    if field == "modell":
        marke = ctx.user_data.get("vision", {}).get("marke", "")
        models = BRAND_MODELS.get(marke, [])
        if models:
            rows = [[m] for m in models]
            rows.append(["✏️ Ввести своє"])
            await update.message.reply_text(
                f"*{label}*\nЗараз: `{current}`\n\nПопулярні моделі для {marke}:",
                parse_mode="Markdown",
                reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
            )
        else:
            await update.message.reply_text(
                f"*{label}*\nЗараз: `{current}`\n\nВведи назву моделі:",
                parse_mode="Markdown",
                reply_markup=ReplyKeyboardRemove(),
            )
        return ADD_EDIT_VALUE

    # ── Диски ──
    if field == "felgen":
        rows = [[s] for s in FELGEN_SIZES]
        rows.append(["✏️ Ввести своє", "❌ Без дисків"])
        await update.message.reply_text(
            f"*{label}*\nЗараз: `{current}`\n\nОберіть або введіть:",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
        )
        return ADD_EDIT_VALUE

    # ── Прості поля з підказками ──
    hints = FIELD_SIMPLE_HINTS.get(field, [])
    if hints:
        rows = [hints[i:i+4] for i in range(0, len(hints), 4)]
        rows.append(["✏️ Ввести своє"])
        await update.message.reply_text(
            f"*{label}*\nЗараз: `{current}`\n\nОберіть або введіть:",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
        )
    else:
        await update.message.reply_text(
            f"*{label}*\nЗараз: `{current}`\n\nВведи нове значення:",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove(),
        )
    return ADD_EDIT_VALUE


async def add_edit_size_r(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Юзер обрав R (діаметр) — тепер показуємо ширини/профілі."""
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    r_choice = update.message.text.strip()

    if r_choice == "✏️ Ввести своє":
        await update.message.reply_text(
            "Введи розмір вручну (наприклад: `225/45 R17`):",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove(),
        )
        return ADD_EDIT_VALUE

    sizes = SIZE_BY_R.get(r_choice)
    if not sizes:
        # Не знайшли — просимо вручну
        await update.message.reply_text(
            f"Введи повний розмір для {r_choice} вручну:",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove(),
        )
        return ADD_EDIT_VALUE

    ctx.user_data["edit_size_r"] = r_choice
    rows = [[s] for s in sizes]
    rows.append(["✏️ Ввести своє"])
    await update.message.reply_text(
        f"Популярні розміри для *{r_choice}*:",
        parse_mode="Markdown",
        reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
    )
    return ADD_EDIT_SIZE_WH


async def add_edit_size_wh(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Юзер обрав повний розмір або вводить вручну."""
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    value = update.message.text.strip()
    if value == "✏️ Ввести своє":
        r = ctx.user_data.get("edit_size_r", "")
        await update.message.reply_text(
            f"Введи розмір вручну (наприклад: `225/45 {r}`):",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove(),
        )
        # Чекаємо на ADD_EDIT_VALUE
        ctx.user_data["edit_field"] = "grosse"
        return ADD_EDIT_VALUE

    ctx.user_data.setdefault("vision", {})["grosse"] = value
    ctx.user_data["edit_field"] = None
    await update.message.reply_text("✅ Розмір оновлено.", reply_markup=ReplyKeyboardRemove())
    await _show_updated_summary(update, ctx)
    return ADD_CONFIRM


async def add_edit_value_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    value = update.message.text.strip()

    if value == "✏️ Ввести своє":
        field = ctx.user_data.get("edit_field", "")
        label = FIELD_LABELS.get(field, field)
        await update.message.reply_text(
            f"*{label}* — введи значення вручну:",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove(),
        )
        return ADD_EDIT_VALUE

    if value == "❌ Без дисків":
        ctx.user_data.setdefault("vision", {})["hat_felgen"] = False
        ctx.user_data["vision"].pop("felgen", None)
        ctx.user_data["edit_field"] = None
        await update.message.reply_text("✅ Диски прибрано.", reply_markup=ReplyKeyboardRemove())
        await _show_updated_summary(update, ctx)
        return ADD_CONFIRM

    field = ctx.user_data.get("edit_field")

    # Якщо змінили марку — скидаємо модель
    if field == "marke":
        ctx.user_data.setdefault("vision", {})["marke"] = value
        ctx.user_data["vision"]["modell"] = None
        ctx.user_data["edit_field"] = None
        await update.message.reply_text("✅ Марку оновлено.", reply_markup=ReplyKeyboardRemove())
        await _show_updated_summary(update, ctx)
        return ADD_CONFIRM

    if field == "felgen":
        ctx.user_data.setdefault("vision", {})["felgen"] = value
        ctx.user_data["vision"]["hat_felgen"] = True
        ctx.user_data["vision"]["felgen_confirmed"] = True
    elif field:
        ctx.user_data.setdefault("vision", {})[field] = value

    ctx.user_data["edit_field"] = None
    await update.message.reply_text("✅ Оновлено.", reply_markup=ReplyKeyboardRemove())
    await _show_updated_summary(update, ctx)
    return ADD_CONFIRM


async def _show_updated_summary(source, ctx: ContextTypes.DEFAULT_TYPE):
    data    = ctx.user_data.get("vision", {})
    summary = format_tire_summary(data)
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Вірно",         callback_data="confirm_ok"),
        InlineKeyboardButton("✏️ Виправити ще", callback_data="confirm_edit"),
    ]])
    text = f"Оновлено:\n\n{summary}\n\n_Дані вірні?_"
    if hasattr(source, "edit_message_text"):
        await source.edit_message_text(text, parse_mode="Markdown", reply_markup=keyboard)
    else:
        await source.message.reply_text(text, parse_mode="Markdown", reply_markup=keyboard)


# ── Price & Set ───────────────────────────────────────────────────────────────

async def add_price(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    price = update.message.text.strip().replace("€", "").replace(",", ".").strip()
    if not price.replace(".", "").isdigit():
        await update.message.reply_text("Введи тільки число, наприклад: 140")
        return ADD_PRICE

    ctx.user_data["price"] = price
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("1", callback_data="set_1"),
            InlineKeyboardButton("2", callback_data="set_2"),
            InlineKeyboardButton("4", callback_data="set_4"),
        ],
        [InlineKeyboardButton("✏️ Інше", callback_data="set_CUSTOM")],
    ])
    await update.message.reply_text("Кількість шин у сеті?", reply_markup=keyboard)
    return ADD_SET


async def add_set_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "set_CUSTOM":
        await query.edit_message_text("Введи кількість шин:")
        return ADD_SET

    set_count = query.data.replace("set_", "")
    await _save_tire(query, ctx, set_count)
    return ConversationHandler.END


async def add_set_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END
    await _save_tire(update, ctx, update.message.text.strip())
    return ConversationHandler.END


async def _save_tire(source, ctx: ContextTypes.DEFAULT_TYPE, set_count: str):
    vision  = ctx.user_data["vision"]
    price   = ctx.user_data["price"]
    photos  = ctx.user_data.get("add_photos", [])

    if hasattr(source, "edit_message_text"):
        await source.edit_message_text("⏳ Зберігаю...")
        chat_id = source.message.chat_id
        bot     = source.get_bot()
    else:
        await source.message.reply_text("⏳ Зберігаю...", reply_markup=ReplyKeyboardRemove())
        chat_id = source.message.chat_id
        bot     = source.message.get_bot()

    # ── 1. Визначаємо ID ПЕРШИМ — читаємо реальний максимум з таблиці ──
    sheet   = _get_sheet()
    tire_id = get_next_id(sheet)   # напр. "0049"
    logger.info(f"_save_tire: reserved tire_id={tire_id}")

    # ── 2. Завантажуємо фото в Cloudinary (папка carwheel/tires/0049) ──
    photo_url = None
    if photos:
        try:
            photo_url = upload_quick_photo(photos[0], tire_id)
            logger.info(f"Quick photo uploaded for {tire_id}: {photo_url}")
        except Exception as e:
            logger.error(f"Cloudinary upload failed: {e}")

    # ── 3. Зберігаємо рядок в Google Sheets ──
    saved_id = add_tire(vision, price, set_count, tire_id=tire_id)

    # ── 4. Записуємо фото в таблицю Photos ──
    if photo_url:
        add_photo(saved_id, "quick", photo_url, index=0)

    folder_path = f"tires/{saved_id}"
    felgen_str  = _build_felgen_str(vision)

    await bot.send_message(
        chat_id=chat_id,
        text=(
            f"✅ *Товар #{saved_id} додано!*\n\n"
            f"🔹 {vision.get('marke','')} {vision.get('modell','')} {vision.get('grosse','')}\n"
            f"🔹 Ціна: {price}€ | {set_count}x\n"
            + (f"🔧 Диски: {felgen_str}\n" if felgen_str else "")
            + f"📁 `{folder_path}`\n\n"
            f"Додати гарні фото: /addphoto {saved_id}"
        ),
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard(),
    )
    ctx.user_data.clear()


# ── /cancel ────────────────────────────────────────────────────────────────────
async def cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    await show_main_menu(update, "Скасовано. Оберіть дію:")
    return ConversationHandler.END


# ═══════════════════════════════════════════════════════════════════════════════
# GALLERY — CONVERSATION
# ═══════════════════════════════════════════════════════════════════════════════

@auth
async def addphoto_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = "Введи ID товару (наприклад: `0021`)\n\n_/cancel — повернутись у меню_"
    args = ctx.args

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, parse_mode="Markdown")
        return GALLERY_ID

    if args:
        return await _start_gallery(update, ctx, args[0])

    await update.message.reply_text(text, parse_mode="Markdown")
    return GALLERY_ID


async def gallery_got_id(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END
    return await _start_gallery(update, ctx, update.message.text.strip())


async def _start_gallery(update: Update, ctx: ContextTypes.DEFAULT_TYPE, raw_id: str):
    tire_id = raw_id.strip().zfill(4)
    tire    = get_tire_by_id(tire_id)
    if not tire:
        await update.message.reply_text(f"❌ Товар {tire_id} не знайдено. Спробуй ще або /cancel")
        return GALLERY_ID

    existing = photos_gallery_count(tire_id)
    ctx.user_data["gallery_id"]          = tire_id
    ctx.user_data["gallery_new_urls"]    = []
    ctx.user_data["gallery_start_index"] = existing + 1

    await update.message.reply_text(
        f"📸 Надсилай фото для *ID {tire_id}*\n"
        f"_{tire.get('marke','')} {tire.get('modell','')} {tire.get('grosse','')}_\n"
        f"_(вже є: {existing} фото)_\n\n"
        f"Коли все — /done",
        parse_mode="Markdown",
    )
    return GALLERY_WAIT


async def gallery_got_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    tire_id = ctx.user_data.get("gallery_id")
    if not tire_id:
        return ConversationHandler.END

    photo_file  = await update.message.photo[-1].get_file()
    photo_bytes = bytes(await photo_file.download_as_bytearray())
    idx = ctx.user_data["gallery_start_index"] + len(ctx.user_data["gallery_new_urls"])
    url = upload_gallery_photo(photo_bytes, tire_id, idx)
    add_photo(tire_id, "gallery", url, index=idx)
    ctx.user_data["gallery_new_urls"].append(url)

    await update.message.reply_text(
        f"✅ Фото {idx} збережено. Надішли ще або /done"
    )
    return GALLERY_WAIT


async def gallery_done(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    tire_id  = ctx.user_data.get("gallery_id")
    new_urls = ctx.user_data.get("gallery_new_urls", [])

    if not new_urls:
        await update.message.reply_text("Жодного фото не надіслано.")
        return ConversationHandler.END

    total = photos_gallery_count(tire_id)
    await update.message.reply_text(
        f"✅ *{len(new_urls)} фото додано* для ID {tire_id}\n"
        f"Всього в галереї: {total}\n\n"
        f"Готуємо пост: /post {tire_id}",
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard(),
    )
    ctx.user_data.clear()
    return ConversationHandler.END


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

    add_conv = ConversationHandler(
        entry_points=[
            CommandHandler("add", add_start),
            CallbackQueryHandler(add_start, pattern="^menu_add$"),
        ],
        states={
            ADD_PHOTOS: [
                MessageHandler(filters.PHOTO, add_got_photo),
                CallbackQueryHandler(add_photos_done_callback, pattern="^photos_done$"),
                CallbackQueryHandler(add_photos_more_callback, pattern="^photos_more$"),
            ],
            ADD_CONFIRM: [
                CallbackQueryHandler(add_confirm_callback, pattern="^confirm_"),
            ],
            ADD_FELGEN: [
                CallbackQueryHandler(add_felgen_callback, pattern="^felgen_"),
            ],
            ADD_FELGEN_VALUE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_felgen_value_text),
            ],
            ADD_EDIT_FIELD: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_edit_field_text),
            ],
            ADD_EDIT_SIZE_R: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_edit_size_r),
            ],
            ADD_EDIT_SIZE_WH: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_edit_size_wh),
            ],
            ADD_EDIT_VALUE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_edit_value_text),
            ],
            ADD_PRICE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_price),
            ],
            ADD_SET: [
                CallbackQueryHandler(add_set_callback, pattern="^set_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_set_text),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        name="add_tire",
        per_message=False,
    )

    gallery_conv = ConversationHandler(
        entry_points=[
            CommandHandler("addphoto", addphoto_start),
            CallbackQueryHandler(addphoto_start, pattern="^menu_addphoto$"),
        ],
        states={
            GALLERY_ID:   [MessageHandler(filters.TEXT & ~filters.COMMAND, gallery_got_id)],
            GALLERY_WAIT: [
                MessageHandler(filters.PHOTO, gallery_got_photo),
                CommandHandler("done", gallery_done),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        name="add_gallery",
        per_message=False,
    )

    app.add_handler(CallbackQueryHandler(menu_list_callback, pattern="^menu_(list|back)$"))
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("list",  cmd_list))
    app.add_handler(CommandHandler("info",  cmd_info))
    app.add_handler(CommandHandler("post",  cmd_post))
    app.add_handler(add_conv)
    app.add_handler(gallery_conv)

    logger.info("✅ CarWheel Bot started")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
