from __future__ import annotations
import logging
import os
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ConversationHandler,
    ContextTypes,
    filters,
)
from telegram.error import BadRequest as TgBadRequest, NetworkError, TimedOut
from config import TELEGRAM_BOT_TOKEN, ALLOWED_USER_ID
from vision import analyze_tire_photo, format_tire_summary
from cloudinary_handler import upload_quick_photo, upload_gallery_photo
from sheets import add_tire, get_tire_by_id, get_recent_tires, search_tires
from photos_sheet import (
    add_photo,
    get_quick_url,
    get_gallery_urls,
    get_gallery_count as photos_gallery_count,
    mark_used_in_post,
)
from post_generator import generate_kleinanzeigen_post
from image_processor import process_photo_from_url
from wheel_database import search_by_car, format_car_search_report, parse_wheel_string, format_fitment_report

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
    ADD_PHOTO,
    ADD_CONFIRM,
    ADD_EDIT_FIELD,
    ADD_EDIT_VALUE,
    ADD_PRICE,
    ADD_SET,
    GALLERY_ID,
    GALLERY_WAIT,
) = range(8)

# ── Підказки для полів редагування ───────────────────────────────────────────
FIELD_HINTS = {
    "marke":     ["Continental", "Michelin", "Pirelli", "Nokian", "Goodyear", "Bridgestone", "Dunlop"],
    "modell":    [],
    "grosse":    [],
    "dot":       [],
    "saison":    ["Sommer", "Winter", "Ganzjahres"],
    "profil_mm": ["4", "5", "6", "7", "8", "9", "10"],
    "belastung": ["91", "94", "96", "98", "100", "102", "104", "106"],
    "geschw":    ["H", "T", "V", "W", "Y"],
}

FIELD_LABELS = {
    "marke":     "Марка",
    "modell":    "Модель",
    "grosse":    "Розмір",
    "dot":       "DOT",
    "saison":    "Сезон",
    "profil_mm": "Профіль (мм)",
    "belastung": "Belastungsindex",
    "geschw":    "Geschw.index",
}


# ── Головне меню ──────────────────────────────────────────────────────────────
def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Додати шину",    callback_data="menu_add")],
        [InlineKeyboardButton("📸 Додати фото",    callback_data="menu_addphoto")],
        [InlineKeyboardButton("📋 Список товарів", callback_data="menu_list")],
        [InlineKeyboardButton("🔍 Пошук шин",      callback_data="menu_find")],
        [InlineKeyboardButton("🚗 Пошук по авто",  callback_data="menu_car")],
        [InlineKeyboardButton("🔩 Перевірка диска", callback_data="menu_fitment")],
    ])


async def _safe_edit(query, text: str, **kw):
    """edit_message_text що мовчки ігнорує 'Message is not modified'."""
    try:
        await query.edit_message_text(text, **kw)
    except TgBadRequest as e:
        if "not modified" not in str(e).lower():
            raise


async def show_main_menu(update: Update, text: str = "🚗 *CarWheel Bot*\nОберіть дію:") -> None:
    if update.callback_query:
        await _safe_edit(update.callback_query, text, parse_mode="Markdown", reply_markup=main_menu_keyboard())
    else:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=main_menu_keyboard())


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


# ── Callback: меню (список / back / find) ─────────────────────────────────────
async def menu_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if update.effective_user.id != ALLOWED_USER_ID:
        return

    if query.data == "menu_back":
        await show_main_menu(update)
        return

    if query.data == "menu_list":
        tires = get_recent_tires(10)
        if not tires:
            await _safe_edit(query, "Таблиця порожня.", reply_markup=main_menu_keyboard())
            return
        lines = ["*Останні товари:*\n"]
        for t in tires:
            lines.append(
                f"🔹 *{t.get('ID','?')}* — {t.get('Marke','')} {t.get('Modell','')} "
                f"{t.get('Größe','')} | {t.get('Preis','')} | {t.get('Status','')}"
            )
        await _safe_edit(
            query,
            "\n".join(lines),
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("◀️ Меню", callback_data="menu_back")
            ]]),
        )

    elif query.data == "menu_car":
        ctx.user_data["awaiting_car"] = True
        await _safe_edit(
            query,
            "🚗 *Пошук по авто*\n\n"
            "Введи назву авто:\n"
            "`Golf 7`, `BMW 3er E46`, `Audi A4 B8`\n"
            "`Octavia III`, `Mercedes C-Klasse W205`",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Меню", callback_data="menu_back")]]),
        )

    elif query.data == "menu_fitment":
        ctx.user_data["awaiting_fitment"] = True
        await _safe_edit(
            query,
            "🔩 *Перевірка диска*\n\n"
            "Введи параметри диска:\n"
            "`5x112 ET40 R18`\n"
            "`5x112 ET35 R19 57.1`\n\n"
            "_PCD · ET · Zoll · (DIA — необов'язково)_",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Меню", callback_data="menu_back")]]),
        )

    elif query.data == "menu_find":
        ctx.user_data["awaiting_find"] = True
        await _safe_edit(
            query,
            "🔍 Введи запит:\n`225/45 R17`, `Michelin зима`, `17 літо`",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("◀️ Меню", callback_data="menu_back"),
            ]]),
        )


