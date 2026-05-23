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
    """Тихо видаляє повідомлення (ігноруємо помилки якщо вже видалено)."""
    try:
        await bot.delete_message(chat_id=chat_id, message_id=msg_id)
    except BadRequest:
        pass


async def _cleanup(ctx: ContextTypes.DEFAULT_TYPE, chat_id: int) -> None:
    """Видаляє всі повідомлення зі списку ctx.user_data['msgs_to_delete']."""
    ids = ctx.user_data.pop("msgs_to_delete", [])
    for mid in ids:
        await _delete_msg(ctx.bot, chat_id, mid)


def _track(ctx: ContextTypes.DEFAULT_TYPE, *msg_ids: int) -> None:
    """Додає IDs повідомлень до списку на видалення."""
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
    # get_tire_with_felgen мержить Tires + Диски автоматично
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

    # Завантажуємо фото
    photo_file  = await update.message.photo[-1].get_file()
    photo_bytes = bytes(await photo_file.download_as_bytearray())
    photo_bytes = process_photo(photo_bytes)  # ресайз до 1600x1200
    ctx.user_data.setdefault("add_photos", []).append(photo_bytes)
    _track(ctx, update.message.message_id)

    count = len(ctx.user_data["add_photos"])

    # Оновлюємо або надсилаємо єдине повідомлення зі статусом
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

    # felgen_yes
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

    value = query.data[3:]  # прибираємо префікс "fg_"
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
    ctx.user_data["vision"]["felgen_confirmed"] = True
    ctx.user_data.pop("awaiting_felgen_text", None)

    m = await update.message.reply_text("💶 *Введи ціну* (напр. `140`)", parse_mode="Markdown")
    _track(ctx, m.message_id)
    return ADD_PRICE


# ── Edit field ────────────────────────────────────────────────────────────────

async def edit_field_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    field = query.data[6:]  # "field_marke" → "marke"
    ctx.user_data["edit_field"] = field
    current = ctx.user_data.get("vision", {}).get(field) or "—"
    label   = FIELD_LABELS.get(field, field)

    if field == "grosse":
        buttons = [[InlineKeyboardButton(r, callback_data=f"r_{r}")] for r in SIZE_BY_R]
        buttons.append([InlineKeyboardButton("✏️ Своє", callback_data="r_custom")])
        await query.edit_message_text(
            f"*{label}* (зараз: `{current}`)\nОберіть діаметр:",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(buttons),
        )
        return ADD_EDIT_SIZE_R

    if field == "marke":
        brands = list(BRAND_MODELS.keys())
        rows = []
        for i in range(0, len(brands), 2):
            row = [InlineKeyboardButton(b, callback_data=f"val_{b}") for b in brands[i:i+2]]
            rows.append(row)
        rows.append([InlineKeyboardButton("✏️ Своє", callback_data="val_custom")])
        await query.edit_message_text(
            f"*{label}* (зараз: `{current}`)\nОберіть марку:",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return ADD_EDIT_VALUE

    if field == "modell":
        marke  = ctx.user_data.get("vision", {}).get("marke", "")
        models = BRAND_MODELS.get(marke, [])
        if models:
            btns = [[InlineKeyboardButton(m, callback_data=f"val_{m}")] for m in models]
            btns.append([InlineKeyboardButton("✏️ Своє", callback_data="val_custom")])
            await query.edit_message_text(
                f"*{label}* для {marke} (зараз: `{current}`):",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(btns),
            )
            return ADD_EDIT_VALUE
        await query.edit_message_text(
            f"*{label}* (зараз: `{current}`)\nВведи назву:",
            parse_mode="Markdown",
        )
        ctx.user_data["awaiting_text_field"] = field
        return ADD_EDIT_VALUE

    if field == "felgen":
        btns = [[InlineKeyboardButton(s, callback_data=f"val_{s}")] for s in FELGEN_SIZES]
        btns.append([InlineKeyboardButton("✏️ Своє", callback_data="val_custom"),
                     InlineKeyboardButton("❌ Без дисків", callback_data="val_no_felgen")])
        await query.edit_message_text(
            f"*{label}* (зараз: `{current}`):",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(btns),
        )
        return ADD_EDIT_VALUE

    hints = FIELD_HINTS.get(field, [])
    if hints:
        btns = []
        for i in range(0, len(hints), 4):
            btns.append([InlineKeyboardButton(h, callback_data=f"val_{h}") for h in hints[i:i+4]])
        btns.append([InlineKeyboardButton("✏️ Своє", callback_data="val_custom")])
        await query.edit_message_text(
            f"*{label}* (зараз: `{current}`):",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(btns),
        )
        return ADD_EDIT_VALUE

    # Текстове поле без підказок
    await query.edit_message_text(
        f"*{label}* (зараз: `{current}`)\nВведи нове значення:",
        parse_mode="Markdown",
    )
    ctx.user_data["awaiting_text_field"] = field
    return ADD_EDIT_VALUE


# ── Edit: розмір — крок 1 (R) ─────────────────────────────────────────────────

async def edit_size_r_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    r = query.data[2:]  # "r_R17" → "R17"
    if r == "custom":
        await query.edit_message_text("Введи розмір вручну (напр. `225/45 R17`):", parse_mode="Markdown")
        ctx.user_data["awaiting_text_field"] = "grosse"
        return ADD_EDIT_VALUE

    ctx.user_data["edit_size_r"] = r
    sizes = SIZE_BY_R.get(r, [])
    btns = [[InlineKeyboardButton(s, callback_data=f"wh_{s}")] for s in sizes]
    btns.append([InlineKeyboardButton("✏️ Своє", callback_data="wh_custom")])
    await query.edit_message_text(
        f"Розміри для *{r}*:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(btns),
    )
    return ADD_EDIT_SIZE_WH


# ── Edit: розмір — крок 2 (ширина/профіль) ───────────────────────────────────

async def edit_size_wh_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    val = query.data[3:]  # "wh_225/45 R17" → "225/45 R17"
    if val == "custom":
        r = ctx.user_data.get("edit_size_r", "")
        await query.edit_message_text(f"Введи розмір вручну для {r}:", parse_mode="Markdown")
        ctx.user_data["awaiting_text_field"] = "grosse"
        return ADD_EDIT_VALUE

    ctx.user_data.setdefault("vision", {})["grosse"] = val
    return await _refresh_confirm(query, ctx)


# ── Edit: inline value callback ───────────────────────────────────────────────

async def edit_value_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    val   = query.data[4:]  # "val_Michelin" → "Michelin"
    field = ctx.user_data.get("edit_field")

    if val == "custom":
        label = FIELD_LABELS.get(field, field)
        await query.edit_message_text(f"*{label}* — введи значення:", parse_mode="Markdown")
        ctx.user_data["awaiting_text_field"] = field
        return ADD_EDIT_VALUE

    if val == "no_felgen":
        ctx.user_data.setdefault("vision", {}).pop("felgen", None)
        ctx.user_data["vision"]["hat_felgen"] = False
        return await _refresh_confirm(query, ctx)

    ctx.user_data.setdefault("vision", {})[field] = val
    if field == "marke":
        ctx.user_data["vision"]["modell"] = None
    return await _refresh_confirm(query, ctx)


# ── Edit: текстовий ввід ──────────────────────────────────────────────────────

async def edit_text_value(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    field = ctx.user_data.pop("awaiting_text_field", None)
    if not field:
        return ADD_EDIT_VALUE

    value = update.message.text.strip()
    _track(ctx, update.message.message_id)

    if field == "felgen":
        ctx.user_data.setdefault("vision", {})["felgen"] = value
        ctx.user_data["vision"]["hat_felgen"] = True
    else:
        ctx.user_data.setdefault("vision", {})[field] = value
        if field == "marke":
            ctx.user_data["vision"]["modell"] = None

    m = await update.message.reply_text("✅ Збережено. Перевір дані:", parse_mode="Markdown")
    _track(ctx, m.message_id)
    await _show_confirm(m, ctx, edit=False)
    return ADD_CONFIRM


async def _refresh_confirm(query, ctx: ContextTypes.DEFAULT_TYPE):
    data    = ctx.user_data.get("vision", {})
    summary = format_tire_summary(data)
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Вірно",         callback_data="confirm_ok"),
        InlineKeyboardButton("✏️ Виправити ще", callback_data="confirm_edit"),
    ]])
    await query.edit_message_text(
        f"Оновлено:\n\n{summary}\n\n_Дані вірні?_",
        parse_mode="Markdown",
        reply_markup=kb,
    )
    return ADD_CONFIRM