# ── /car та /fitment ─────────────────────────────────────────────────────────

@auth
async def cmd_car(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = " ".join(ctx.args) if ctx.args else ""
    if not query:
        await update.message.reply_text(
            "🚗 *Пошук по авто*\n\n"
            "Використання:\n"
            "`/car Golf 7`\n"
            "`/car BMW 3er E46`\n"
            "`/car Audi A4 B8`",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard(),
        )
        return
    found = search_by_car(query)
    text  = format_car_search_report(query, found)
    await update.message.reply_text(
        text,
        parse_mode="Markdown",
        disable_web_page_preview=True,
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🚗 Шукати ще", callback_data="menu_car"),
            InlineKeyboardButton("◀️ Меню",      callback_data="menu_back"),
        ]]),
    )


@auth
async def cmd_fitment(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    raw = " ".join(ctx.args) if ctx.args else ""
    if not raw:
        await update.message.reply_text(
            "🔩 *Перевірка диска*\n\n"
            "Використання:\n"
            "`/fitment 5x112 ET40 R18`\n"
            "`/fitment 5x112 ET35 19 57.1`",
            parse_mode="Markdown",
        )
        return
    await _do_fitment(update.message, raw)


async def _do_fitment(msg, raw: str):
    parsed = parse_wheel_string(raw)
    if not parsed:
        await msg.reply_text(
            "❌ Не вдалось розпізнати параметри.\n"
            "Формат: `5x112 ET40 R18` або `5x112 ET35 19 57.1`",
            parse_mode="Markdown",
        )
        return
    text = format_fitment_report(
        pcd=parsed["pcd"],
        et=parsed["et"],
        zoll=parsed.get("zoll", 17),
        dia=parsed.get("dia"),
    )
    await msg.reply_text(
        text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔩 Ще раз",  callback_data="menu_fitment"),
            InlineKeyboardButton("◀️ Меню",    callback_data="menu_back"),
        ]]),
    )


# ── /find ─────────────────────────────────────────────────────────────────────
@auth
async def cmd_find(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = " ".join(ctx.args) if ctx.args else ""
    if not query:
        await update.message.reply_text(
            "🔍 *Пошук шин*\n\n"
            "Використання:\n"
            "`/find 225/45 R17`\n"
            "`/find Michelin зима`\n"
            "`/find 17 літо`",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard(),
        )
        return
    await _do_find(update.message, query)


async def _do_find(msg, query: str):
    results = search_tires(query)
    if not results:
        await msg.reply_text(
            f"❌ *Не знайдено:* `{query}`\n\nСпробуй інший запит.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🔍 Шукати ще", callback_data="menu_find"),
                InlineKeyboardButton("◀️ Меню",      callback_data="menu_back"),
            ]]),
        )
        return

    saison_emoji = {"Sommer": "☀️", "Winter": "❄️", "Ganzjahres": "🌦"}
    lines = [f"🔍 *Знайдено {len(results)} шт. для* `{query}`:\n"]
    for t in results:
        set_info = f" | {t['set']}x" if t.get("set") else ""
        profil   = f" | {t['profil_mm']}мм" if t.get("profil_mm") else ""
        emoji    = saison_emoji.get(t["saison"], "")
        lines.append(
            f"*#{t['id']}* — {t['marke']} {t['modell']}\n"
            f"  {t['grosse']} {emoji}{profil}{set_info} | 💶 {t['preis']}"
        )

    await msg.reply_text(
        "\n".join(lines),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔍 Шукати ще", callback_data="menu_find"),
            InlineKeyboardButton("◀️ Меню",      callback_data="menu_back"),
        ]]),
    )