# ── Price & Set ───────────────────────────────────────────────────────────────

async def add_price(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    price = update.message.text.strip().replace("€", "").replace(",", ".").strip()
    _track(ctx, update.message.message_id)

    if not price.replace(".", "").isdigit():
        m = await update.message.reply_text("Введи тільки число, напр. `140`", parse_mode="Markdown")
        _track(ctx, m.message_id)
        return ADD_PRICE

    ctx.user_data["price"] = price
    m = await update.message.reply_text(
        "Кількість шин у сеті?",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("1", callback_data="set_1"),
            InlineKeyboardButton("2", callback_data="set_2"),
            InlineKeyboardButton("4", callback_data="set_4"),
            InlineKeyboardButton("✏️ Інше", callback_data="set_custom"),
        ]]),
    )
    _track(ctx, m.message_id)
    return ADD_SET


async def set_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "set_custom":
        await query.edit_message_text("Введи кількість шин:")
        return ADD_SET

    count = query.data[4:]
    await _do_save(query.message, ctx, count, query.message.chat_id)
    return ConversationHandler.END


async def set_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END
    _track(ctx, update.message.message_id)
    await _do_save(update.message, ctx, update.message.text.strip(), update.message.chat_id)
    return ConversationHandler.END


# ── Збереження ────────────────────────────────────────────────────────────────