# ── Текстовий хендлер (пошук шин / авто / диска) ────────────────────────────
async def find_text_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user.id != ALLOWED_USER_ID:
        return

    text = update.message.text.strip()

    if ctx.user_data.pop("awaiting_find", False):
        await _do_find(update.message, text)
        return

    if ctx.user_data.pop("awaiting_car", False):
        found = search_by_car(text)
        reply = format_car_search_report(text, found)
        await update.message.reply_text(
            reply,
            parse_mode="Markdown",
            disable_web_page_preview=True,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🚗 Шукати ще", callback_data="menu_car"),
                InlineKeyboardButton("◀️ Меню",      callback_data="menu_back"),
            ]]),
        )
        return

    if ctx.user_data.pop("awaiting_fitment", False):
        await _do_fitment(update.message, text)
        return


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
    text = (
        f"*ID {tire['id']}* — {tire['status']}\n"
        f"🔹 {tire['marke']} {tire['modell']} {tire['grosse']}\n"
        f"🔹 DOT: {tire['dot']} | {tire['saison']} | {tire['set']}x\n"
        f"🔹 Профіль: {tire['profil_mm']} мм | LI: {tire['belastung']} | SI: {tire['geschw']}\n"
        f"🔹 Стан: {tire['comment']}\n"
        f"🔹 Ціна: {tire['preis']}\n"
        f"📸 Галерея: {gallery_cnt} фото\n"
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


# ── /process ─────────────────────────────────────────────────────────────────
@auth
async def cmd_process(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    args = ctx.args
    if not args:
        await update.message.reply_text("Використання: /process 0021")
        return

    tire_id = args[0].strip().zfill(4)
    urls    = get_gallery_urls(tire_id)
    if not urls:
        await update.message.reply_text(
            f"❌ Немає gallery-фото для ID {tire_id}.\n"
            f"Спочатку додай: /addphoto {tire_id}"
        )
        return

    await update.message.reply_text(
        f"⚙️ Обробляю {len(urls)} фото для ID {tire_id}...\n"
        f"_(crop 4:3 → 1600×1200)_",
        parse_mode="Markdown",
    )

    ok = 0
    for i, url in enumerate(urls, start=1):
        processed = process_photo_from_url(url)
        if not processed:
            await update.message.reply_text(f"⚠️ Фото {i} — не вдалось обробити, пропускаю.")
            continue

        await update.message.reply_document(
            document=processed,
            filename=f"{tire_id}_photo_{i}.jpg",
            caption=f"📸 {tire_id} — фото {i}/{len(urls)} | 1600×1200",
        )
        ok += 1

    await update.message.reply_text(
        f"✅ Готово: {ok}/{len(urls)} фото оброблено.\n"
        f"Збережи і завантажуй на Kleinanzeigen.",
        reply_markup=main_menu_keyboard(),
    )


# ── /add CONVERSATION ─────────────────────────────────────────────────────────

@auth
async def add_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    text = (
        "📸 Надішли фото шини.\n"
        "Gemini Vision розпізнає дані автоматично.\n\n"
        "_/cancel — повернутись у меню_"
    )
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, parse_mode="Markdown")
    return ADD_PHOTO


async def add_got_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ALLOWED_USER_ID:
        return ConversationHandler.END

    await update.message.reply_text("🔍 Аналізую фото...")
    photo_file  = await update.message.photo[-1].get_file()
    photo_bytes = bytes(await photo_file.download_as_bytearray())
    ctx.user_data["photo_bytes"] = photo_bytes

    data = await analyze_tire_photo(photo_bytes)
    ctx.user_data["vision"] = data or {}

    if not data:
        await update.message.reply_text(
            "😕 Не вдалось розпізнати. Надішли інше фото або /cancel"
        )
        return ADD_PHOTO

    summary  = format_tire_summary(data)
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Вірно",      callback_data="confirm_ok"),
        InlineKeyboardButton("✏️ Виправити", callback_data="confirm_edit"),
    ]])
    await update.message.reply_text(
        f"Знайдено:\n\n{summary}\n\n_Дані вірні?_",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )
    return ADD_CONFIRM


async def add_confirm_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "confirm_ok":
        await query.edit_message_text(
            "💶 Введи ціну (тільки число, наприклад: `140`)",
            parse_mode="Markdown",
        )
        return ADD_PRICE

    labels = list(FIELD_LABELS.values())
    rows   = [labels[i:i+2] for i in range(0, len(labels), 2)]
    await query.message.reply_text(
        "Яке поле виправити?",
        reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
    )
    return ADD_EDIT_FIELD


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
    label   = FIELD_LABELS[field]
    hints   = FIELD_HINTS.get(field, [])
    current = ctx.user_data.get("vision", {}).get(field) or "—"

    if hints:
        rows = [hints[i:i+4] for i in range(0, len(hints), 4)]
        rows.append(["✏️ Ввести своє"])
        await update.message.reply_text(
            f"*{label}*\nЗараз: `{current}`\n\nОбери або введи своє:",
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

    _apply_edit(value, ctx)
    await _show_updated_summary(update, ctx)
    return ADD_CONFIRM


def _apply_edit(value: str, ctx: ContextTypes.DEFAULT_TYPE):
    field = ctx.user_data.get("edit_field")
    if field:
        ctx.user_data.setdefault("vision", {})[field] = value
        logger.info(f"Edited '{field}' → '{value}'")


async def _show_updated_summary(source, ctx: ContextTypes.DEFAULT_TYPE):
    data     = ctx.user_data.get("vision", {})
    summary  = format_tire_summary(data)
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Вірно",         callback_data="confirm_ok"),
        InlineKeyboardButton("✏️ Виправити ще", callback_data="confirm_edit"),
    ]])
    text = f"Оновлено:\n\n{summary}\n\n_Дані вірні?_"
    if hasattr(source, "edit_message_text"):
        await source.edit_message_text(text, parse_mode="Markdown", reply_markup=keyboard)
    else:
        await source.message.reply_text(text, parse_mode="Markdown", reply_markup=keyboard)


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
    photo_b = ctx.user_data["photo_bytes"]

    if hasattr(source, "edit_message_text"):
        await source.edit_message_text("⏳ Зберігаю...")
        chat_id = source.message.chat_id
        bot     = source.get_bot()
    else:
        await source.message.reply_text("⏳ Зберігаю...", reply_markup=ReplyKeyboardRemove())
        chat_id = source.message.chat_id
        bot     = source.message.get_bot()

    from sheets import _get_sheet, get_next_id
    sheet     = _get_sheet()
    tire_id   = get_next_id(sheet)
    photo_url = upload_quick_photo(photo_b, tire_id)
    saved_id  = add_tire(vision, price, set_count, tire_id=tire_id)
    add_photo(saved_id, "quick", photo_url, index=0)

    await bot.send_message(
        chat_id=chat_id,
        text=(
            f"✅ *Товар #{saved_id} додано!*\n\n"
            f"🔹 {vision.get('marke','')} {vision.get('modell','')} {vision.get('grosse','')}\n"
            f"🔹 Ціна: {price}€ | {set_count}x\n"
            f"📸 Швидке фото збережено\n\n"
            f"Додати гарні фото: /addphoto {saved_id}"
        ),
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard(),
    )
    ctx.user_data.clear()


# ── /cancel → меню ────────────────────────────────────────────────────────────
async def cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    await show_main_menu(update, "Скасовано. Оберіть дію:")
    return ConversationHandler.END


# ── /addphoto CONVERSATION ────────────────────────────────────────────────────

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

    await update.message.reply_text(f"✅ Фото {idx} збережено. Надішли ще або /done")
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
            ADD_PHOTO:      [MessageHandler(filters.PHOTO, add_got_photo)],
            ADD_CONFIRM:    [CallbackQueryHandler(add_confirm_callback, pattern="^confirm_")],
            ADD_EDIT_FIELD: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_edit_field_text)],
            ADD_EDIT_VALUE: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_edit_value_text)],
            ADD_PRICE:      [MessageHandler(filters.TEXT & ~filters.COMMAND, add_price)],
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

    # Загальні callback меню
    app.add_handler(CallbackQueryHandler(
        menu_callback, pattern="^menu_(list|back|find|car|fitment)$"
    ))

    app.add_handler(CommandHandler("start",  cmd_start))
    app.add_handler(CommandHandler("list",   cmd_list))
    app.add_handler(CommandHandler("info",   cmd_info))
    app.add_handler(CommandHandler("post",   cmd_post))
    app.add_handler(CommandHandler("find",    cmd_find))
    app.add_handler(CommandHandler("car",     cmd_car))
    app.add_handler(CommandHandler("fitment", cmd_fitment))
    app.add_error_handler(error_handler)
    app.add_handler(add_conv)
    app.add_handler(gallery_conv)
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & filters.User(ALLOWED_USER_ID),
            find_text_handler,
        ),
        group=2,
    )

    logger.info("✅ CarWheel Bot started")
    app.run_polling(
        drop_pending_updates=True,
        allowed_updates=Update.ALL_TYPES,
    )


async def error_handler(update: object, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    err = ctx.error
    if isinstance(err, (NetworkError, TimedOut)):
        logger.warning(f"Мережева помилка (ігнорується): {err}")
        return
    logger.error("Необроблена помилка:", exc_info=err)


if __name__ == "__main__":
    main()