async def _do_save(msg, ctx: ContextTypes.DEFAULT_TYPE, set_count: str, chat_id: int):
    vision = ctx.user_data["vision"]
    price  = ctx.user_data["price"]
    photos = ctx.user_data.get("add_photos", [])

    # Чистимо всі попередні повідомлення
    await _cleanup(ctx, chat_id)

    prog = await ctx.bot.send_message(chat_id, "⏳ Зберігаю...")

    # 1. ID — читаємо максимум з таблиці
    sheet   = _get_sheet()
    tire_id = get_next_id(sheet)
    logger.info(f"Saving new tire: id={tire_id}")

    # 2. Cloudinary — завантажуємо перше фото
    photo_url = None
    photo_pid = None
    if photos:
        try:
            photo_url, photo_pid = upload_quick_photo(photos[0], tire_id)
        except Exception as e:
            logger.error(f"Cloudinary upload error: {e}")

    # 3. Google Sheets — записуємо рядок
    saved_id = add_tire(vision, price, set_count, tire_id=tire_id)

    # 3b. Якщо є диски — записуємо в таблицю "Диски" з тим самим ID
    if vision.get("hat_felgen"):
        import re as _re
        felgen_raw = vision.get("felgen") or ""
        # Визначаємо тип: Alufelge або Stahlfelge
        material = vision.get("felgen_material") or ""
        if not material:
            material = "Stahlfelge" if "stahl" in felgen_raw.lower() else "Alufelge"

        # Парсимо рядок "7J x 17 | 5x112 | ET35" або окремі поля
        pcd  = vision.get("felgen_lochkreis") or ""
        et   = vision.get("felgen_einpresstiefe") or ""
        zoll = vision.get("felgen_grosse") or ""

        # Якщо окремих полів немає — витягуємо з felgen_raw
        if not pcd:
            m = _re.search(r"(\d+x[\d.]+)", felgen_raw)
            if m: pcd = m.group(1)
        if not et:
            m = _re.search(r"(ET\s*\d+|IS\s*\d+)", felgen_raw, _re.IGNORECASE)
            if m: et = m.group(1)
        if not zoll:
            m = _re.search(r"(\d{2})\s*(?:Zoll|")", felgen_raw, _re.IGNORECASE)
            if not m:
                m = _re.search(r"[Jx]\s*(\d{2})", felgen_raw)
            if m: zoll = m.group(1)

        felge_data = {
            "felgen_marke": material,   # Alufelge / Stahlfelge
            "felgen_modell": "",
            "pcd":    pcd,
            "et":     et,
            "zoll":   zoll,
            "dia":    vision.get("felgen_dia") or "",
            "lochzahl": pcd.split("x")[0] if "x" in pcd else "",
        }
        try:
            add_felge(felge_data, price, set_count, felge_id=saved_id)
            logger.info(f"add_felge (auto from tire): id={saved_id} material={material} pcd={pcd}")
        except Exception as e:
            logger.error(f"add_felge auto error: {e}")

    # 4. Photos sheet — записуємо quick-фото
    if photo_url:
        ok = add_photo(saved_id, "quick", photo_url, index=0, public_id=photo_pid or "")
        logger.info(f"add_photo quick: ok={ok}")

    felgen_str  = _build_felgen_str(vision)
    folder_path = f"tires/{saved_id}"

    await prog.delete()
    await ctx.bot.send_message(
        chat_id=chat_id,
        text=(
            f"✅ *Товар #{saved_id} додано!*\n\n"
            f"🔹 {vision.get('marke','')} {vision.get('modell','')} {vision.get('grosse','')}\n"
            f"🔹 DOT: {vision.get('dot','—')} | {vision.get('saison','—')} | {set_count}x\n"
            f"🔹 Профіль: {vision.get('profil_mm','—')} мм\n"
            + (f"🔧 Диски: {felgen_str}\n" if felgen_str else "")
            + f"💶 {price}€\n"
            f"📁 `{folder_path}`\n\n"
            f"Що далі?"
        ),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📸 Додати фото для посту",
                                  callback_data=f"menu_addphoto")],
            [InlineKeyboardButton("📝 Створити оголошення",
                                  callback_data=f"post_id_{saved_id}")],
            [InlineKeyboardButton("🏠 Меню", callback_data="menu_back")],
        ]),
    )
    ctx.user_data.clear()


# ─── /cancel ──────────────────────────────────────────────────────────────────

async def cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if update.message:
        _track(ctx, update.message.message_id)
    await _cleanup(ctx, chat_id)
    ctx.user_data.clear()
    await _send_menu(update, ctx, "Скасовано.")
    return ConversationHandler.END


# ═══════════════════════════════════════════════════════════════════════════════
# GALLERY
# ═══════════════════════════════════════════════════════════════════════════════

@_auth
async def addphoto_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    args = getattr(ctx, "args", None) or []

    if update.callback_query:
        await update.callback_query.answer()
        m = await update.callback_query.edit_message_text(
            "Введи ID товару (напр. `0021`):", parse_mode="Markdown"
        )
        _track(ctx, m.message_id)
        return GALLERY_ID

    if args:
        return await _start_gallery(update, ctx, args[0])

    m = await update.message.reply_text("Введи ID товару (напр. `0021`):", parse_mode="Markdown")
    _track(ctx, update.message.message_id, m.message_id)
    return GALLERY_ID


async def gallery_got_id(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END
    _track(ctx, update.message.message_id)
    return await _start_gallery(update, ctx, update.message.text.strip())


async def _start_gallery(update: Update, ctx: ContextTypes.DEFAULT_TYPE, raw_id: str):
    tire_id = raw_id.strip().zfill(4)
    tire    = get_tire_by_id(tire_id)
    if not tire:
        m = await update.message.reply_text(f"❌ {tire_id} не знайдено. Введи ще або /cancel")
        _track(ctx, m.message_id)
        return GALLERY_ID

    existing = photos_gallery_count(tire_id)
    ctx.user_data.update({"gallery_id": tire_id, "gallery_new": [], "gallery_idx": existing + 1})

    m = await update.message.reply_text(
        f"📸 Надсилай фото для *{tire_id}*\n"
        f"_{tire.get('marke','')} {tire.get('modell','')} {tire.get('grosse','')}_\n"
        f"_(вже є: {existing} фото)_\n\n/done — завершити",
        parse_mode="Markdown",
    )
    _track(ctx, m.message_id)
    return GALLERY_WAIT


async def gallery_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    tire_id = ctx.user_data.get("gallery_id")
    if not tire_id:
        return ConversationHandler.END

    photo_file  = await update.message.photo[-1].get_file()
    photo_bytes = bytes(await photo_file.download_as_bytearray())
    photo_bytes = process_photo(photo_bytes)  # ресайз до 1600x1200
    _track(ctx, update.message.message_id)

    idx = ctx.user_data["gallery_idx"] + len(ctx.user_data["gallery_new"])
    url, pid = upload_gallery_photo(photo_bytes, tire_id, idx)
    ok  = add_photo(tire_id, "gallery", url, index=idx, public_id=pid)
    ctx.user_data["gallery_new"].append(url)

    m = await update.message.reply_text(f"✅ Фото {idx} збережено. Ще або /done")
    _track(ctx, m.message_id)
    return GALLERY_WAIT


async def gallery_done(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    tire_id = ctx.user_data.get("gallery_id")
    new     = ctx.user_data.get("gallery_new", [])
    chat_id = update.effective_chat.id

    # Трекаємо /done ДО cleanup, щоб він теж видалився
    _track(ctx, update.message.message_id)
    await _cleanup(ctx, chat_id)

    if not new:
        m = await ctx.bot.send_message(
            chat_id, "Жодного фото не надіслано.", reply_markup=_menu_kb()
        )
        ctx.user_data.clear()
        return ConversationHandler.END

    total = photos_gallery_count(tire_id)
    await ctx.bot.send_message(
        chat_id=chat_id,
        text=(
            f"✅ *{len(new)} фото додано* для {tire_id}\n"
            f"Всього: {total}\n\n"
            f"Готово до створення оголошення!"
        ),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📝 Створити оголошення",
                                  callback_data=f"post_id_{tire_id}")],
            [InlineKeyboardButton("🏠 Меню", callback_data="menu_back")],
        ]),
    )
    ctx.user_data.clear()
    return ConversationHandler.END


# ── Меню callback ─────────────────────────────────────────────────────────────

async def menu_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "menu_list":
        tires = get_recent_tires(10)
        if not tires:
            await query.edit_message_text("Таблиця порожня.", reply_markup=_menu_kb())
            return
        lines = ["*Останні товари:*\n"]
        for t in tires:
            raw = str(t.get("ID", "?"))
            tid = raw.zfill(4) if raw.isdigit() else raw
            lines.append(f"🔹 *{tid}* — {t.get('Marke','')} {t.get('Modell','')} "
                         f"{t.get('Größe','')} | {t.get('Preis','')}")
        lines.append("")
        await query.edit_message_text(
            "\n".join(lines),
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("◀️ Назад", callback_data="menu_back")
            ]]),
        )
    elif query.data == "menu_fitment":
        await query.edit_message_text(
            "\U0001F50D *\u041f\u0456\u0434\u0431\u0456\u0440 \u0434\u0438\u0441\u043a\u0456\u0432*\n\n"
            "\u0412\u0432\u0435\u0434\u0438 \u043f\u0430\u0440\u0430\u043c\u0435\u0442\u0440\u0438 \u0434\u0438\u0441\u043a\u0430:\n"
            "`5x112 ET40 18`\n"
            "`5x112 ET40 18 57.1`\n\n"
            "\u0410\u0431\u043e \u043f\u043e\u0432\u043d\u0438\u0439 \u0440\u044f\u0434\u043e\u043a:\n"
            "`8.5J x 18 | 5x112 | ET40`\n\n"
            "\u041d\u0430\u0434\u0456\u0448\u043b\u0438 \u0442\u0435\u043a\u0441\u0442\u043e\u043c \U0001F447",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("\u25C0\uFE0F \u041d\u0430\u0437\u0430\u0434", callback_data="menu_back"),
            ]]),
        )
        ctx.user_data["awaiting_fitment"] = True
    elif query.data == "menu_back":
        ctx.user_data.pop("awaiting_fitment", None)
        await _send_menu(update, ctx)


# ── Генерація посту через кнопку post_id_{id} ────────────────────────────────

async def post_id_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Обробляє callback post_id_0049 — генерує пост без ConversationHandler."""
    query = update.callback_query
    await query.answer()

    tire_id = query.data[8:]  # "post_id_0049" → "0049"
    await _generate_and_send_post(query.message, ctx, tire_id, edit=False)


async def _generate_and_send_post(msg, ctx, tire_id: str, edit: bool = False):
    """Спільна логіка генерації посту. Нормалізує ID до формату 0049."""
    # Нормалізуємо: "49" → "0049", "0049" → "0049"
    digits = "".join(c for c in tire_id if c.isdigit())
    tire_id = digits.zfill(4) if digits else tire_id
    tire = get_tire_with_felgen(tire_id)
    if not tire:
        await msg.reply_text(f"❌ {tire_id} не знайдено.", reply_markup=_menu_kb())
        return

    prog = await msg.reply_text("✍️ Генерую оголошення...")
    urls = get_gallery_urls(tire_id)
    if urls:
        tire["gallery_urls"] = urls
    post_text = generate_kleinanzeigen_post(tire)
    await prog.delete()

    await msg.reply_text(
        f"```\n{post_text}\n```",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 Перегенерувати", callback_data=f"post_id_{tire_id}")],
            [InlineKeyboardButton("🏠 Меню",           callback_data="menu_back")],
        ]),
    )
    mark_used_in_post(tire_id)


# ── ConversationHandler: меню → "📝 Створити оголошення" ─────────────────────

@_auth
async def post_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Запускається з меню — просить ввести ID."""
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        "📝 *Створити оголошення*\n\nВведи ID товару (напр. `0049`):",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("◀️ Скасувати", callback_data="menu_back"),
        ]]),
    )
    return POST_ID


async def post_got_id(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Отримали ID від користувача — генеруємо пост. Приймає '24', '0024', ' 24 '."""
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    raw = update.message.text.strip()
    # Витягуємо тільки цифри на випадок якщо написали "id 24" або "#24"
    digits = "".join(c for c in raw if c.isdigit())
    if not digits:
        m = await update.message.reply_text(
            "❌ Введи числовий ID, напр. `49` або `0049`", parse_mode="Markdown"
        )
        _track(ctx, update.message.message_id, m.message_id)
        return POST_ID

    tire_id = digits.zfill(4)
    _track(ctx, update.message.message_id)
    await _generate_and_send_post(update.message, ctx, tire_id)
    return ConversationHandler.END




# ── Fitment через текст з меню ────────────────────────────────────────────────

async def fitment_text_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Обробляє текстовий ввід параметрів диска після натискання 🔍 в меню."""
    if not ctx.user_data.get("awaiting_fitment"):
        return
    if update.effective_user.id != ALLOWED_USER_ID:
        return

    ctx.user_data.pop("awaiting_fitment", None)
    raw = update.message.text.strip()
    parsed = parse_wheel_string(raw)

    if not parsed or "et" not in parsed or "zoll" not in parsed:
        m = await update.message.reply_text(
            f"\u274C Не вдалось розпізнати: `{raw}`\n"
            "Спробуй: `5x112 ET40 18` або `/fitment 5x112 ET40 18`",
            parse_mode="Markdown",
            reply_markup=_menu_kb(),
        )
        return

    report = format_fitment_report(
        pcd=parsed["pcd"],
        et=parsed["et"],
        zoll=parsed["zoll"],
        dia=parsed.get("dia"),
    )
    await update.message.reply_text(
        report,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔍 Перевірити інший", callback_data="menu_fitment")],
            [InlineKeyboardButton("🏠 Меню",             callback_data="menu_back")],
        ]),
    )

# ── /fitment ─────────────────────────────────────────────────────────────────

@_auth
async def cmd_fitment(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """
    Перевірка підбору дисків.
    Використання:
      /fitment 5x112 ET40 18
      /fitment 5x112 ET40 18 57.1
      /fitment 8.5J x 18 | 5x112 | ET40
    """
    args_raw = " ".join(ctx.args) if ctx.args else ""
    if not args_raw:
        await update.message.reply_text(
            "\U0001F50D *\u041f\u0435\u0440\u0435\u0432\u0456\u0440\u043a\u0430 \u043f\u0456\u0434\u0431\u043e\u0440\u0443 \u0434\u0438\u0441\u043a\u0456\u0432*\n\n"
            "\u0412\u0438\u043a\u043e\u0440\u0438\u0441\u0442\u0430\u043d\u043d\u044f:\n"
            "`/fitment 5x112 ET40 18`\n"
            "`/fitment 5x112 ET40 18 57.1`\n\n"
            "\u0410\u0431\u043e \u043e\u0434\u0440\u0430\u0437\u0443 \u0432\u0435\u0441\u044c \u0440\u044f\u0434\u043e\u043a:\n"
            "`/fitment 8.5J x 18 | 5x112 | ET40`",
            parse_mode="Markdown",
            reply_markup=_menu_kb(),
        )
        return

    parsed = parse_wheel_string(args_raw)
    if not parsed or "et" not in parsed or "zoll" not in parsed:
        await update.message.reply_text(
            f"❌ Не вдалось розпізнати параметри: `{args_raw}`\n\n"
            "Формат: `/fitment 5x112 ET40 18`",
            parse_mode="Markdown",
        )
        return

    report = format_fitment_report(
        pcd=parsed["pcd"],
        et=parsed["et"],
        zoll=parsed["zoll"],
        dia=parsed.get("dia"),
    )
    await update.message.reply_text(
        report,
        parse_mode="Markdown",
        reply_markup=_menu_kb(),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ADD FELGE (Диск)
# ═══════════════════════════════════════════════════════════════════════════════

COMMON_PCD = ["5x112", "5x120", "5x114.3", "4x100", "5x110", "5x130", "5x108", "4x108", "5x100"]
COMMON_ET  = ["25", "30", "33", "35", "38", "40", "43", "45", "47", "50"]
COMMON_ZOLL = ["15", "16", "17", "18", "19", "20", "21"]
COMMON_DIA = ["57.1", "66.6", "72.6", "74.1", "65.1", "71.6", "63.4"]
COMMON_LOCH = ["4", "5", "6"]


def _felge_summary(d: dict) -> str:
    lines = [
        f"*Марка:* {d.get('felgen_marke', '—')}",
        f"*Модель/KBA:* {d.get('felgen_modell', '—')}",
        f"*PCD:* {d.get('pcd', '—')}",
        f"*ET:* {d.get('et', '—')}",
        f"*Zoll:* {d.get('zoll', '—')}",
        f"*DIA:* {d.get('dia', '—')}",
        f"*Lochzahl:* {d.get('lochzahl', '—')}",
        f"*Set:* {d.get('set', '—')}x",
        f"*Preis:* {d.get('preis', '—')} €",
    ]
    return "\n".join(lines)


def _quick_kb(options: list[str], prefix: str, custom_label: str = "✏️ Своє") -> InlineKeyboardMarkup:
    rows = []
    for i in range(0, len(options), 3):
        rows.append([InlineKeyboardButton(o, callback_data=f"{prefix}{o}") for o in options[i:i+3]])
    rows.append([InlineKeyboardButton(custom_label, callback_data=f"{prefix}__custom__")])
    return InlineKeyboardMarkup(rows)


@_auth
async def add_felge_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    ctx.user_data["felge"] = {}
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        "🛞 *Додати диск*\n\nВведи марку диску (напр. `Autec`, `BMW`, `AEZ`):",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("◀️ Скасувати", callback_data="menu_back"),
        ]]),
    )
    ctx.user_data["awaiting_felge_field"] = "felgen_marke"
    return FELGE_PCD



async def _felge_text_router(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Роутер текстових повідомлень в межах ADD FELGE стану FELGE_PCD."""
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END
    field = ctx.user_data.get("awaiting_felge_field")
    if field == "felgen_marke":
        return await felge_got_marke(update, ctx)
    elif field == "felgen_modell":
        return await felge_got_modell(update, ctx)
    return FELGE_PCD


async def felge_got_marke(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END
    if not ctx.user_data.get("awaiting_felge_field") == "felgen_marke":
        return FELGE_PCD
    val = update.message.text.strip()
    _track(ctx, update.message.message_id)
    ctx.user_data["felge"]["felgen_marke"] = val
    ctx.user_data["awaiting_felge_field"] = None

    m = await update.message.reply_text(
        "Введи KBA номер або модель (напр. `KBA 52878`, або `-` якщо невідомо):",
        parse_mode="Markdown",
    )
    _track(ctx, m.message_id)
    ctx.user_data["awaiting_felge_field"] = "felgen_modell"
    return FELGE_PCD


async def felge_got_modell(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END
    if not ctx.user_data.get("awaiting_felge_field") == "felgen_modell":
        return FELGE_PCD
    val = update.message.text.strip()
    if val == "-":
        val = ""
    _track(ctx, update.message.message_id)
    ctx.user_data["felge"]["felgen_modell"] = val
    ctx.user_data["awaiting_felge_field"] = None

    m = await update.message.reply_text(
        "Обери PCD (Lochkreis):",
        reply_markup=_quick_kb(COMMON_PCD, "fpcd_"),
    )
    _track(ctx, m.message_id)
    return FELGE_PCD


async def felge_pcd_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    val = query.data[5:]  # "fpcd_5x112" -> "5x112"
    if val == "__custom__":
        await query.edit_message_text("Введи PCD вручну (напр. `5x112`):", parse_mode="Markdown")
        ctx.user_data["awaiting_felge_field"] = "pcd_custom"
        return FELGE_ET
    ctx.user_data["felge"]["pcd"] = val
    await query.edit_message_text(
        f"PCD: *{val}*\n\nОбери ET (Einpresstiefe):",
        parse_mode="Markdown",
        reply_markup=_quick_kb(COMMON_ET, "fet_"),
    )
    return FELGE_ET


async def felge_et_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    val = query.data[4:]  # "fet_35" -> "35"
    if val == "__custom__":
        await query.edit_message_text("Введи ET вручну (напр. `40`):", parse_mode="Markdown")
        ctx.user_data["awaiting_felge_field"] = "et_custom"
        return FELGE_ZOLL
    ctx.user_data["felge"]["et"] = f"ET{val}"
    await query.edit_message_text(
        f"ET: *{val}*\n\nОбери розмір (Zoll):",
        parse_mode="Markdown",
        reply_markup=_quick_kb(COMMON_ZOLL, "fzoll_"),
    )
    return FELGE_ZOLL


async def felge_zoll_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    val = query.data[6:]  # "fzoll_18" -> "18"
    if val == "__custom__":
        await query.edit_message_text("Введи Zoll вручну (напр. `18`):", parse_mode="Markdown")
        ctx.user_data["awaiting_felge_field"] = "zoll_custom"
        return FELGE_DIA
    ctx.user_data["felge"]["zoll"] = val
    await query.edit_message_text(
        f"Zoll: *{val}*\n\nОбери DIA (Nabenbohrung):",
        parse_mode="Markdown",
        reply_markup=_quick_kb(COMMON_DIA, "fdia_"),
    )
    return FELGE_DIA


async def felge_dia_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    val = query.data[5:]  # "fdia_57.1" -> "57.1"
    if val == "__custom__":
        await query.edit_message_text("Введи DIA вручну (напр. `57.1`):", parse_mode="Markdown")
        ctx.user_data["awaiting_felge_field"] = "dia_custom"
        return FELGE_LOCH
    ctx.user_data["felge"]["dia"] = val
    await query.edit_message_text(
        f"DIA: *{val}*\n\nКількість отворів (Lochzahl):",
        parse_mode="Markdown",
        reply_markup=_quick_kb(COMMON_LOCH, "floch_"),
    )
    return FELGE_LOCH


async def felge_loch_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    val = query.data[6:]  # "floch_5" -> "5"
    if val == "__custom__":
        await query.edit_message_text("Введи кількість отворів:", parse_mode="Markdown")
        ctx.user_data["awaiting_felge_field"] = "loch_custom"
        return FELGE_PRICE
    ctx.user_data["felge"]["lochzahl"] = val
    m_text = f"Lochzahl: *{val}*\n\n💶 Введи ціну (тільки число, напр. `300`):"
    await query.edit_message_text(m_text, parse_mode="Markdown")
    return FELGE_PRICE


async def felge_custom_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Обробляє довільний текстовий ввід для будь-якого поля диска."""
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END
    field = ctx.user_data.get("awaiting_felge_field", "")
    val = update.message.text.strip()
    _track(ctx, update.message.message_id)

    next_state = FELGE_PRICE

    if field == "pcd_custom":
        ctx.user_data["felge"]["pcd"] = val
        m = await update.message.reply_text(
            f"PCD: *{val}*\n\nОбери ET:", parse_mode="Markdown",
            reply_markup=_quick_kb(COMMON_ET, "fet_"),
        )
        _track(ctx, m.message_id)
        return FELGE_ET

    elif field == "et_custom":
        ctx.user_data["felge"]["et"] = f"ET{val}"
        m = await update.message.reply_text(
            f"ET: *{val}*\n\nОбери Zoll:", parse_mode="Markdown",
            reply_markup=_quick_kb(COMMON_ZOLL, "fzoll_"),
        )
        _track(ctx, m.message_id)
        return FELGE_ZOLL

    elif field == "zoll_custom":
        ctx.user_data["felge"]["zoll"] = val
        m = await update.message.reply_text(
            f"Zoll: *{val}*\n\nОбери DIA:", parse_mode="Markdown",
            reply_markup=_quick_kb(COMMON_DIA, "fdia_"),
        )
        _track(ctx, m.message_id)
        return FELGE_DIA

    elif field == "dia_custom":
        ctx.user_data["felge"]["dia"] = val
        m = await update.message.reply_text(
            f"DIA: *{val}*\n\nКількість отворів:", parse_mode="Markdown",
            reply_markup=_quick_kb(COMMON_LOCH, "floch_"),
        )
        _track(ctx, m.message_id)
        return FELGE_LOCH

    elif field == "loch_custom":
        ctx.user_data["felge"]["lochzahl"] = val
        m = await update.message.reply_text("💶 Введи ціну:", parse_mode="Markdown")
        _track(ctx, m.message_id)
        return FELGE_PRICE

    ctx.user_data.pop("awaiting_felge_field", None)
    return next_state


async def felge_price(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END
    price = update.message.text.strip().replace("€", "").strip()
    _track(ctx, update.message.message_id)
    if not price.replace(".", "").isdigit():
        m = await update.message.reply_text("Введи тільки число, напр. `300`", parse_mode="Markdown")
        _track(ctx, m.message_id)
        return FELGE_PRICE
    ctx.user_data["felge"]["preis"] = price
    m = await update.message.reply_text(
        "Кількість дисків у комплекті?",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("1", callback_data="fset_1"),
            InlineKeyboardButton("2", callback_data="fset_2"),
            InlineKeyboardButton("4", callback_data="fset_4"),
            InlineKeyboardButton("✏️ Інше", callback_data="fset_custom"),
        ]]),
    )
    _track(ctx, m.message_id)
    return FELGE_SET


async def felge_set_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "fset_custom":
        await query.edit_message_text("Введи кількість дисків:")
        return FELGE_SET
    count = query.data[5:]  # "fset_4" -> "4"
    ctx.user_data["felge"]["set"] = count
    await _show_felge_confirm(query.message, ctx)
    return FELGE_CONFIRM


async def felge_set_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END
    _track(ctx, update.message.message_id)
    ctx.user_data["felge"]["set"] = update.message.text.strip()
    m = await update.message.reply_text("✅ OK")
    _track(ctx, m.message_id)
    await _show_felge_confirm(update.message, ctx)
    return FELGE_CONFIRM


async def _show_felge_confirm(msg, ctx: ContextTypes.DEFAULT_TYPE):
    d = ctx.user_data.get("felge", {})
    text = f"Перевір дані:\n\n{_felge_summary(d)}\n\n_Все вірно?_"
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Зберегти",    callback_data="fconfirm_ok"),
        InlineKeyboardButton("✏️ Виправити",  callback_data="fconfirm_edit"),
    ]])
    await msg.reply_text(text, parse_mode="Markdown", reply_markup=kb)


async def felge_confirm_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "fconfirm_edit":
        await query.edit_message_text(
            "Що виправити?",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("Марка",   callback_data="fedit_felgen_marke"),
                 InlineKeyboardButton("KBA",     callback_data="fedit_felgen_modell")],
                [InlineKeyboardButton("PCD",     callback_data="fedit_pcd"),
                 InlineKeyboardButton("ET",      callback_data="fedit_et")],
                [InlineKeyboardButton("Zoll",    callback_data="fedit_zoll"),
                 InlineKeyboardButton("DIA",     callback_data="fedit_dia")],
                [InlineKeyboardButton("Lochzahl",callback_data="fedit_lochzahl"),
                 InlineKeyboardButton("Preis",   callback_data="fedit_preis")],
            ]),
        )
        return FELGE_CONFIRM

    # fconfirm_ok — зберігаємо
    d       = ctx.user_data["felge"]
    price   = d.get("preis", "0")
    set_cnt = d.get("set", "4")
    chat_id = query.message.chat_id

    prog = await ctx.bot.send_message(chat_id, "⏳ Зберігаю диск...")
    sheet    = _get_felgen_sheet()
    felge_id = get_next_felge_id(sheet)
    saved_id = add_felge(d, price, set_cnt, felge_id)
    await prog.delete()

    pcd  = d.get("pcd", "")
    et   = d.get("et", "")
    zoll = d.get("zoll", "")

    await ctx.bot.send_message(
        chat_id=chat_id,
        text=(
            f"✅ *Диск #{saved_id} додано!*\n\n"
            f"🛞 {d.get('felgen_marke','')} {d.get('felgen_modell','')}\n"
            f"🔹 {zoll} Zoll | {pcd} | {et}\n"
            f"🔹 DIA: {d.get('dia','')} | {d.get('lochzahl','')}x\n"
            f"💶 {price} €\n\n"
            f"Що далі?"
        ),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📸 Додати фото",         callback_data="menu_addphoto")],
            [InlineKeyboardButton("📝 Створити оголошення", callback_data=f"post_id_{saved_id}")],
            [InlineKeyboardButton("🏠 Меню",                callback_data="menu_back")],
        ]),
    )
    ctx.user_data.clear()
    return ConversationHandler.END


async def felge_edit_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    field = query.data[6:]  # "fedit_pcd" -> "pcd"
    labels = {
        "felgen_marke": "Марка", "felgen_modell": "KBA/Модель",
        "pcd": "PCD", "et": "ET (напр. 40)",
        "zoll": "Zoll", "dia": "DIA",
        "lochzahl": "Lochzahl", "preis": "Preis",
    }
    current = ctx.user_data.get("felge", {}).get(field, "—")
    await query.edit_message_text(
        f"*{labels.get(field, field)}* (зараз: `{current}`)\n\nВведи нове значення:",
        parse_mode="Markdown",
    )
    ctx.user_data["awaiting_felge_edit"] = field
    return FELGE_CONFIRM


async def felge_edit_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END
    field = ctx.user_data.pop("awaiting_felge_edit", None)
    if not field:
        return FELGE_CONFIRM
    val = update.message.text.strip()
    _track(ctx, update.message.message_id)
    if field == "et" and not val.upper().startswith("ET"):
        val = f"ET{val}"
    ctx.user_data.setdefault("felge", {})[field] = val
    m = await update.message.reply_text("✅ Збережено")
    _track(ctx, m.message_id)
    await _show_felge_confirm(update.message, ctx)
    return FELGE_CONFIRM

# ═══════════════════════════════════════════════════════════════════════════════
# CROP / PROCESS PHOTO
# ═══════════════════════════════════════════════════════════════════════════════

@_auth
async def cropphoto_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Запускає режим обробки фото: ресайз до 1600x1200 і повернення назад."""
    ctx.user_data.clear()
    if update.callback_query:
        await update.callback_query.answer()
        m = await update.callback_query.edit_message_text(
            "🖼 *Обробка фото*\n\n"
            "Надішли фото або файл (HEIC, JPG, PNG).\n"
            "Бот змінить розмір до *1600×1200* і поверне як файл.\n\n"
            "_/cancel — меню_",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("◀️ Скасувати", callback_data="menu_back"),
            ]]),
        )
        _track(ctx, m.message_id)
    else:
        m = await update.message.reply_text(
            "🖼 *Обробка фото*\n\n"
            "Надішли фото або файл (HEIC, JPG, PNG).\n"
            "Бот змінить розмір до *1600×1200* і поверне як файл.\n\n"
            "_/cancel — меню_",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("◀️ Скасувати", callback_data="menu_back"),
            ]]),
        )
        _track(ctx, update.message.message_id, m.message_id)
    return CROP_WAIT


async def cropphoto_got_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Отримує фото або файл (HEIC/PNG/JPG), обробляє і повертає користувачу."""
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    chat_id = update.effective_chat.id
    _track(ctx, update.message.message_id)

    # Визначаємо джерело: файл або стиснене фото
    if update.message.document:
        doc = update.message.document
        mime = doc.mime_type or ""
        allowed = ("image/jpeg", "image/png", "image/heic", "image/heif", "image/webp")
        if not any(mime.startswith(m) for m in allowed):
            m = await ctx.bot.send_message(
                chat_id,
                "⚠️ Підтримуються тільки зображення (JPG, PNG, HEIC, WEBP).\nНадішли ще раз.",
            )
            _track(ctx, m.message_id)
            return CROP_WAIT
        tg_file  = await doc.get_file()
        filename = doc.file_name or "photo.jpg"
    else:
        tg_file  = await update.message.photo[-1].get_file()
        filename = "photo.jpg"

    photo_bytes = bytes(await tg_file.download_as_bytearray())

    # Обробляємо через image_processor
    processed = process_photo(photo_bytes)

    # Відправляємо назад як документ (без стиснення Telegram)
    processed_io = io.BytesIO(processed)
    base_name = filename.rsplit(".", 1)[0]
    processed_io.name = f"{base_name}_1600x1200.jpg"

    await ctx.bot.send_document(
        chat_id=chat_id,
        document=processed_io,
        caption="✅ Готово! 1600×1200px, JPEG",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🏠 Меню", callback_data="menu_back"),
        ]]),
    )
    return CROP_WAIT  # залишаємось в стані — можна надсилати ще фото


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
                CallbackQueryHandler(photos_done_cb, pattern="^photos_done$"),
            ],
            ADD_CONFIRM: [
                CallbackQueryHandler(confirm_cb, pattern="^confirm_"),
            ],
            ADD_FELGEN: [
                CallbackQueryHandler(felgen_cb, pattern="^felgen_"),
            ],
            ADD_FELGEN_VALUE: [
                CallbackQueryHandler(felgen_value_cb, pattern="^fg_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, felgen_text),
            ],
            ADD_EDIT_FIELD: [
                CallbackQueryHandler(edit_field_cb, pattern="^field_"),
            ],
            ADD_EDIT_SIZE_R: [
                CallbackQueryHandler(edit_size_r_cb, pattern="^r_"),
            ],
            ADD_EDIT_SIZE_WH: [
                CallbackQueryHandler(edit_size_wh_cb, pattern="^wh_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, edit_text_value),
            ],
            ADD_EDIT_VALUE: [
                CallbackQueryHandler(edit_value_cb, pattern="^val_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, edit_text_value),
            ],
            ADD_PRICE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_price),
            ],
            ADD_SET: [
                CallbackQueryHandler(set_cb, pattern="^set_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, set_text),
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
                MessageHandler(filters.PHOTO, gallery_photo),
                CommandHandler("done", gallery_done),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        name="add_gallery",
        per_message=False,
    )

    felge_conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(add_felge_start, pattern="^menu_add_felge$"),
        ],
        states={
            FELGE_PCD: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, _felge_text_router),
                CallbackQueryHandler(felge_pcd_cb, pattern="^fpcd_"),
            ],
            FELGE_ET: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, felge_custom_text),
                CallbackQueryHandler(felge_et_cb,  pattern="^fet_"),
            ],
            FELGE_ZOLL: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, felge_custom_text),
                CallbackQueryHandler(felge_zoll_cb, pattern="^fzoll_"),
            ],
            FELGE_DIA: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, felge_custom_text),
                CallbackQueryHandler(felge_dia_cb, pattern="^fdia_"),
            ],
            FELGE_LOCH: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, felge_custom_text),
                CallbackQueryHandler(felge_loch_cb, pattern="^floch_"),
            ],
            FELGE_PRICE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, felge_price),
            ],
            FELGE_SET: [
                CallbackQueryHandler(felge_set_cb,  pattern="^fset_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, felge_set_text),
            ],
            FELGE_CONFIRM: [
                CallbackQueryHandler(felge_confirm_cb, pattern="^fconfirm_"),
                CallbackQueryHandler(felge_edit_cb,    pattern="^fedit_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, felge_edit_text),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        name="add_felge_conv",
        per_message=False,
    )

    post_conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(post_start, pattern="^menu_post$"),
        ],
        states={
            POST_ID: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, post_got_id),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        name="post_conv",
        per_message=False,
    )

    crop_conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(cropphoto_start, pattern="^menu_cropphoto$"),
        ],
        states={
            CROP_WAIT: [
                MessageHandler(filters.PHOTO, cropphoto_got_photo),
                MessageHandler(filters.Document.IMAGE, cropphoto_got_photo),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        name="crop_conv",
        per_message=False,
    )

    app.add_handler(CommandHandler("start",   cmd_start))
    app.add_handler(CommandHandler("fitment", cmd_fitment))
    app.add_handler(CommandHandler("list",  cmd_list))
    app.add_handler(CommandHandler("info",  cmd_info))
    app.add_handler(CommandHandler("post",  cmd_post))
    # Кнопка "📝 Створити оголошення" з будь-якого повідомлення (post_id_XXXX)
    app.add_handler(CallbackQueryHandler(post_id_cb,  pattern=r"^post_id_\d+$"))
    app.add_handler(CallbackQueryHandler(menu_cb, pattern="^menu_(list|back)$"))
    # Глобальний текстовий обробник для підбору дисків (з меню)
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND & filters.User(ALLOWED_USER_ID),
        fitment_text_handler,
    ), group=1)
    app.add_handler(add_conv)
    app.add_handler(gallery_conv)
    app.add_handler(felge_conv)
    app.add_handler(post_conv)
    app.add_handler(crop_conv)

    logger.info("✅ CarWheel Bot started")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
