# PROJECT CONTEXT — carwheel-bot


## app/bot.py
```python
from __future__ import annotations

import asyncio
import logging
import os
import re
from io import BytesIO

import httpx

from telegram import (
    Bot,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaDocument,
    InputMediaPhoto,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.error import BadRequest as TgBadRequest, NetworkError, TimedOut
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from cloudinary_handler import upload_gallery_photo, upload_quick_photo, get_only_gallery_urls, get_folder_photo_index
from config import ALLOWED_USER_IDS, BOT_USERNAME, TELEGRAM_BOT_TOKEN
from image_processor import (
    process_photo_bytes,
    process_photo_from_url,
    prepare_for_vision,
    prepare_for_cloudinary,
    prepare_for_gallery,
)
from photos_sheet import (
    add_photo,
    get_gallery_count as photos_gallery_count,
    get_gallery_urls,
    get_quick_url,
    mark_used_in_post,
)
from post_generator import generate_kleinanzeigen_post
from sheets import add_tire, add_felgen, get_recent_tires, get_tire_by_id, get_felgen_by_id, search_tires, join_grosse, get_all_ids
from sheets import _get_sheet, get_next_id, update_tire_fields
from sticker_generator import StickerConfig, StickerGenerator
from sticker_generator import Tire as StickerTire
from valuation import value_item_async, format_valuation_summary
from vision import analyze_tire_photo, format_tire_summary, format_disk_summary, format_komplett_summary
from wheel_database import (
    format_car_search_report,
    format_fitment_report,
    parse_wheel_string,
    search_by_car,
)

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

# ── Глобальні об'єкти ────────────────────────────────────────────────────────

_sticker_gen = StickerGenerator(StickerConfig(bot_username=BOT_USERNAME))

# ── Стани розмов ─────────────────────────────────────────────────────────────

(
    ADD_PHOTO,
    ADD_PHOTO_WAIT,
    ADD_ID_MATCH,
    ADD_CONFIRM,
    ADD_EDIT_FIELD,
    ADD_EDIT_VALUE,
    ADD_PRICE,
    ADD_SET,
    BATCH_COLLECT,
    GALLERY_ID,
    GALLERY_WAIT,
    PROCESS_WAIT,
    IMPORT_ID,
    IMPORT_QUICK,
    IMPORT_GALLERY,
) = range(15)

# ── Константи полів ───────────────────────────────────────────────────────────

FIELD_HINTS: dict[str, list[str]] = {
    "marke":     ["Continental", "Michelin", "Pirelli", "Nokian", "Goodyear", "Bridgestone", "Dunlop"],
    "modell":    [],
    "grosse":    [],
    "dot":       [],
    "saison":    ["Sommer", "Winter", "Ganzjahres"],
    "profil_mm": ["4", "5", "6", "7", "8", "9", "10"],
    "belastung": ["91", "94", "96", "98", "100", "102", "104", "106"],
    "geschw":    ["H", "T", "V", "W", "Y"],
}

FIELD_LABELS: dict[str, str] = {
    "marke":     "Марка",
    "modell":    "Модель",
    "grosse":    "Розмір",
    "dot":       "DOT",
    "saison":    "Сезон",
    "profil_mm": "Профіль (мм)",
    "belastung": "Belastungsindex",
    "geschw":    "Geschw.index",
}

SAISON_EMOJI = {"Sommer": "☀️", "Winter": "❄️", "Ganzjahres": "🌦"}

DISK_FIELD_LABELS: dict[str, str] = {
    "modell":  "Модель диска",
    "grosse":  "Ширина (7J)",
    "pcd":     "PCD",
    "et":      "ET",
    "zoll":    "Zoll (дюйми)",
    "dia":     "DIA",
    "locher":  "Löcher",
}

DISK_FIELD_HINTS: dict[str, list[str]] = {
    "et":     ["30", "35", "38", "40", "42", "45", "48", "50"],
    "zoll":   ["15", "16", "17", "18", "19", "20"],
    "locher": ["4", "5"],
    "pcd":    ["4x100", "5x100", "5x108", "5x112", "5x114.3", "5x120"],
}

# Спеціальна кнопка зміни типу — з'являється в клавіатурі вибору поля
BTN_CHANGE_TYPE = "🔄 Тип оголошення"

def _type_label(t: str) -> str:
    """Повертає читабельну мітку для типу оголошення."""
    return {"reifen": "🏎 Шини", "komplett": "🔄 Комплект", "felge": "🔩 Диски"}.get(t, t)

# ── Helpers ───────────────────────────────────────────────────────────────────

def _is_allowed(update: Update) -> bool:
    user = update.effective_user
    return bool(user and user.id in ALLOWED_USER_IDS)


def auth(func):
    """Декоратор: пропускає тільки дозволених користувачів."""
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not _is_allowed(update):
            if update.message:
                await update.message.reply_text("⛔ Немає доступу.")
            return ConversationHandler.END
        return await func(update, ctx)
    wrapper.__name__ = func.__name__
    return wrapper


async def _safe_edit(query, text: str, **kw) -> None:
    """edit_message_text що мовчки ігнорує 'Message is not modified'."""
    try:
        await query.edit_message_text(text, **kw)
    except TgBadRequest as e:
        if "not modified" not in str(e).lower():
            raise


def md_escape(text: str) -> str:
    """Escape Markdown v1 special chars in user-supplied strings."""
    if not text:
        return text
    for ch in ("*", "_", "`", "["):
        text = text.replace(ch, "\\" + ch)
    return text


def _escape_vision_data(obj):
    """Рекурсивно екранує Markdown-спецсимволи в усіх string-значеннях
    об'єкта, який повертає Gemini Vision (dict / list / str).

    Потрібно, бо назви моделей шин чи дисків можуть містити символи
    типу '*' (напр. 'Winter i*cept RS3') — без екранування Telegram
    видає 'Can't parse entities' і повідомлення з результатом взагалі
    не доходить до користувача."""
    if isinstance(obj, dict):
        return {k: _escape_vision_data(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_escape_vision_data(v) for v in obj]
    if isinstance(obj, str):
        return md_escape(obj)
    return obj


# ── Клавіатури ────────────────────────────────────────────────────────────────

def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Додати шину",          callback_data="menu_add")],
        [InlineKeyboardButton("📦 Кілька лотів одразу",  callback_data="menu_addbatch")],
        [InlineKeyboardButton("📸 Додати фото",          callback_data="menu_addphoto")],
        [InlineKeyboardButton("🖼 Обробити фото",         callback_data="menu_process")],
        [InlineKeyboardButton("📋 Список товарів",       callback_data="menu_list")],
        [InlineKeyboardButton("🔍 Пошук шин на складі",  callback_data="menu_stock")],
        [InlineKeyboardButton("📢 Створити оголошення",  callback_data="menu_post")],
        [InlineKeyboardButton("🏷 Друк наліпки",          callback_data="menu_sticker")],
        [InlineKeyboardButton("💰 Оцінити вартість",     callback_data="menu_value")],
        [InlineKeyboardButton("🔍 Пошук шин",            callback_data="menu_find")],
        [InlineKeyboardButton("🚗 Пошук по авто",        callback_data="menu_car")],
        [InlineKeyboardButton("🔩 Перевірка диска",      callback_data="menu_fitment")],
        [InlineKeyboardButton("ℹ️ Інфо",                 callback_data="menu_info")],
    ])


def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Меню", callback_data="menu_back")]])


def info_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🚫 Не пройшли через бота", callback_data="info_notbot")],
        [InlineKeyboardButton("📷 Не сфотографовано",     callback_data="info_nophoto")],
        [InlineKeyboardButton("◀️ Меню", callback_data="menu_back")],
    ])


def info_back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("ℹ️ Інфо", callback_data="menu_info"),
        InlineKeyboardButton("◀️ Меню", callback_data="menu_back"),
    ]])


def change_type_keyboard(current_type: str) -> InlineKeyboardMarkup:
    """Клавіатура вибору нового типу оголошення з позначкою поточного."""
    buttons = []
    for t, label in (("reifen", "🏎 Шини"), ("komplett", "🔄 Комплект"), ("felge", "🔩 Диски")):
        mark = " ✓" if t == current_type else ""
        buttons.append(InlineKeyboardButton(f"{label}{mark}", callback_data=f"type_{t}"))
    return InlineKeyboardMarkup([buttons])


def confirm_keyboard(
    save_label: str = "✅ Вірно",
    save_data: str = "confirm_ok",
    extra_row: list[InlineKeyboardButton] | None = None,
) -> InlineKeyboardMarkup:
    """
    Стандартна клавіатура підтвердження після аналізу/редагування.
    Завжди містить швидкий доступ до зміни ID і типу оголошення —
    щоб не доводилось лізти через 'Виправити', якщо Vision помилився
    з ID чи вибрав не той шаблон (напр. Комплект замість Шин).
    """
    rows = [
        [
            InlineKeyboardButton(save_label,     callback_data=save_data),
            InlineKeyboardButton("✏️ Виправити", callback_data="confirm_edit"),
        ],
        [
            InlineKeyboardButton("🆔 Змінити ID", callback_data="confirm_edit_id"),
            InlineKeyboardButton("🔄 Змінити тип", callback_data="confirm_change_type"),
        ],
    ]
    if extra_row:
        rows.append(extra_row)
    rows.append([InlineKeyboardButton("❌ Скасувати", callback_data="menu_back")])
    return InlineKeyboardMarkup(rows)


def _meta_lines(ctx: ContextTypes.DEFAULT_TYPE) -> str:
    """ID і кількість, розпізнані з картки/етикетки в кадрі — показуємо
    зверху картки підтвердження. Рядок ID показуємо ЗАВЖДИ (навіть коли
    нічого не розпізнано), щоб було видно: Vision дійсно нічого не побачив,
    а не просто не вивелось на екран."""
    did = ctx.user_data.get("detected_id")
    if did:
        lines = [f"🆔 *ID: #{did}* _(з картки в кадрі)_"]
    else:
        lines = ["🆔 ID: _не розпізнано на фото_ _(можна ввести кнопкою нижче)_"]
    qty = ctx.user_data.get("detected_quantity")
    if qty:
        lines.append(f"🔢 *Кількість: {qty}* _(з етикетки)_")
    return "\n".join(lines) + "\n\n"


async def show_main_menu(update: Update, text: str = "🚗 *CarWheel Bot*\nОберіть дію:") -> None:
    if update.callback_query:
        await _safe_edit(
            update.callback_query, text,
            parse_mode="Markdown", reply_markup=main_menu_keyboard(),
        )
    else:
        await update.message.reply_text(
            text, parse_mode="Markdown", reply_markup=main_menu_keyboard(),
        )

# ── /start ────────────────────────────────────────────────────────────────────

@auth
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    args = ctx.args
    if args and args[0].startswith("info_"):
        tire_id = args[0].replace("info_", "").zfill(4)
        tire = get_tire_by_id(tire_id)
        if not tire:
            await update.message.reply_text(
                f"❌ Шину *#{tire_id}* не знайдено.",
                parse_mode="Markdown",
                reply_markup=main_menu_keyboard(),
            )
            return
        emoji = SAISON_EMOJI.get(tire.get("saison", ""), "")
        await update.message.reply_text(
            f"🏷 *Шина #{tire_id}*\n\n"
            f"🏭 {tire.get('marke', '')} {tire.get('modell', '')}\n"
            f"📐 {tire.get('grosse', '')} {emoji}\n"
            f"📅 DOT {tire.get('dot', '')}\n"
            f"🔬 Профіль: {tire.get('profil_mm', '')} мм\n"
            f"⚖️ {tire.get('belastung', '')} {tire.get('geschw', '')}\n"
            f"💶 {tire.get('preis', '')}",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🏷 Надрукувати", callback_data=f"print_{tire_id}"),
                InlineKeyboardButton("◀️ Меню",        callback_data="menu_back"),
            ]]),
        )
        return
    await show_main_menu(update)

# ── Меню callbacks ────────────────────────────────────────────────────────────

async def menu_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    if not _is_allowed(update):
        return

    data = query.data

    if data == "menu_back":
        await show_main_menu(update)

    elif data == "menu_list":
        tires = get_recent_tires(10)
        if not tires:
            await _safe_edit(query, "Таблиця порожня.", reply_markup=main_menu_keyboard())
            return
        lines = ["*Останні товари:*\n"]
        for t in tires:
            lines.append(
                f"🔹 *{md_escape(str(t.get('ID', '?')))}* — {md_escape(str(t.get('Marke', '')))} {md_escape(str(t.get('Modell', '')))} "
                f"{md_escape(str(t.get('Größe', '')))} | {md_escape(str(t.get('Preis', '')))} | {md_escape(str(t.get('Status', '')))}"
            )
        await _safe_edit(
            query, "\n".join(lines),
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("◀️ Меню", callback_data="menu_back"),
            ]]),
        )

    elif data == "menu_car":
        ctx.user_data["awaiting"] = "car"
        await _safe_edit(
            query,
            "🚗 *Пошук по авто*\n\n"
            "Введи назву авто:\n"
            "`Golf 7`, `BMW 3er E46`, `Audi A4 B8`\n"
            "`Octavia III`, `Mercedes C-Klasse W205`",
            parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )

    elif data == "menu_fitment":
        ctx.user_data["awaiting"] = "fitment"
        await _safe_edit(
            query,
            "🔩 *Перевірка диска*\n\n"
            "Введи параметри диска:\n"
            "`5x112 ET40 R18`\n"
            "`5x112 ET35 R19 57.1`\n\n"
            "_PCD · ET · Zoll · (DIA — необов'язково)_",
            parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )

    elif data == "menu_find":
        ctx.user_data["awaiting"] = "find"
        await _safe_edit(
            query,
            "🔍 Введи запит:\n`225/45 R17`, `Michelin зима`, `17 літо`",
            parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )

    elif data == "menu_post":
        ctx.user_data["awaiting"] = "post_id"
        await _safe_edit(
            query,
            "📢 *Створити оголошення*\n\nВведи ID товару (наприклад: `0021`):",
            parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )

    elif data == "menu_stock":
        ctx.user_data["awaiting"] = "stock"
        await _safe_edit(
            query,
            "🔍 *Пошук шин на складі*\n\n"
            "Введи будь-яку частину розміру або назви:\n"
            "`225/55`, `R17`, `Michelin`, `зима`, `45 R18`",
            parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )

    elif data == "menu_sticker":
        ctx.user_data["awaiting"] = "sticker"
        await _safe_edit(
            query,
            "🏷 *Друк наліпки A6*\n\n"
            "Введи ID товару (наприклад: `0021`):\n\n"
            "_Буде згенеровано PNG A4 × 4 — відкрий і надрукуй на Kyocera FS-1030D_",
            parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )

    elif data == "menu_value":
        ctx.user_data["awaiting"] = "value"
        await _safe_edit(
            query,
            "💰 *Оцінка вартості*\n\nВведи ID товару (наприклад: `0021`):",
            parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )

    elif data == "menu_info":
        await _safe_edit(
            query,
            "ℹ️ *Інфо*\n\nОбери розділ:",
            parse_mode="Markdown",
            reply_markup=info_menu_keyboard(),
        )

    elif data == "menu_process":
        ctx.user_data["process_count"] = 0
        await _safe_edit(
            query,
            "🖼 *Обробка фото для Kleinanzeigen*\n\n"
            "Надсилай фото одне за одним — отримаєш назад *1600×1200 JPEG*.\n\n"
            "⚠️ _Для збереження якості надсилай як_ *файл* _(Document), не як фото_\n\n"
            "/done — завершити",
            parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )

# ── Інфо: діагностика (не пройшли через бота / не сфотографовано) ────────────

async def _send_id_list(msg, header: str, ids: list[str]) -> None:
    """Надсилає список ID, розбиваючи на кілька повідомлень якщо він задовгий
    для одного Telegram-повідомлення (ліміт ~4096 символів)."""
    if not ids:
        await msg.reply_text(
            f"{header}\n\n_(усі ОК ✅)_",
            parse_mode="Markdown",
            reply_markup=info_back_keyboard(),
        )
        return

    chunks: list[str] = []
    current = [header, ""]
    current_len = len(header) + 1
    for tire_id in ids:
        line = f"• #{tire_id}"
        if current_len + len(line) + 1 > 3500:
            chunks.append("\n".join(current))
            current = []
            current_len = 0
        current.append(line)
        current_len += len(line) + 1
    if current:
        chunks.append("\n".join(current))

    for i, chunk in enumerate(chunks):
        is_last = i == len(chunks) - 1
        await msg.reply_text(
            chunk,
            parse_mode="Markdown",
            reply_markup=info_back_keyboard() if is_last else None,
        )


async def info_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not _is_allowed(update):
        return

    if query.data not in ("info_notbot", "info_nophoto"):
        return

    await query.message.reply_text("⏳ Рахую...")
    try:
        all_ids = get_all_ids()
        folder_index = get_folder_photo_index()
    except Exception as e:
        logger.error(f"info_callback error: {e}", exc_info=True)
        await query.message.reply_text(
            "❌ Помилка звернення до бази або Cloudinary.",
            reply_markup=info_back_keyboard(),
        )
        return

    if query.data == "info_notbot":
        # Немає в Cloudinary ЖОДНОГО фото → ніколи не проходили через /add чи /scan
        missing = [i for i in all_ids if i not in folder_index]
        await _send_id_list(
            query.message,
            f"🚫 *Не пройшли через бота: {len(missing)}*",
            missing,
        )
        return

    if query.data == "info_nophoto":
        # Є ID в базі, але в Cloudinary немає жодного gallery-фото
        # (тільки quick або взагалі нічого)
        missing = [i for i in all_ids if folder_index.get(i, {}).get("gallery_count", 0) == 0]
        await _send_id_list(
            query.message,
            f"📷 *Не сфотографовано (немає фото галереї): {len(missing)}*",
            missing,
        )
        return


# ── Текстовий хендлер (диспетчер за ctx.user_data["awaiting"]) ───────────────

async def awaiting_text_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_allowed(update):
        return

    mode = ctx.user_data.pop("awaiting", None)
    text = update.message.text.strip()

    if mode == "find":
        await _do_find(update.message, text)
    elif mode == "car":
        await _do_car(update.message, text)
    elif mode == "fitment":
        await _do_fitment(update.message, text)
    elif mode == "post_id":
        await _do_post_by_id(update.message, text)
    elif mode == "stock":
        await _do_stock_search(update.message, text)
    elif mode == "sticker":
        await _do_sticker(update.message, text)
    elif mode == "value":
        await _do_value(update.message, text)
    # якщо mode == None — просто ігноруємо

# ── Дії: пошук, авто, диск, пост, склад, наліпка ─────────────────────────────

async def _do_find(msg, query: str) -> None:
    results = search_tires(query)
    safe_query = md_escape(query)
    if not results:
        await msg.reply_text(
            f"❌ *Не знайдено:* `{safe_query}`\n\nСпробуй інший запит.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🔍 Шукати ще", callback_data="menu_find"),
                InlineKeyboardButton("◀️ Меню",      callback_data="menu_back"),
            ]]),
        )
        return

    is_fuzzy = bool(results[0].get("_fuzzy"))
    if is_fuzzy:
        lines = [f"🤔 *Точного збігу для* `{safe_query}` *нема, можливо ти мав на увазі:*\n"]
    else:
        lines = [f"🔍 *Знайдено {len(results)} шт. для* `{safe_query}`:\n"]
    for t in results:
        set_info = f" | {md_escape(str(t['set']))}x" if t.get("set") else ""
        profil   = f" | {md_escape(str(t['profil_mm']))}мм" if t.get("profil_mm") else ""
        emoji    = SAISON_EMOJI.get(t.get("saison", ""), "")
        lines.append(
            f"*#{md_escape(str(t['id']))}* — {md_escape(t['marke'])} {md_escape(t['modell'])}\n"
            f"  {md_escape(t['grosse'])} {emoji}{profil}{set_info} | 💶 {md_escape(str(t['preis']))}"
        )
    await msg.reply_text(
        "\n".join(lines),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔍 Шукати ще", callback_data="menu_find"),
            InlineKeyboardButton("◀️ Меню",      callback_data="menu_back"),
        ]]),
    )


async def _do_car(msg, query: str) -> None:
    found, is_exact = search_by_car(query)
    text = format_car_search_report(query, found, is_exact)
    await msg.reply_text(
        text,
        parse_mode="Markdown",
        disable_web_page_preview=True,
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🚗 Шукати ще", callback_data="menu_car"),
            InlineKeyboardButton("◀️ Меню",      callback_data="menu_back"),
        ]]),
    )


async def _do_fitment(msg, raw: str) -> None:
    parsed = parse_wheel_string(raw)
    if not parsed:
        await msg.reply_text(
            "❌ Не вдалось розпізнати параметри.\n"
            "Формат: `5x112 ET40 R18` або `5x112 ET35 19 57.1`",
            parse_mode="Markdown",
            reply_markup=back_keyboard(),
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
            InlineKeyboardButton("🔩 Ще раз", callback_data="menu_fitment"),
            InlineKeyboardButton("◀️ Меню",   callback_data="menu_back"),
        ]]),
    )


async def _do_value(msg, raw_id: str) -> None:
    tire_id = raw_id.strip().zfill(4)
    # Комплекти зберігають шину й диск під ОДНИМ ID у двох різних листах —
    # тягнемо обидва, щоб оцінка мала pcd/et/zoll, а не тільки розмір шини.
    tire   = get_tire_by_id(tire_id)
    felgen = get_felgen_by_id(tire_id)

    if not tire and not felgen:
        await msg.reply_text(
            f"❌ Товар *{tire_id}* не знайдено.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("💰 Ще раз", callback_data="menu_value"),
                InlineKeyboardButton("◀️ Меню",   callback_data="menu_back"),
            ]]),
        )
        return

    radius = None
    if tire and tire.get("felgentyp"):
        m = re.search(r"R\s*(\d{2,3})", tire["felgentyp"].upper())
        if m:
            radius = int(m.group(1))
    if radius is None and felgen and felgen.get("zoll"):
        digits = re.sub(r"\D", "", str(felgen["zoll"]))
        if digits:
            radius = int(digits)

    item = {
        "rim_brand_model":  (felgen.get("marke") if felgen else "") or (tire.get("marke") if tire else "") or "",
        "rim_type":         "Alloy",
        "radius":           radius,
        "pcd":              (felgen.get("pcd")  if felgen else "") or "",
        "tire_brand_model": (tire.get("marke")  if tire else "") or "",
        "tire_dimensions":  (tire.get("grosse") if tire else "") or "",
        "tread_depth_mm":   (tire.get("profil_mm") if tire else "") or "",
        "dot_year":         (tire.get("dot")    if tire else "") or "",
        "season":           (tire.get("saison") if tire else "") or "",
        "condition_notes":  (tire.get("comment") if tire else "") or "",
    }

    await msg.reply_text("⏳ Рахую оцінку...")
    result = await value_item_async(item)
    await msg.reply_text(
        format_valuation_summary(result),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("💰 Ще раз", callback_data="menu_value"),
            InlineKeyboardButton("◀️ Меню",   callback_data="menu_back"),
        ]]),
    )


def _build_valuation_item(ctx: ContextTypes.DEFAULT_TYPE) -> dict:
    """
    Збирає item-дані для value_item_async() з ЩЕ НЕ збереженого лота —
    з ctx.user_data (vision/felge), а не з таблиці (на відміну від _do_value,
    який оцінює вже збережений товар за ID).
    """
    vision = ctx.user_data.get("vision", {}) or {}
    felge  = ctx.user_data.get("felge",  {}) or {}

    radius = None
    m = re.search(r"R\s*(\d{2,3})", str(vision.get("felgentyp") or "").upper())
    if m:
        radius = int(m.group(1))
    if radius is None and felge.get("zoll"):
        digits = re.sub(r"\D", "", str(felge["zoll"]))
        if digits:
            radius = int(digits)

    return {
        "rim_brand_model":  felge.get("modell") or vision.get("marke") or "",
        "rim_type":         "Alloy",
        "radius":           radius,
        "pcd":              felge.get("pcd") or "",
        "tire_brand_model": vision.get("marke")  or "",
        "tire_dimensions":  vision.get("grosse") or "",
        "tread_depth_mm":   vision.get("profil_mm") or "",
        "dot_year":         vision.get("dot")    or "",
        "season":           vision.get("saison") or "",
        "condition_notes":  vision.get("zustand") or "",
    }


async def _ask_set_count(msg, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """
    Питає кількість шин у сеті. Спільний крок після встановлення
    ctx.user_data["price"] — і при ручному вводі ціни (add_price),
    і при натисканні кнопки "✅ Прийняти" автооцінки (add_price_accept_callback).
    """
    qty  = ctx.user_data.get("detected_quantity")
    rows = [[
        InlineKeyboardButton("1", callback_data="set_1"),
        InlineKeyboardButton("2", callback_data="set_2"),
        InlineKeyboardButton("4", callback_data="set_4"),
    ]]
    text = "Кількість шин у сеті?"
    if qty and qty not in ("1", "2", "4"):
        rows.append([InlineKeyboardButton(f"{qty} (з етикетки)", callback_data=f"set_{qty}")])
    elif qty:
        text += f"\n\n_З етикетки розпізнано: {qty}_"
    rows.append([InlineKeyboardButton("✏️ Інше", callback_data="set_CUSTOM")])
    rows.append([InlineKeyboardButton("❌ Скасувати", callback_data="menu_back")])

    await msg.reply_text(text, reply_markup=InlineKeyboardMarkup(rows))
    return ADD_SET


async def _do_post_by_id(msg, raw_id: str) -> None:
    tire_id = raw_id.strip().zfill(4)
    tire = get_tire_by_id(tire_id) or get_felgen_by_id(tire_id)
    if not tire:
        await msg.reply_text(
            f"❌ Товар *{tire_id}* не знайдено.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("📢 Ще раз", callback_data="menu_post"),
                InlineKeyboardButton("◀️ Меню",   callback_data="menu_back"),
            ]]),
        )
        return

    gallery_urls = get_gallery_urls(tire_id)

    # Якщо Google Sheet порожній — fallback прямо в Cloudinary
    if not gallery_urls:
        logger.info(f"photos_sheet порожній для {tire_id}, пробую Cloudinary напряму…")
        gallery_urls = get_only_gallery_urls(tire_id)

    if not gallery_urls:
        await msg.reply_text(
            f"⚠️ Для товару *{tire_id}* немає фото галереї.\n\nЩо робимо?",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✍️ Пост без фото", callback_data=f"post_nophoto_{tire_id}"),
                InlineKeyboardButton("📸 Додати фото",   callback_data="menu_addphoto"),
                InlineKeyboardButton("◀️ Меню",          callback_data="menu_back"),
            ]]),
        )
        return

    await msg.reply_text("✍️ Генерую текст посту...")
    tire["gallery_urls"] = gallery_urls
    post_text = generate_kleinanzeigen_post(tire)
    await msg.reply_text(f"```\n{post_text}\n```", parse_mode="Markdown")

    # ── Завантажуємо фото з Cloudinary і надсилаємо як файли (без стиснення) ──
    await msg.reply_text(f"📥 Завантажую {len(gallery_urls)} фото з Cloudinary…")
    media: list[InputMediaDocument] = []
    async with httpx.AsyncClient(timeout=30) as client:
        for i, url in enumerate(gallery_urls):
            try:
                resp = await client.get(url)
                resp.raise_for_status()
                buf = BytesIO(resp.content)
                buf.name = f"img_{i + 1}.jpg"
                media.append(InputMediaDocument(media=buf))
            except Exception as exc:
                logger.warning(f"Не вдалося завантажити фото {i + 1}/{len(gallery_urls)} ({url}): {exc}")

    if not media:
        await msg.reply_text(
            "⚠️ Не вдалося завантажити жодного фото. Перевір Cloudinary URLs.",
            reply_markup=main_menu_keyboard(),
        )
        return

    # Telegram дозволяє max 10 в одній групі — ділимо на чанки
    for chunk_start in range(0, len(media), 10):
        await msg.reply_media_group(media=media[chunk_start:chunk_start + 10])

    mark_used_in_post(tire_id)
    await msg.reply_text(
        f"✅ Готово! {len(media)}/{len(gallery_urls)} фото надіслано.\n"
        f"Позначено як Used_In_Post ✅",
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard(),
    )


async def _do_stock_search(msg, query: str) -> None:
    results = search_tires(query)
    safe_query = md_escape(query)
    if not results:
        await msg.reply_text(
            f"❌ За запитом *{safe_query}* нічого не знайдено.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🔍 Шукати ще", callback_data="menu_stock"),
                InlineKeyboardButton("◀️ Меню",      callback_data="menu_back"),
            ]]),
        )
        return

    is_fuzzy = bool(results[0].get("_fuzzy"))
    if is_fuzzy:
        lines = [f"🤔 *Точного збігу за «{safe_query}» нема, можливо ти мав на увазі:*\n"]
    else:
        lines = [f"🔍 *Результати за «{safe_query}»* — знайдено {len(results)}:\n"]
    for t in results:
        tid    = md_escape(str(t.get("ID",     t.get("id",     "?"))))
        marke  = md_escape(str(t.get("Marke",  t.get("marke",  ""))))
        modell = md_escape(str(t.get("Modell", t.get("modell", ""))))
        grosse = md_escape(str(t.get("Größe",  t.get("grosse", ""))))
        preis  = md_escape(str(t.get("Preis",  t.get("preis",  ""))))
        status = md_escape(str(t.get("Status", t.get("status", ""))))
        saison = md_escape(str(t.get("Saison", t.get("saison", ""))))
        cnt    = md_escape(str(t.get("Anzahl", t.get("set",    ""))))
        lines.append(
            f"🔹 *{tid}* — {marke} {modell} {grosse}\n"
            f"    {saison} | {cnt}x | {preis} | _{status}_"
        )
    await msg.reply_text(
        "\n".join(lines),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔍 Шукати ще", callback_data="menu_stock"),
            InlineKeyboardButton("◀️ Меню",      callback_data="menu_back"),
        ]]),
    )


async def _do_sticker(msg, raw_id: str) -> None:
    tire_id = raw_id.strip().zfill(4)
    tire    = get_tire_by_id(tire_id)
    if not tire:
        await msg.reply_text(
            f"❌ Товар *{tire_id}* не знайдено.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🏷 Ще раз", callback_data="menu_sticker"),
                InlineKeyboardButton("◀️ Меню",   callback_data="menu_back"),
            ]]),
        )
        return

    await msg.reply_text("🖨 Генерую наліпку...")
    try:
        png_path = _sticker_gen.generate(StickerTire.from_dict(tire))
        with open(png_path, "rb") as f:
            await msg.reply_document(
                document=f,
                filename=f"sticker_{tire_id}.png",
                caption=(
                    f"🏷 *Наліпка #{tire_id}*\n"
                    f"{tire.get('marke', '')} {tire.get('modell', '')} "
                    f"{tire.get('grosse', '')} | DOT {str(tire.get('dot', ''))[-2:]}\n\n"
                    f"Відкрий PNG і роздрукуй 🖨"
                ),
                parse_mode="Markdown",
            )
        os.unlink(png_path)
        await msg.reply_text(
            "Що далі?",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🏷 Ще наліпку", callback_data="menu_sticker"),
                InlineKeyboardButton("◀️ Меню",       callback_data="menu_back"),
            ]]),
        )
    except Exception as e:
        logger.error(f"Sticker error: {e}", exc_info=True)
        await msg.reply_text(f"❌ Помилка генерації наліпки: {e}", reply_markup=back_keyboard())

# ── /add CONVERSATION ─────────────────────────────────────────────────────────

@auth
async def add_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    ctx.user_data.clear()
    text = (
        "📸 Надішли фото шини.\n"
        "Gemini Vision розпізнає дані автоматично.\n\n"
        "💡 _Дрібні штампи (ET/IS, KBA) краще читаються, якщо надіслати як файл (Document)_\n\n"
        "_/cancel — повернутись у меню_"
    )
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, parse_mode="Markdown")
    return ADD_PHOTO


# ── /addbatch: пакетне додавання кількох лотів ──────────────────────────────
# Ідея: замість "сфотографував → чекаєш аналіз → далі наступний", людина
# одним махом фотографує ВСІ лоти (по одному фото на лот), а Vision-аналіз
# усіх запускається ОДНОЧАСНО (asyncio.gather). Далі кожен лот проходить
# через звичайний екран підтвердження/редагування — але дані вже готові,
# чекати між лотами не треба.

_BATCH_CONCURRENCY = 4  # скільки Vision-запитів одночасно (щоб не впертись у rate limit)


@auth
async def batch_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    ctx.user_data.clear()
    ctx.user_data["batch_photos"] = []
    text = (
        "📦 *Пакетне додавання*\n\n"
        "Надсилай по одному фото на кожен лот (окремими повідомленнями).\n"
        "Коли зібрав усі — тисни /done, і бот проаналізує їх одразу всі "
        "паралельно, а потім проведе по черзі через підтвердження.\n\n"
        "_/cancel — скасувати_"
    )
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, parse_mode="Markdown")
    return BATCH_COLLECT


async def batch_got_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END

    photo_bytes = await _extract_photo_bytes(update)
    if photo_bytes is None:
        await update.message.reply_text("❌ Не вдалось прочитати фото. Спробуй ще раз.")
        return BATCH_COLLECT

    photos: list[bytes] = ctx.user_data.setdefault("batch_photos", [])
    photos.append(photo_bytes)
    await update.message.reply_text(
        f"📸 Лот {len(photos)} прийнято. Ще фото або /done.",
    )
    return BATCH_COLLECT


async def batch_done(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END

    photos: list[bytes] = ctx.user_data.get("batch_photos", [])
    if not photos:
        await update.message.reply_text("Спочатку надішли хоча б одне фото, або /cancel.")
        return BATCH_COLLECT

    status_msg = await update.message.reply_text(
        f"⏳ Аналізую {len(photos)} лотів паралельно (по {_BATCH_CONCURRENCY} одночасно)..."
    )

    sem = asyncio.Semaphore(_BATCH_CONCURRENCY)

    async def _analyze_one(photo_bytes: bytes):
        async with sem:
            try:
                vis_bytes = prepare_for_vision(photo_bytes)
                return await analyze_tire_photo([vis_bytes])
            except Exception as e:
                logger.error(f"batch_done: analyze error: {e}", exc_info=True)
                return None

    results = await asyncio.gather(*(_analyze_one(p) for p in photos))

    queue: list[tuple[bytes, dict]] = []
    failed = 0
    for photo_bytes, data in zip(photos, results):
        if not data:
            failed += 1
            continue
        queue.append((photo_bytes, _escape_vision_data(data)))

    if not queue:
        await status_msg.edit_text(
            "❌ Жоден лот не вдалось розпізнати. Спробуй ще раз або додай по одному через /add.",
        )
        ctx.user_data.clear()
        return ConversationHandler.END

    fail_note = f"\n⚠️ Не розпізналось: {failed}" if failed else ""
    await status_msg.edit_text(f"✅ Розпізнано {len(queue)}/{len(photos)} лотів.{fail_note}")

    ctx.user_data.clear()
    ctx.user_data["batch_total"] = len(queue)
    ctx.user_data["batch_queue"] = queue

    bot = update.message.get_bot()
    return await _advance_batch_or_finish(bot, update.message.chat_id, ctx)


async def _advance_batch_or_finish(bot, chat_id: int, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Бере наступний лот із черги пакетного режиму й запускає для нього
    звичайний екран підтвердження. Якщо черга порожня — завершує розмову."""
    queue: list[tuple[bytes, dict]] | None = ctx.user_data.get("batch_queue")
    if not queue:
        ctx.user_data.clear()
        return ConversationHandler.END

    batch_total = ctx.user_data.get("batch_total", len(queue))
    photo_bytes, data = queue.pop(0)

    # Лишаємо тільки те, що стосується черги, решту (від попереднього лота) чистимо
    ctx.user_data.clear()
    ctx.user_data["batch_total"] = batch_total
    ctx.user_data["batch_queue"] = queue
    ctx.user_data["photo_bytes"]  = photo_bytes
    ctx.user_data["photos_bytes"] = [photo_bytes]

    # Без цього ID/кількість не показувались на екрані підтвердження для
    # жодного лоту в пакеті, крім гілки "вже є в базі" нижче — той самий
    # захват, що робить analyze_now_callback у звичайному /add.
    if data.get("id"):
        ctx.user_data["detected_id"] = data["id"]
    if data.get("quantity"):
        ctx.user_data["detected_quantity"] = data["quantity"]

    done_n = batch_total - len(queue)

    try:
        progress_msg = await bot.send_message(
            chat_id=chat_id,
            text=f"📦 *Лот {done_n}/{batch_total}*",
            parse_mode="Markdown",
        )

        if data.get("id") and not ctx.user_data.get("id_match_ack"):
            existing = get_tire_by_id(data["id"])
            if existing:
                ctx.user_data["_pending_vision_data"] = data
                return await _show_id_match(progress_msg, ctx, data["id"], existing)

        return await _apply_vision_result(progress_msg, ctx, data)
    except Exception as e:
        # Якщо тут щось впаде мовчки — з погляду людини кнопки на попередньому
        # лоті виглядають "мертвими" (немає жодної відповіді). Краще явно
        # повідомити про збій і не губити решту черги.
        logger.error(f"_advance_batch_or_finish error (лот {done_n}/{batch_total}): {e}", exc_info=True)
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=f"❌ Помилка обробки лоту {done_n}/{batch_total}. Пропускаю його, йду далі.",
            )
        except Exception:
            pass
        return await _advance_batch_or_finish(bot, chat_id, ctx)


def analyze_keyboard(n: int) -> InlineKeyboardMarkup:
    """Клавіатура після отримання першого фото."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            f"🔍 Аналізувати ({n} фото)",
            callback_data="analyze_now",
        )],
        [InlineKeyboardButton(
            "📸 Додати ще фото (+крупний план маркування)",
            callback_data="analyze_more",
        )],
        [InlineKeyboardButton("◀️ Меню", callback_data="menu_back")],
    ])


async def _extract_photo_bytes(update: Update) -> bytes | None:
    """Дістає байти зображення з повідомлення.

    Пріоритет — Document (файл): Telegram не стискає його, тому дрібні
    штамповані коди (ET/IS, J, KBA) залишаються читабельними. 'Звичайне'
    фото підтримується як запасний варіант, але Telegram ресайзить і
    стискає його — це може погіршити розпізнавання дрібного тексту."""
    msg = update.message
    if msg.document and msg.document.mime_type and msg.document.mime_type.startswith("image/"):
        tg_file = await msg.document.get_file()
    elif msg.photo:
        tg_file = await msg.photo[-1].get_file()
    else:
        return None
    return bytes(await tg_file.download_as_bytearray())


async def add_got_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Отримуємо перше фото — зберігаємо і питаємо чи є ще."""
    if not _is_allowed(update):
        return ConversationHandler.END

    photo_bytes = await _extract_photo_bytes(update)
    if photo_bytes is None:
        await update.message.reply_text("❌ Не вдалось прочитати фото. Спробуй ще раз.")
        return ADD_PHOTO

    # photos_bytes — оригінали для Cloudinary (без змін)
    # photos_vision — з підвищеним контрастом, тільки для Gemini Vision
    raw: list[bytes] = ctx.user_data.setdefault("photos_bytes", [])
    raw.append(photo_bytes)
    if len(raw) == 1:
        ctx.user_data["photo_bytes"] = photo_bytes  # перше фото → quick в Cloudinary

    vis: list[bytes] = ctx.user_data.setdefault("photos_vision", [])
    vis.append(prepare_for_vision(photo_bytes))

    n = len(raw)
    await update.message.reply_text(
        f"📸 *Фото {n} отримано.*\n\n"
        f"Надішли ще фото _(крупний план маркування — IS/ET, J, KBA)_ "
        f"або натисни *Аналізувати*:\n\n"
        f"💡 _Для дрібного тексту краще надсилати як файл (Document), а не звичайне фото_",
        parse_mode="Markdown",
        reply_markup=analyze_keyboard(n),
    )
    return ADD_PHOTO_WAIT


async def add_more_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Отримуємо 2-е, 3-є, 4-е фото."""
    if not _is_allowed(update):
        return ConversationHandler.END

    photo_bytes = await _extract_photo_bytes(update)
    if photo_bytes is None:
        await update.message.reply_text("❌ Не вдалось прочитати фото. Спробуй ще раз.")
        return ADD_PHOTO_WAIT

    raw: list[bytes] = ctx.user_data.setdefault("photos_bytes", [])
    if len(raw) < 4:
        raw.append(photo_bytes)
        vis: list[bytes] = ctx.user_data.setdefault("photos_vision", [])
        vis.append(prepare_for_vision(photo_bytes))

    n = len(raw)
    suffix = " _(максимум досягнуто)_" if n >= 4 else ""
    await update.message.reply_text(
        f"📸 *Фото {n} отримано.*{suffix}",
        parse_mode="Markdown",
        reply_markup=analyze_keyboard(n),
    )
    return ADD_PHOTO_WAIT


async def analyze_now_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Кнопка 'Аналізувати' — запускаємо vision."""
    query = update.callback_query
    await query.answer()
    if not _is_allowed(update):
        return ConversationHandler.END

    raw_photos: list[bytes] = ctx.user_data.get("photos_bytes", [])
    if not raw_photos:
        await query.edit_message_text(
            "📸 Спочатку надішли фото.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Скасувати", callback_data="menu_back")]]),
        )
        return ADD_PHOTO

    # Для Vision — підсилені копії; для Cloudinary — оригінали (збережені окремо)
    vision_photos: list[bytes] = ctx.user_data.get("photos_vision", raw_photos)

    n = len(raw_photos)
    await query.edit_message_text(
        f"🔍 Аналізую {n} фото через Gemini Vision...",
        parse_mode="Markdown",
    )

    data = await analyze_tire_photo(vision_photos)

    if not data:
        await query.message.reply_text(
            "😕 Не вдалось розпізнати. Надішли інше фото або натисни Скасувати:",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Скасувати", callback_data="menu_back")]]),
        )
        return ADD_PHOTO

    # Екрануємо Markdown-спецсимволи в усьому, що повернув Gemini Vision —
    # інакше зірочки/підкреслення в назвах моделей зламають parse_mode="Markdown"
    # і повідомлення з результатом не дійде (саме це сталось у логах вище).
    data = _escape_vision_data(data)

    # ── ID картки та кількість з етикетки — не залежать від типу товару,
    #    тож ловимо їх завжди, до будь-якого розгалуження ────────────────────
    if data.get("id") and not ctx.user_data.get("detected_id"):
        ctx.user_data["detected_id"] = data["id"]
    if data.get("quantity") and not ctx.user_data.get("detected_quantity"):
        ctx.user_data["detected_quantity"] = data["quantity"]

    # ── Фото бирки/етикетки з ID, який ВЖЕ є в базі → це апдейт існуючого
    #    запису, а не новий товар. Перевіряємо ОДРАЗУ, на першому фото сесії,
    #    до будь-якої класифікації типу — інакше бирка (де текст може містити
    #    щось на кшталт "PCD/ET") ризикує помилково перетворитись на "диск".
    if (
        not ctx.user_data.get("reanalyze_part")
        and not ctx.user_data.get("item_type")
        and data.get("id")
        and not ctx.user_data.get("id_match_ack")
    ):
        existing = get_tire_by_id(data["id"])
        if existing:
            ctx.user_data["_pending_vision_data"] = data
            return await _show_id_match(query.message, ctx, data["id"], existing)

    return await _apply_vision_result(query.message, ctx, data)


async def _show_id_match(msg, ctx: ContextTypes.DEFAULT_TYPE, tire_id: str, existing: dict) -> int:
    """ID з бирки/картки в кадрі вже знайдено в базі — уточнюємо, що з цим робити,
    ДО того, як фото піде через класифікацію типу (шина/диск/комплект)."""
    grosse = join_grosse(existing.get("grosse", "") or "", existing.get("felgentyp", "") or "")
    lines = [
        f"🆔 *Розпізнано ID #{tire_id}* — вже є в базі:",
        "",
        f"• {existing.get('marke', '') or '—'} {existing.get('modell', '') or ''}".strip(),
        f"• Розмір: {grosse or '—'}",
        f"• Ціна: {existing.get('preis') or '—'}",
        "",
        "Це фото — оновлення цього запису чи окремий новий товар?",
    ]
    await msg.reply_text(
        "\n".join(lines),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📝 Оновити цей запис", callback_data="idmatch_update")],
            [InlineKeyboardButton("🆕 Це новий товар",     callback_data="idmatch_new")],
            [InlineKeyboardButton("🆔 Змінити ID",         callback_data="idmatch_editid")],
            [InlineKeyboardButton("❌ Скасувати",          callback_data="menu_back")],
        ]),
    )
    return ADD_ID_MATCH


async def add_id_match_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Реакція на _show_id_match: оновити існуючий запис / це новий товар / змінити ID."""
    query = update.callback_query
    await query.answer()
    if not _is_allowed(update):
        return ConversationHandler.END

    if query.data == "idmatch_new":
        ctx.user_data["id_match_ack"] = True
        data = ctx.user_data.pop("_pending_vision_data", {})
        return await _apply_vision_result(query.message, ctx, data)

    if query.data == "idmatch_editid":
        ctx.user_data["edit_field"] = "__id_match__"
        await query.message.reply_text("Введи правильний ID:", reply_markup=ReplyKeyboardRemove())
        return ADD_EDIT_VALUE

    if query.data == "idmatch_update":
        await query.message.reply_text("⏳ Оновлюю запис...")
        tire_id  = ctx.user_data.get("detected_id")
        data     = ctx.user_data.get("_pending_vision_data", {})
        existing = get_tire_by_id(tire_id) or {}
        reifen   = data if data.get("_type") == "reifen" else (data.get("reifen") or data)

        updates: dict = {}
        for field in ("marke", "modell", "grosse", "felgentyp", "dot",
                       "saison", "profil_mm", "belastung", "geschw"):
            val = reifen.get(field)
            if val and not existing.get(field):
                updates[field] = val

        try:
            if updates:
                update_tire_fields(tire_id, updates)
            photo_bytes = ctx.user_data.get("photo_bytes")
            if photo_bytes:
                idx = photos_gallery_count(tire_id) + 1
                url, _cid = upload_gallery_photo(prepare_for_gallery(photo_bytes), tire_id, idx)
                add_photo(tire_id, "gallery", url, index=idx)
        except Exception as e:
            logger.error(f"idmatch_update error: {e}", exc_info=True)
            await query.message.reply_text(
                "❌ Помилка оновлення запису.", reply_markup=main_menu_keyboard(),
            )
            ctx.user_data.clear()
            return ConversationHandler.END

        fields_txt = ", ".join(updates.keys()) if updates else "(нових даних не було)"
        await query.message.reply_text(
            f"✅ Запис *#{tire_id}* оновлено.\n"
            f"Оновлені поля: {fields_txt}\n"
            f"📸 Фото додано в галерею.",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard(),
        )
        ctx.user_data.clear()
        return ConversationHandler.END

    return ADD_ID_MATCH


async def _apply_vision_result(msg, ctx: ContextTypes.DEFAULT_TYPE, data: dict) -> int:
    """Класифікація результату Vision (шина/диск/комплект) і показ картки
    підтвердження. Винесено окремо, щоб виклик був спільним і для звичайного
    аналізу фото, і для гілки 'ID вже в базі, але це все ж новий товар'."""

    # ── Повторний аналіз після зміни типу: mergeємо, не перезатираємо ─────────
    reanalyze_part = ctx.user_data.pop("reanalyze_part", None)
    if reanalyze_part == "felge":
        raw_felge = data if data.get("_type") == "felge" else (data.get("felge") or {})
        existing  = ctx.user_data.setdefault("felge", {})
        for k, v in raw_felge.items():
            if v and not existing.get(k):
                existing[k] = v
        await _show_summary_with_confirm(msg, ctx)
        return ADD_CONFIRM
    if reanalyze_part == "reifen":
        raw_reifen = data if data.get("_type") == "reifen" else (data.get("reifen") or {})
        existing   = ctx.user_data.setdefault("vision", {})
        for k, v in raw_reifen.items():
            if v and not existing.get(k):
                existing[k] = v
        await _show_summary_with_confirm(msg, ctx)
        return ADD_CONFIRM

    _type = data.get("_type", "reifen")
    ctx.user_data["item_type"] = _type

    if _type == "felge":
        ctx.user_data["felge"] = data
        summary  = format_disk_summary(data)
        keyboard = confirm_keyboard(
            "✅ Зберегти диск",
            extra_row=[InlineKeyboardButton("📸 Нове фото", callback_data="confirm_retry")],
        )
        await msg.reply_text(
            f"🔩 *Знайдено диск:*\n\n{_meta_lines(ctx)}{summary}\n\n_Що робимо?_",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
        return ADD_CONFIRM

    if _type == "komplett":
        ctx.user_data["vision"] = data.get("reifen") or {}
        ctx.user_data["felge"]  = data.get("felge")  or {}
        summary  = format_komplett_summary(data)
        keyboard = confirm_keyboard()
        await msg.reply_text(
            f"🔄 *Знайдено комплект:*\n\n{_meta_lines(ctx)}{summary}\n\n_Дані вірні?_",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
        return ADD_CONFIRM

    ctx.user_data["vision"] = data
    summary  = format_tire_summary(data)
    keyboard = confirm_keyboard()
    await msg.reply_text(
        f"Знайдено:\n\n{_meta_lines(ctx)}{summary}\n\n_Дані вірні?_",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )
    return ADD_CONFIRM


async def analyze_more_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Кнопка 'Додати ще фото' — просто просимо надіслати."""
    query = update.callback_query
    await query.answer()
    n = len(ctx.user_data.get("photos_bytes", []))
    await query.edit_message_text(
        f"📸 *Надішли ще фото* _(вже є: {n})_\n\n"
        f"Найкраще — крупний план спиці зсередини де вибито IS/ET і J-маркування.",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Скасувати", callback_data="menu_back")]]),
    )
    return ADD_PHOTO_WAIT


async def add_confirm_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    item_type = ctx.user_data.get("item_type", "reifen")

    # ── Retry: надіслати інше фото ─────────────────────────────────────────────
    if query.data == "confirm_retry":
        ctx.user_data.pop("item_type",        None)
        ctx.user_data.pop("felge",            None)
        ctx.user_data.pop("photos_bytes",     None)
        ctx.user_data.pop("photo_bytes",      None)
        ctx.user_data.pop("detected_id",      None)
        ctx.user_data.pop("detected_quantity", None)
        ctx.user_data.pop("id_collision_ack", None)
        ctx.user_data.pop("id_match_ack",     None)
        ctx.user_data.pop("_pending_vision_data", None)
        await query.edit_message_text("📸 Надішли фото або /cancel", parse_mode="Markdown")
        return ADD_PHOTO

    # ── Змінити ID вручну ───────────────────────────────────────────────────
    if query.data == "confirm_edit_id":
        current = ctx.user_data.get("detected_id") or "—"
        ctx.user_data["edit_field"] = "__id__"
        await query.message.reply_text(
            f"🆔 *ID*\nЗараз: `{current}`\n\nВведи новий ID (тільки цифри):",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove(),
        )
        return ADD_EDIT_VALUE

    # ── Retry для конкретної частини після зміни типу ─────────────────────────
    if query.data == "confirm_retry_felge":
        ctx.user_data["reanalyze_part"] = "felge"
        n = len(ctx.user_data.get("photos_bytes", []))
        await query.message.reply_text(
            f"📸 Надішли ще фото для розпізнавання *диска* _(вже є: {n})_\n\n"
            f"Крупний план спиці зсередини (ET/IS, J, PCD) — найкраще.",
            parse_mode="Markdown",
            reply_markup=analyze_keyboard(n) if n else None,
        )
        return ADD_PHOTO_WAIT

    if query.data == "confirm_retry_reifen":
        ctx.user_data["reanalyze_part"] = "reifen"
        n = len(ctx.user_data.get("photos_bytes", []))
        await query.message.reply_text(
            f"📸 Надішли ще фото для розпізнавання *шини* _(вже є: {n})_",
            parse_mode="Markdown",
            reply_markup=analyze_keyboard(n) if n else None,
        )
        return ADD_PHOTO_WAIT

    # ── Вибір нового типу оголошення ──────────────────────────────────────────
    if query.data == "confirm_change_type":
        current_type = ctx.user_data.get("item_type", "reifen")
        await query.message.reply_text(
            f"🔄 *Оберіть тип оголошення*\n_(зараз: {_type_label(current_type)})_",
            parse_mode="Markdown",
            reply_markup=change_type_keyboard(current_type),
        )
        return ADD_CONFIRM

    # ── Підтвердити → валідація → до ціни ────────────────────────────────────
    if query.data in ("confirm_ok", "confirm_ok_force"):
        # Перевіряємо, що у компlett є дані диска
        if item_type == "komplett":
            felge = ctx.user_data.get("felge", {})
            if not any(felge.get(k) for k in ("pcd", "et", "zoll")):
                await query.message.reply_text(
                    "⚠️ *Комплект*: дані диска неповні _(PCD, ET, Zoll відсутні)_.\n"
                    "Заповни поля диска або зміни тип оголошення.",
                    parse_mode="Markdown",
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton("✏️ Заповнити диск", callback_data="confirm_edit_felge"),
                        InlineKeyboardButton("🔄 Змінити тип",    callback_data="confirm_change_type"),
                    ]]),
                )
                return ADD_CONFIRM

        # ── ID з картки/вручну вже є в базі → попереджаємо, не мовчки перезаписуємо
        detected_id = ctx.user_data.get("detected_id")
        if (
            query.data == "confirm_ok"
            and detected_id
            and not ctx.user_data.get("id_collision_ack")
        ):
            existing = get_tire_by_id(detected_id)
            if existing:
                await query.message.reply_text(
                    f"⚠️ ID *#{detected_id}* вже є в базі!\n\n"
                    f"Якщо збережеш під цим ID — з'явиться ДРУГИЙ рядок з тим самим "
                    f"номером (не перезапис існуючого запису). Змінити ID чи зберегти так?",
                    parse_mode="Markdown",
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton("🆔 Змінити ID",   callback_data="confirm_edit_id"),
                        InlineKeyboardButton("⚠️ Зберегти так", callback_data="confirm_ok_force"),
                    ]]),
                )
                return ADD_CONFIRM

        if query.data == "confirm_ok_force":
            ctx.user_data["id_collision_ack"] = True

        label = "диска" if item_type == "felge" else "товару"

        await query.edit_message_text("⏳ Рахую оцінку...")
        item = _build_valuation_item(ctx)
        valuation = await value_item_async(item)
        vs = valuation.get("valuation_summary") if valuation else None

        if vs and vs.get("estimated_target_price_eur") is not None:
            target = vs["estimated_target_price_eur"]
            vmin   = vs.get("estimated_min_price_eur")
            vmax   = vs.get("estimated_max_price_eur")
            # Ціле число без ".0", якщо дробова частина нульова — щоб у Preis
            # писалось "140", а не "140.0".
            target_str = str(int(target)) if float(target).is_integer() else str(target)
            ctx.user_data["suggested_price"] = target_str

            range_line = f"\n_Діапазон: {vmin}–{vmax}€_" if vmin is not None and vmax is not None else ""
            await query.message.reply_text(
                f"💰 *Автооцінка {label}: {target_str}€*{range_line}\n\n"
                f"Прийняти або введи свою ціну (тільки число, наприклад `140`):",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(f"✅ Прийняти {target_str}€", callback_data="price_accept")],
                    [InlineKeyboardButton("❌ Скасувати", callback_data="menu_back")],
                ]),
            )
        else:
            # Автооцінка не вдалась (немає comps / помилка Gemini) — не блокуємо
            # збереження лота, просимо ввести ціну вручну, як і раніше.
            await query.message.reply_text(
                f"💶 Автооцінка недоступна. Введи ціну {label} (тільки число, наприклад: `140`)",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("❌ Скасувати", callback_data="menu_back"),
                ]]),
            )
        return ADD_PRICE

    # ── Виправити: для komplett — питаємо шина / диск / тип ──────────────────
    if query.data == "confirm_edit":
        if item_type == "komplett":
            await query.message.reply_text(
                "Що виправити?",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("🏎 Шину", callback_data="confirm_edit_reifen"),
                    InlineKeyboardButton("🔩 Диск", callback_data="confirm_edit_felge"),
                    InlineKeyboardButton("🔄 Тип",  callback_data="confirm_change_type"),
                ]]),
            )
            return ADD_CONFIRM

        # reifen або felge — ReplyKeyboard з полями + кнопка зміни типу
        ctx.user_data["editing_part"] = item_type
        field_labels = DISK_FIELD_LABELS if item_type == "felge" else FIELD_LABELS
        labels = list(field_labels.values()) + [BTN_CHANGE_TYPE]
        rows   = [labels[i:i+2] for i in range(0, len(labels), 2)]
        await query.message.reply_text(
            "Яке поле виправити?",
            reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
        )
        return ADD_EDIT_FIELD

    if query.data == "confirm_edit_reifen":
        ctx.user_data["editing_part"] = "reifen"
        labels = list(FIELD_LABELS.values()) + [BTN_CHANGE_TYPE]
        rows   = [labels[i:i+2] for i in range(0, len(labels), 2)]
        await query.message.reply_text(
            "Яке поле *шини* виправити?",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
        )
        return ADD_EDIT_FIELD

    if query.data == "confirm_edit_felge":
        ctx.user_data["editing_part"] = "felge"
        labels = list(DISK_FIELD_LABELS.values()) + [BTN_CHANGE_TYPE]
        rows   = [labels[i:i+2] for i in range(0, len(labels), 2)]
        await query.message.reply_text(
            "Яке поле *диска* виправити?",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
        )
        return ADD_EDIT_FIELD

    return ADD_CONFIRM


async def change_type_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Обробляє вибір нового типу оголошення (type_reifen / type_komplett / type_felge)."""
    query = update.callback_query
    await query.answer()
    if not _is_allowed(update):
        return ConversationHandler.END

    new_type = query.data.replace("type_", "")   # reifen | komplett | felge
    old_type = ctx.user_data.get("item_type", "reifen")

    if new_type == old_type:
        await _show_summary_with_confirm(query.message, ctx)
        return ADD_CONFIRM

    # Зберігаємо поточні активні дані перед перемиканням
    current_vision = dict(ctx.user_data.get("vision", {}))
    current_felge  = dict(ctx.user_data.get("felge",  {}))

    # ── reifen → ??? ──────────────────────────────────────────────────────────
    if old_type == "reifen":
        if new_type == "komplett":
            # vision лишається; felge — з тіні або порожній
            ctx.user_data["felge"] = ctx.user_data.get("_prev_felge") or {}
        else:  # → felge
            ctx.user_data["_prev_vision"] = current_vision
            ctx.user_data.pop("vision", None)
            ctx.user_data["felge"] = ctx.user_data.get("_prev_felge") or {}

    # ── komplett → ??? ────────────────────────────────────────────────────────
    elif old_type == "komplett":
        if new_type == "reifen":
            ctx.user_data["_prev_felge"] = current_felge
            ctx.user_data.pop("felge", None)
        else:  # → felge
            ctx.user_data["_prev_vision"] = current_vision
            ctx.user_data.pop("vision", None)

    # ── felge → ??? ───────────────────────────────────────────────────────────
    elif old_type == "felge":
        if new_type == "reifen":
            ctx.user_data["_prev_felge"] = current_felge
            ctx.user_data.pop("felge", None)
            ctx.user_data["vision"] = ctx.user_data.get("_prev_vision") or {}
        else:  # → komplett
            ctx.user_data["vision"] = ctx.user_data.get("_prev_vision") or {}

    ctx.user_data["item_type"] = new_type

    # ── Перевіряємо, чи є потрібні дані після перемикання ────────────────────
    needs_felge  = new_type in ("komplett", "felge")
    needs_vision = new_type in ("komplett", "reifen")
    felge_empty  = not any(ctx.user_data.get("felge",  {}).get(k) for k in ("pcd", "et", "zoll"))
    vision_empty = not any(ctx.user_data.get("vision", {}).get(k) for k in ("marke", "modell", "grosse"))

    if needs_felge and felge_empty:
        await query.message.reply_text(
            f"🔄 Тип змінено на *{_type_label(new_type)}*.\n\n"
            f"Дані диска відсутні — що робимо?",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✏️ Заповнити вручну",        callback_data="confirm_edit_felge"),
                InlineKeyboardButton("📸 Зняти ще фото",           callback_data="confirm_retry_felge"),
            ]]),
        )
        return ADD_CONFIRM

    if needs_vision and vision_empty:
        await query.message.reply_text(
            f"🔄 Тип змінено на *{_type_label(new_type)}*.\n\n"
            f"Дані шини відсутні — що робимо?",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✏️ Заповнити вручну",        callback_data="confirm_edit_reifen"),
                InlineKeyboardButton("📸 Зняти ще фото",           callback_data="confirm_retry_reifen"),
            ]]),
        )
        return ADD_CONFIRM

    await _show_summary_with_confirm(query.message, ctx)
    return ADD_CONFIRM


async def add_edit_field(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END

    chosen_label  = update.message.text.strip()
    editing_part  = ctx.user_data.get("editing_part", "reifen")

    # Кнопка "🔄 Тип оголошення" — не є полем, обробляємо окремо
    if chosen_label == BTN_CHANGE_TYPE:
        current_type = ctx.user_data.get("item_type", "reifen")
        await update.message.reply_text(
            f"🔄 *Оберіть тип оголошення*\n_(зараз: {_type_label(current_type)})_",
            parse_mode="Markdown",
            reply_markup=change_type_keyboard(current_type),
        )
        return ADD_CONFIRM

    # Вибираємо словники залежно від типу (диск чи шина)
    if editing_part == "felge":
        field_labels = DISK_FIELD_LABELS
        field_hints  = DISK_FIELD_HINTS
        data_key     = "felge"
    else:
        field_labels = FIELD_LABELS
        field_hints  = FIELD_HINTS
        data_key     = "vision"

    field = next((k for k, v in field_labels.items() if v == chosen_label), None)
    if not field:
        labels = list(field_labels.values())
        rows   = [labels[i:i+2] for i in range(0, len(labels), 2)]
        await update.message.reply_text(
            "Оберіть поле зі списку 👇",
            reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
        )
        return ADD_EDIT_FIELD

    ctx.user_data["edit_field"] = field
    ctx.user_data["edit_data_key"] = data_key
    label   = field_labels[field]
    hints   = field_hints.get(field, [])
    current = ctx.user_data.get(data_key, {}).get(field) or "—"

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


async def add_edit_value(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END

    value = update.message.text.strip()
    if value == "✏️ Ввести своє":
        field        = ctx.user_data.get("edit_field", "")
        editing_part = ctx.user_data.get("editing_part", "reifen")
        field_labels = DISK_FIELD_LABELS if editing_part == "felge" else FIELD_LABELS
        label = field_labels.get(field, field)
        await update.message.reply_text(
            f"*{label}* — введи значення вручну:",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardRemove(),
        )
        return ADD_EDIT_VALUE

    field    = ctx.user_data.get("edit_field")

    if field == "__id__":
        raw = value.strip().lstrip("#")
        if not raw.isdigit():
            await update.message.reply_text(
                "Введи тільки цифри, наприклад: `1042`",
                parse_mode="Markdown",
            )
            return ADD_EDIT_VALUE
        ctx.user_data["detected_id"] = raw.zfill(4)
        ctx.user_data.pop("id_collision_ack", None)  # новий ID — перевіримо колізію заново
        logger.info(f"Edited ID вручну → '{ctx.user_data['detected_id']}'")
        await _show_summary_with_confirm(update.message, ctx)
        return ADD_CONFIRM

    if field == "__id_match__":
        raw = value.strip().lstrip("#")
        if not raw.isdigit():
            await update.message.reply_text(
                "Введи тільки цифри, наприклад: `1042`",
                parse_mode="Markdown",
            )
            return ADD_EDIT_VALUE
        new_id = raw.zfill(4)
        ctx.user_data["detected_id"] = new_id
        existing = get_tire_by_id(new_id)
        data = ctx.user_data.get("_pending_vision_data", {})
        if existing:
            return await _show_id_match(update.message, ctx, new_id, existing)
        ctx.user_data["id_match_ack"] = True
        return await _apply_vision_result(update.message, ctx, data)

    data_key = ctx.user_data.get("edit_data_key", "vision")
    if field:
        ctx.user_data.setdefault(data_key, {})[field] = md_escape(value)
        logger.info(f"Edited [{data_key}] '{field}' → '{value}'")

    await _show_summary_with_confirm(update.message, ctx)
    return ADD_CONFIRM


async def _show_summary_with_confirm(source, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    item_type = ctx.user_data.get("item_type", "reifen")

    if item_type == "felge":
        data    = ctx.user_data.get("felge", {})
        summary = format_disk_summary(data)
    elif item_type == "komplett":
        komplett_data = {
            "description": ctx.user_data.get("felge", {}).get("description"),
            "felge":  ctx.user_data.get("felge", {}),
            "reifen": ctx.user_data.get("vision", {}),
        }
        summary = format_komplett_summary(komplett_data)
    else:
        data    = ctx.user_data.get("vision", {})
        summary = format_tire_summary(data)

    keyboard = confirm_keyboard("✅ Вірно", save_data="confirm_ok")
    text = f"Оновлено:\n\n{_meta_lines(ctx)}{summary}\n\n_Дані вірні?_"
    if hasattr(source, "edit_message_text"):
        await source.edit_message_text(text, parse_mode="Markdown", reply_markup=keyboard)
    else:
        await source.reply_text(text, parse_mode="Markdown", reply_markup=keyboard)


async def add_price(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END

    price = update.message.text.strip().replace("€", "").replace(",", ".").strip()
    if not price.replace(".", "").isdigit():
        await update.message.reply_text("Введи тільки число, наприклад: `140`", parse_mode="Markdown")
        return ADD_PRICE

    ctx.user_data["price"] = price
    return await _ask_set_count(update.message, ctx)


async def add_price_accept_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Кнопка '✅ Прийняти {ціна}€' — використовує ціну з автооцінки замість ручного вводу."""
    query = update.callback_query
    await query.answer()
    if not _is_allowed(update):
        return ConversationHandler.END

    price = ctx.user_data.get("suggested_price")
    if not price:
        await query.message.reply_text(
            "⚠️ Оцінка вже не актуальна, введи ціну вручну (тільки число, наприклад `140`):"
        )
        return ADD_PRICE

    ctx.user_data["price"] = price
    await query.edit_message_text(f"💶 Ціна: *{price}€* ✅", parse_mode="Markdown")
    return await _ask_set_count(query.message, ctx)


async def add_set_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    if query.data == "set_CUSTOM":
        await query.edit_message_text("Введи кількість шин:")
        return ADD_SET

    set_count = query.data.replace("set_", "")
    await query.edit_message_text("⏳ Зберігаю в базу...")
    return await _save_tire(query, ctx, set_count)


async def add_set_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END
    await update.message.reply_text("⏳ Зберігаю в базу...")
    return await _save_tire(update, ctx, update.message.text.strip())


# ── _save_tire ────────────────────────────────────────────────────────────────
# Логіка збереження:
#   felge    → тільки в «Диски» (add_felgen), Tires НЕ чіпаємо
#   komplett → шина в Tires (add_tire), диск в «Диски» (add_felgen), той самий ID
#   reifen   → тільки в Tires (add_tire)

async def _save_tire(source, ctx: ContextTypes.DEFAULT_TYPE, set_count: str) -> int:
    item_type = ctx.user_data.get("item_type", "reifen")
    price     = ctx.user_data["price"]
    # photo_bytes — оригінал з телефону; готуємо для Cloudinary (HEIC→JPEG, resize)
    photo_b   = prepare_for_cloudinary(ctx.user_data["photo_bytes"])

    if hasattr(source, "edit_message_text"):
        await source.edit_message_text("⏳ Зберігаю...")
        chat_id = source.message.chat_id
        bot     = source.get_bot()
    else:
        await source.message.reply_text("⏳ Зберігаю...", reply_markup=ReplyKeyboardRemove())
        chat_id = source.message.chat_id
        bot     = source.message.get_bot()

    sheet   = _get_sheet()
    # Якщо ID розпізнано з картки в кадрі (або змінено вручну через "🆔 Змінити ID") —
    # використовуємо саме його замість автогенерації наступного номера.
    tire_id = ctx.user_data.get("detected_id") or get_next_id(sheet)

    # ── Тільки диск → зберігаємо виключно в «Диски» ──────────────────────────
    if item_type == "felge":
        felge = ctx.user_data.get("felge", {})

        felgen_data = {
            "felgen_marke":  felge.get("modell")  or "Felge",
            "felgen_modell": felge.get("pcd")     or "",
            "felgen_grosse": join_grosse(felge.get("grosse") or "", felge.get("zoll") or ""),
            "pcd":           felge.get("pcd")     or "",
            "et":            felge.get("et")      or "",
            "zoll":          felge.get("zoll")    or "",
            "dia":           felge.get("dia")     or "",
            "loecher":       felge.get("locher")  or "",
        }
        add_felgen(
            felgen_data=felgen_data,
            price=price,
            set_count=set_count,
            felgen_id=tire_id,
            comment=felge.get("description") or "",
        )
        photo_url, _cid = upload_quick_photo(photo_b, tire_id)
        add_photo(tire_id, "quick", photo_url, index=0)

        saved_id    = tire_id
        description = (
            f"Диск {felge.get('modell') or ''} | "
            f"PCD {felge.get('pcd') or '?'} | "
            f"ET{felge.get('et') or '?'} | "
            f"R{felge.get('zoll') or '?'} | "
            f"Ширина {felge.get('grosse') or '?'}"
        ).strip(" |")
        type_emoji = "🔩"

    # ── Комплект: шина в Tires + диск в «Диски», обидва з одним ID ───────────
    elif item_type == "komplett":
        vision = ctx.user_data.get("vision", {})
        felge  = ctx.user_data.get("felge",  {})

        # 1) Шина → Tires (передаємо тільки дані шини, без pcd/et/zoll)
        saved_id = add_tire(vision, price, set_count, tire_id=tire_id)

        # 2) Диск → «Диски» з тим самим ID
        felgen_data = {
            "felgen_marke":  felge.get("modell")  or "",
            "felgen_modell": felge.get("pcd")     or "",
            "felgen_grosse": join_grosse(felge.get("grosse") or "", felge.get("zoll") or ""),
            "pcd":           felge.get("pcd")     or "",
            "et":            felge.get("et")      or "",
            "zoll":          felge.get("zoll")    or "",
            "dia":           felge.get("dia")     or "",
            "loecher":       felge.get("locher")  or "",
        }
        add_felgen(
            felgen_data=felgen_data,
            price=price,
            set_count=set_count,
            felgen_id=saved_id,
            comment=f"Комплект з шиною #{saved_id}",
        )

        # 3) Підпис диска в колонку N (Felgen) таблиці Tires

        _disk_name = felge.get("modell") or "Диск"
        felgen_label = (
            f"{_disk_name} "
            f"PCD {felge.get('pcd') or '?'} "
            f"ET{felge.get('et') or '?'} "
            f"R{felge.get('zoll') or '?'}"
        )
        try:
            from config import COL_FELGEN
            cell = sheet.find(saved_id, in_column=3)  # колонка C = ID
            if cell:
                sheet.update_cell(cell.row, COL_FELGEN, felgen_label)
        except Exception as e:
            logger.warning(f"Не вдалось записати Felgen-підпис для {saved_id}: {e}")

        photo_url, _cid = upload_quick_photo(photo_b, saved_id)
        add_photo(saved_id, "quick", photo_url, index=0)

        description = (
            f"{vision.get('marke', '')} {vision.get('modell', '')} "
            f"{vision.get('grosse', '')} + "
            f"Диск PCD {felge.get('pcd') or '?'} "
            f"ET{felge.get('et') or '?'} R{felge.get('zoll') or '?'}"
        ).strip()
        type_emoji = "🔄"

    # ── Тільки шина → Tires ───────────────────────────────────────────────────
    else:
        vision = ctx.user_data.get("vision", {})

        saved_id        = add_tire(vision, price, set_count, tire_id=tire_id)
        photo_url, _cid = upload_quick_photo(photo_b, saved_id)
        add_photo(saved_id, "quick", photo_url, index=0)

        description = (
            f"{vision.get('marke', '')} {vision.get('modell', '')} {vision.get('grosse', '')}"
        ).strip()
        type_emoji = "🏎"

    is_last_in_batch = not ctx.user_data.get("batch_queue")
    await bot.send_message(
        chat_id=chat_id,
        text=(
            f"✅ *Товар #{saved_id} додано!*\n\n"
            f"{type_emoji} {description}\n"
            f"🔹 Ціна: {price}€ | {set_count}x\n"
            f"📸 Швидке фото збережено\n\n"
            f"Додати гарні фото: /addphoto {saved_id}"
        ),
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard() if is_last_in_batch else None,
    )
    return await _advance_batch_or_finish(bot, chat_id, ctx)

# ── /addphoto CONVERSATION ────────────────────────────────────────────────────

@auth
async def addphoto_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    text = "Введи ID товару (наприклад: `0021`)\n\n_/cancel — повернутись у меню_"
    args = ctx.args

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, parse_mode="Markdown")
        return GALLERY_ID

    if args:
        return await _gallery_start(update, ctx, args[0])

    await update.message.reply_text(text, parse_mode="Markdown")
    return GALLERY_ID


async def gallery_got_id(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END
    return await _gallery_start(update, ctx, update.message.text.strip())


async def _gallery_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE, raw_id: str) -> int:
    tire_id  = raw_id.strip().zfill(4)
    tire     = get_tire_by_id(tire_id) or get_felgen_by_id(tire_id)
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


async def gallery_got_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END

    tire_id = ctx.user_data.get("gallery_id")
    if not tire_id:
        return ConversationHandler.END

    msg = update.message
    if msg.document:
        tg_file = await msg.document.get_file()
    else:
        tg_file = await msg.photo[-1].get_file()
    photo_bytes = bytes(await tg_file.download_as_bytearray())
    idx          = ctx.user_data["gallery_start_index"] + len(ctx.user_data["gallery_new_urls"])
    url, _cid    = upload_gallery_photo(prepare_for_gallery(photo_bytes), tire_id, idx)
    add_photo(tire_id, "gallery", url, index=idx)
    ctx.user_data["gallery_new_urls"].append(url)

    await update.message.reply_text(
        f"✅ Фото {idx} збережено. Надішли ще або завершуй:",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Завершити", callback_data="done_gallery")]]),
    )
    return GALLERY_WAIT


async def gallery_done(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END

    if update.callback_query:
        await update.callback_query.answer()
        reply_func = update.callback_query.message.reply_text
    else:
        reply_func = update.message.reply_text

    tire_id  = ctx.user_data.get("gallery_id")
    new_urls = ctx.user_data.get("gallery_new_urls", [])

    if not new_urls:
        await reply_func("Жодного фото не надіслано.", reply_markup=main_menu_keyboard())
        return ConversationHandler.END

    total = photos_gallery_count(tire_id)
    await reply_func(
        f"✅ *{len(new_urls)} фото додано* для ID {tire_id}\n"
        f"Всього в галереї: {total}\n\n"
        f"Готуємо пост: /post {tire_id}",
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard(),
    )
    ctx.user_data.clear()
    return ConversationHandler.END

# ── /importphoto CONVERSATION ────────────────────────────────────────────────
# Завантаження існуючих фото з телефону для вже існуючої шини.
# Перше фото → quick (головне), решта → галерея. /done — завершити.

@auth
async def importphoto_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    text = (
        "📥 *Імпорт фото для існуючої шини*\n\n"
        "Введи ID товару (наприклад: `0021`)\n\n"
        "_/cancel — повернутись у меню_"
    )
    args = ctx.args
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, parse_mode="Markdown")
        return IMPORT_ID

    if args:
        return await _import_got_id(update, ctx, args[0])

    await update.message.reply_text(text, parse_mode="Markdown")
    return IMPORT_ID


async def import_got_id_msg(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END
    return await _import_got_id(update, ctx, update.message.text.strip())


async def _import_got_id(update: Update, ctx: ContextTypes.DEFAULT_TYPE, raw_id: str) -> int:
    tire_id = raw_id.strip().zfill(4)
    tire    = get_tire_by_id(tire_id) or get_felgen_by_id(tire_id)
    msg     = update.message or update.callback_query.message

    if not tire:
        await msg.reply_text(
            f"❌ Товар *{tire_id}* не знайдено. Спробуй інший ID або /cancel",
            parse_mode="Markdown",
        )
        return IMPORT_ID

    existing_gallery = photos_gallery_count(tire_id)
    ctx.user_data["import_id"]          = tire_id
    ctx.user_data["import_quick_done"]  = False
    ctx.user_data["import_gallery_idx"] = existing_gallery + 1
    ctx.user_data["import_new_urls"]    = []

    has_quick = bool(get_quick_url(tire_id))
    if has_quick:
        await msg.reply_text(
            f"📸 *ID {tire_id}* вже має головне фото.\n\n"
            f"Надішли фото — вони підуть у *галерею* _(вже є: {existing_gallery})_\n"
            f"/done — завершити",
            parse_mode="Markdown",
        )
        ctx.user_data["import_quick_done"] = True
        return IMPORT_GALLERY

    await msg.reply_text(
        f"📸 *ID {tire_id}* — імпорт фото\n\n"
        f"Надішли *перше фото* — воно стане *головним* (quick).\n"
        f"_(галерея: {existing_gallery} фото)_",
        parse_mode="Markdown",
    )
    return IMPORT_QUICK


async def import_got_quick(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Перше фото → quick. Тільки HEIC→JPEG, без ресайзу та змін."""
    if not _is_allowed(update):
        return ConversationHandler.END

    tire_id = ctx.user_data.get("import_id")
    msg = update.message

    if msg.document:
        tg_file = await msg.document.get_file()
    else:
        tg_file = await msg.photo[-1].get_file()

    photo_bytes = bytes(await tg_file.download_as_bytearray())
    url, _ = upload_quick_photo(prepare_for_gallery(photo_bytes), tire_id)
    add_photo(tire_id, "quick", url, index=0)
    ctx.user_data["import_quick_done"] = True

    await msg.reply_text(
        f"✅ *Головне фото збережено!*\n\n"
        f"Тепер надсилай фото для *галереї* або завершуй:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Завершити", callback_data="done_import")]]),
    )
    return IMPORT_GALLERY


async def import_got_gallery(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Наступні фото → галерея. Тільки HEIC→JPEG, без ресайзу та змін."""
    if not _is_allowed(update):
        return ConversationHandler.END

    tire_id = ctx.user_data.get("import_id")
    msg = update.message

    if msg.document:
        tg_file = await msg.document.get_file()
    else:
        tg_file = await msg.photo[-1].get_file()

    photo_bytes = bytes(await tg_file.download_as_bytearray())
    idx      = ctx.user_data["import_gallery_idx"] + len(ctx.user_data["import_new_urls"])
    url, _   = upload_gallery_photo(prepare_for_gallery(photo_bytes), tire_id, idx)
    add_photo(tire_id, "gallery", url, index=idx)
    ctx.user_data["import_new_urls"].append(url)

    await msg.reply_text(
        f"✅ Фото {idx} збережено. Надішли ще або завершуй:",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Завершити", callback_data="done_import")]]),
    )
    return IMPORT_GALLERY


async def import_done(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END

    if update.callback_query:
        await update.callback_query.answer()
        reply_func = update.callback_query.message.reply_text
    else:
        reply_func = update.message.reply_text

    tire_id   = ctx.user_data.get("import_id")
    new_urls  = ctx.user_data.get("import_new_urls", [])
    has_quick = ctx.user_data.get("import_quick_done", False)

    parts = []
    if has_quick:
        parts.append("🖼 Головне фото: збережено")
    if new_urls:
        parts.append(f"🖼 Галерея: додано {len(new_urls)} фото")

    if not parts:
        await reply_func(
            "⚠️ Жодного фото не надіслано.",
            reply_markup=main_menu_keyboard(),
        )
        ctx.user_data.clear()
        return ConversationHandler.END

    total = photos_gallery_count(tire_id)
    await reply_func(
        f"✅ *Імпорт завершено для ID {tire_id}*\n\n"
        + "\n".join(parts) + "\n"
        f"Всього в галереї: {total}\n\n"
        f"Готуємо пост: /post {tire_id}",
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard(),
    )
    ctx.user_data.clear()
    return ConversationHandler.END


# ── /process CONVERSATION ─────────────────────────────────────────────────────

@auth
async def process_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    ctx.user_data["process_count"] = 0
    text = (
        "🖼 *Обробка фото для Kleinanzeigen*\n\n"
        "Надсилай фото одне за одним — отримаєш назад *1600×1200 JPEG*.\n\n"
        "⚠️ _Для збереження якості надсилай як_ *файл* _(Document), не як звичайне фото_\n\n"
        "/done — завершити"
    )
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, parse_mode="Markdown")
    return PROCESS_WAIT


async def process_got_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END

    await update.message.reply_text("⚙️ Обробляю...")
    photo_file  = await update.message.photo[-1].get_file()
    photo_bytes = bytes(await photo_file.download_as_bytearray())
    return await _send_processed(update.message, ctx, photo_bytes)


async def process_got_document(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END

    doc = update.message.document
    if not doc or not doc.mime_type or not doc.mime_type.startswith("image/"):
        await update.message.reply_text("❌ Це не зображення. Надішли фото як файл (Document).")
        return PROCESS_WAIT

    await update.message.reply_text("⚙️ Обробляю...")
    doc_file    = await doc.get_file()
    photo_bytes = bytes(await doc_file.download_as_bytearray())
    return await _send_processed(update.message, ctx, photo_bytes)


async def _send_processed(msg, ctx: ContextTypes.DEFAULT_TYPE, photo_bytes: bytes) -> int:
    result = process_photo_bytes(photo_bytes)
    if not result:
        await msg.reply_text("❌ Не вдалось обробити фото. Спробуй ще.")
        return PROCESS_WAIT

    n = ctx.user_data.get("process_count", 0) + 1
    ctx.user_data["process_count"] = n
    await msg.reply_document(
        document=result,
        filename=f"photo_{n}_1600x1200.jpg",
        caption=f"✅ Фото {n} · 1600×1200 · JPEG\n_/done — завершити_",
        parse_mode="Markdown",
    )
    return PROCESS_WAIT


async def process_done(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    n = ctx.user_data.get("process_count", 0)
    ctx.user_data.clear()
    await update.message.reply_text(
        f"✅ *Готово!* Оброблено фото: {n}\n"
        f"Тепер завантажуй на Kleinanzeigen 🚀",
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard(),
    )
    return ConversationHandler.END

# ── Прямі команди ─────────────────────────────────────────────────────────────

@auth
async def cmd_list(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    tires = get_recent_tires(10)
    if not tires:
        await update.message.reply_text("Таблиця порожня.")
        return
    lines = ["*Останні товари:*\n"]
    for t in tires:
        lines.append(
            f"🔹 *{md_escape(str(t.get('ID', '?')))}* — {md_escape(str(t.get('Marke', '')))} {md_escape(str(t.get('Modell', '')))} "
            f"{md_escape(str(t.get('Größe', '')))} | {md_escape(str(t.get('Preis', '')))} | {md_escape(str(t.get('Status', '')))}"
        )
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown", reply_markup=back_keyboard())


@auth
async def cmd_info(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not ctx.args:
        await update.message.reply_text("Використання: /info 0021")
        return
    tire_id     = ctx.args[0].strip().zfill(4)
    tire        = get_tire_by_id(tire_id)
    if not tire:
        await update.message.reply_text(f"❌ Товар {tire_id} не знайдено.")
        return
    quick_url   = get_quick_url(tire_id)
    gallery_cnt = photos_gallery_count(tire_id)
    photo_line  = f"🔗 [Quick photo]({quick_url})" if quick_url else "📷 Фото відсутнє"
    await update.message.reply_text(
        f"*ID {md_escape(str(tire['id']))}* — {md_escape(str(tire['status']))}\n"
        f"🔹 {md_escape(str(tire['marke']))} {md_escape(str(tire['modell']))} {md_escape(str(tire['grosse']))}\n"
        f"🔹 DOT: {md_escape(str(tire['dot']))} | {md_escape(str(tire['saison']))} | {md_escape(str(tire['set']))}x\n"
        f"🔹 Профіль: {md_escape(str(tire['profil_mm']))} мм | LI: {md_escape(str(tire['belastung']))} | SI: {md_escape(str(tire['geschw']))}\n"
        f"🔹 Стан: {md_escape(str(tire['comment']))}\n"
        f"🔹 Ціна: {md_escape(str(tire['preis']))}\n"
        f"📸 Галерея: {gallery_cnt} фото\n"
        f"{photo_line}",
        parse_mode="Markdown",
        disable_web_page_preview=False,
        reply_markup=back_keyboard(),
    )


@auth
async def cmd_post(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not ctx.args:
        await update.message.reply_text("Використання: /post 0021")
        return
    await _do_post_by_id(update.message, ctx.args[0])


@auth
async def cmd_find(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = " ".join(ctx.args) if ctx.args else ""
    if not query:
        await update.message.reply_text(
            "🔍 *Пошук шин*\n\nВикористання:\n`/find 225/45 R17`\n`/find Michelin зима`",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard(),
        )
        return
    await _do_find(update.message, query)


@auth
async def cmd_car(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = " ".join(ctx.args) if ctx.args else ""
    if not query:
        await update.message.reply_text(
            "🚗 *Пошук по авто*\n\nВикористання:\n`/car Golf 7`\n`/car BMW 3er E46`",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard(),
        )
        return
    await _do_car(update.message, query)


@auth
async def cmd_fitment(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    raw = " ".join(ctx.args) if ctx.args else ""
    if not raw:
        await update.message.reply_text(
            "🔩 *Перевірка диска*\n\nВикористання:\n`/fitment 5x112 ET40 R18`",
            parse_mode="Markdown",
        )
        return
    await _do_fitment(update.message, raw)


@auth
async def cmd_process(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not ctx.args:
        await update.message.reply_text("Використання: /process 0021")
        return
    tire_id = ctx.args[0].strip().zfill(4)
    urls    = get_gallery_urls(tire_id)
    if not urls:
        await update.message.reply_text(
            f"❌ Немає gallery-фото для ID {tire_id}.\n"
            f"Спочатку додай: /addphoto {tire_id}"
        )
        return

    await update.message.reply_text(
        f"⚙️ Обробляю {len(urls)} фото для ID {tire_id}...\n_(crop 4:3 → 1600×1200)_",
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
        f"✅ Готово: {ok}/{len(urls)} фото оброблено.\nЗбережи і завантажуй на Kleinanzeigen.",
        reply_markup=main_menu_keyboard(),
    )

# ── Наліпки: принтер ─────────────────────────────────────────────────────────

def _print_png(png_path: str, printer_name: str | None = None) -> None:
    import platform
    import subprocess
    system = platform.system()
    if system in ("Darwin", "Linux"):
        cmd = ["lp", png_path]
        if printer_name:
            cmd += ["-d", printer_name]
        subprocess.run(cmd, check=True)
    elif system == "Windows":
        import win32api
        import win32print
        printer = printer_name or win32print.GetDefaultPrinter()
        win32api.ShellExecute(0, "printto", png_path, f'"{printer}"', ".", 0)
    else:
        raise OSError(f"Непідтримувана ОС: {system}")


@auth
async def cmd_print(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not ctx.args:
        await update.message.reply_text(
            "🖨 *Друк наліпки*\n\nВикористання:\n`/print 0054`",
            parse_mode="Markdown",
        )
        return
    tire_id = ctx.args[0].strip().zfill(4)
    tire    = get_tire_by_id(tire_id)
    if not tire:
        await update.message.reply_text(f"❌ Шину *#{tire_id}* не знайдено.", parse_mode="Markdown")
        return

    await update.message.reply_text("🖨 Генерую та відправляю на принтер...")
    try:
        png_path = _sticker_gen.generate(StickerTire.from_dict(tire))
        _print_png(png_path)
        os.unlink(png_path)
        await update.message.reply_text(
            f"✅ *#{tire_id} надіслано на принтер!*",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard(),
        )
    except Exception as e:
        logger.error(f"Print error: {e}", exc_info=True)
        await update.message.reply_text(f"❌ Помилка друку: {e}", reply_markup=back_keyboard())

# ── Спеціальні callbacks ──────────────────────────────────────────────────────

async def post_nophoto_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not _is_allowed(update):
        return
    tire_id = query.data.replace("post_nophoto_", "").zfill(4)
    tire    = get_tire_by_id(tire_id)
    if not tire:
        await query.message.reply_text(f"❌ Товар #{tire_id} не знайдено.")
        return
    await query.message.reply_text("✍️ Генерую текст посту...")
    post_text = generate_kleinanzeigen_post(tire)
    await query.message.reply_text(f"```\n{post_text}\n```", parse_mode="Markdown")
    await query.message.reply_text(
        f"✅ Пост для *#{tire_id}* готовий _(без фото)_",
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard(),
    )


async def print_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not _is_allowed(update):
        return
    tire_id = query.data.replace("print_", "").zfill(4)
    tire    = get_tire_by_id(tire_id)
    if not tire:
        await query.message.reply_text(f"❌ Шину #{tire_id} не знайдено.")
        return

    await query.message.reply_text("🖨 Відправляю на принтер...")
    try:
        png_path = _sticker_gen.generate(StickerTire.from_dict(tire))
        _print_png(png_path)
        os.unlink(png_path)
        await query.message.reply_text(
            f"✅ *Наліпка #{tire_id} надіслана на принтер!*\n"
            f"Kyocera FS-1030D · A4 · 4×A6",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🏷 Ще наліпку", callback_data="menu_sticker"),
                InlineKeyboardButton("◀️ Меню",        callback_data="menu_back"),
            ]]),
        )
    except Exception as e:
        logger.error(f"Print error: {e}", exc_info=True)
        await query.message.reply_text(f"❌ Помилка друку: {e}", reply_markup=back_keyboard())

async def cancel_via_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Вихід з будь-якого стану через кнопку ◀️ Меню."""
    query = update.callback_query
    await query.answer()
    ctx.user_data.clear()
    await show_main_menu(update, "🚗 *CarWheel Bot*\nОберіть дію:")
    return ConversationHandler.END


async def cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Вихід з будь-якого стану через /cancel або /menu."""
    ctx.user_data.clear()
    await update.message.reply_text(
        "↩️ Скасовано.",
        reply_markup=ReplyKeyboardRemove(),
    )
    await update.message.reply_text(
        "🚗 *CarWheel Bot*\nОберіть дію:",
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard(),
    )
    return ConversationHandler.END


async def cmd_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Команда /menu — скинути стан і показати головне меню (поза розмовами)."""
    if not _is_allowed(update):
        return
    ctx.user_data.clear()
    await update.message.reply_text(
        "🚗 *CarWheel Bot*\nОберіть дію:",
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard(),
    )

# ── Error handler ─────────────────────────────────────────────────────────────

async def error_handler(update: object, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    err = ctx.error
    if isinstance(err, (NetworkError, TimedOut)):
        logger.warning(f"Мережева помилка (ігнорується): {err}")
        return
    logger.error("Необроблена помилка:", exc_info=err)

    # БЕЗ цього людина бачить лише "кнопка не відповідає" — помилка йде
    # тільки в лог, а в чат нічого не приходить, і незрозуміло, чи взагалі
    # щось відбулося. Повідомляємо хоча б загальним текстом.
    chat = getattr(update, "effective_chat", None)
    if chat is not None:
        try:
            await ctx.bot.send_message(
                chat_id=chat.id,
                text="❌ Сталася помилка під час обробки. Спробуй ще раз або /cancel.",
            )
        except Exception:
            pass

# ── main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    async def _on_started(app: Application) -> None:
        logger.info(f"✅ CarWheel Bot started (@{app.bot.username})")

    # concurrent_updates=True — БЕЗ цього PTB обробляє updates ОДИН ЗА ОДНИМ
    # по всьому боту (навіть з різних чатів): поки триває аналіз фото одного
    # користувача (~10-30с на Gemini-виклик), усі інші апдейти буквально
    # чекають у черзі. Це, ймовірно, головна причина "5 хвилин" — не сама
    # робота повільна, а черга.
    app = (
        Application.builder()
        .token(TELEGRAM_BOT_TOKEN)
        .concurrent_updates(20)
        .post_init(_on_started)
        .build()
    )

    # ── Conversation: /add ────────────────────────────────────────────────────
    add_conv = ConversationHandler(
        entry_points=[
            CommandHandler("add",       add_start),
            CallbackQueryHandler(add_start, pattern="^menu_add$"),
            CommandHandler("addbatch",  batch_start),
            CallbackQueryHandler(batch_start, pattern="^menu_addbatch$"),
        ],
        states={
            ADD_PHOTO: [
                MessageHandler(filters.PHOTO, add_got_photo),
                MessageHandler(filters.Document.IMAGE, add_got_photo),
            ],
            ADD_PHOTO_WAIT: [
                MessageHandler(filters.PHOTO, add_more_photo),
                MessageHandler(filters.Document.IMAGE, add_more_photo),
                CallbackQueryHandler(analyze_now_callback,  pattern="^analyze_now$"),
                CallbackQueryHandler(analyze_more_callback, pattern="^analyze_more$"),
            ],
            BATCH_COLLECT: [
                MessageHandler(filters.PHOTO, batch_got_photo),
                MessageHandler(filters.Document.IMAGE, batch_got_photo),
                CommandHandler("done", batch_done),
            ],
            ADD_ID_MATCH: [
                CallbackQueryHandler(add_id_match_callback, pattern="^idmatch_"),
            ],
            ADD_CONFIRM:    [
                CallbackQueryHandler(add_confirm_callback,  pattern="^confirm_"),
                CallbackQueryHandler(change_type_callback,  pattern="^type_"),
            ],
            ADD_EDIT_FIELD: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_edit_field)],
            ADD_EDIT_VALUE: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_edit_value)],
            ADD_PRICE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_price),
                CallbackQueryHandler(add_price_accept_callback, pattern="^price_accept$"),
            ],
            ADD_SET: [
                CallbackQueryHandler(add_set_callback, pattern="^set_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_set_text),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel),
            CommandHandler("menu",   cancel),
            CallbackQueryHandler(cancel_via_menu, pattern="^menu_back$"),
        ],
        name="add_tire",
        per_message=False,
    )

    # ── Conversation: /addphoto ───────────────────────────────────────────────
    gallery_conv = ConversationHandler(
        entry_points=[
            CommandHandler("addphoto",  addphoto_start),
            CallbackQueryHandler(addphoto_start, pattern="^menu_addphoto$"),
        ],
        states={
            GALLERY_ID:   [MessageHandler(filters.TEXT & ~filters.COMMAND, gallery_got_id)],
            GALLERY_WAIT: [
                MessageHandler(filters.PHOTO | filters.Document.IMAGE, gallery_got_photo),
                CommandHandler("done",        gallery_done),
                CallbackQueryHandler(gallery_done, pattern="^done_gallery$"),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel),
            CommandHandler("menu",   cancel),
            CallbackQueryHandler(cancel_via_menu, pattern="^menu_back$"),
        ],
        name="add_gallery",
        per_message=False,
    )

    # ── Conversation: /process (інтерактивна обробка фото) ────────────────────
    process_conv = ConversationHandler(
        entry_points=[
            CommandHandler("process",   process_start),
            CallbackQueryHandler(process_start, pattern="^menu_process$"),
        ],
        states={
            PROCESS_WAIT: [
                MessageHandler(filters.PHOTO,               process_got_photo),
                MessageHandler(filters.Document.IMAGE,      process_got_document),
                CommandHandler("done",                      process_done),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel),
            CommandHandler("menu",   cancel),
            CallbackQueryHandler(cancel_via_menu, pattern="^menu_back$"),
        ],
        name="process_photos",
        per_user=True,
        per_message=False,
    )

    # ── Conversation: /importphoto ────────────────────────────────────────────
    import_conv = ConversationHandler(
        entry_points=[
            CommandHandler("importphoto", importphoto_start),
        ],
        states={
            IMPORT_ID: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, import_got_id_msg),
            ],
            IMPORT_QUICK: [
                MessageHandler(filters.PHOTO | filters.Document.IMAGE, import_got_quick),
            ],
            IMPORT_GALLERY: [
                MessageHandler(filters.PHOTO | filters.Document.IMAGE, import_got_gallery),
                CommandHandler("done", import_done),
                CallbackQueryHandler(import_done, pattern="^done_import$"),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel),
            CommandHandler("menu",   cancel),
            CallbackQueryHandler(cancel_via_menu, pattern="^menu_back$"),
        ],
        name="import_photos",
        per_message=False,
    )

    # ── Conversations (реєструємо ПЕРШИМИ, щоб перехоплювали свої callback/команди) ──
    app.add_handler(add_conv)
    app.add_handler(gallery_conv)
    app.add_handler(import_conv)
    app.add_handler(process_conv)

    # ── Глобальні callbacks (лише після conversations) ────────────────────────
    app.add_handler(CallbackQueryHandler(
        menu_callback,
        pattern="^menu_(list|back|find|car|fitment|post|stock|sticker|info|value)$",
    ))
    app.add_handler(CallbackQueryHandler(info_callback,         pattern="^info_(notbot|nophoto)$"))
    app.add_handler(CallbackQueryHandler(print_callback,        pattern=r"^print_\d+$"))
    app.add_handler(CallbackQueryHandler(post_nophoto_callback, pattern=r"^post_nophoto_"))

    # ── Команди ───────────────────────────────────────────────────────────────
    app.add_handler(CommandHandler("start",       cmd_start))
    app.add_handler(CommandHandler("menu",        cmd_menu))
    app.add_handler(CommandHandler("list",        cmd_list))
    app.add_handler(CommandHandler("info",        cmd_info))
    app.add_handler(CommandHandler("post",        cmd_post))
    app.add_handler(CommandHandler("find",        cmd_find))
    app.add_handler(CommandHandler("car",         cmd_car))
    app.add_handler(CommandHandler("fitment",     cmd_fitment))
    app.add_handler(CommandHandler("print",       cmd_print))
    app.add_handler(CommandHandler("importphoto", importphoto_start))

    # ── Текстовий диспетчер (меню-режими) ────────────────────────────────────
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & filters.User(ALLOWED_USER_IDS),
            awaiting_text_handler,
        ),
        group=2,
    )

    app.add_error_handler(error_handler)

    # run_polling() керує asyncio event loop'ом ЦІЛКОМ САМ (створює його,
    # реєструє signal handlers, закриває при виході) — його не можна
    # викликати повторно в тому ж процесі: друга спроба падає з
    # "Event loop is closed", бо перша вже закрила той loop.
    # Тому ретраїмо ОКРЕМО, до run_polling(): невеликий Bot.initialize()
    # у власному короткому asyncio.run(), і лише після успіху — сам polling,
    # рівно один раз.
    async def _wait_for_telegram(max_attempts: int = 5) -> None:
        for attempt in range(1, max_attempts + 1):
            probe = Bot(token=TELEGRAM_BOT_TOKEN)
            try:
                logger.info(f"Підключаюсь до Telegram (спроба {attempt}/{max_attempts})...")
                await probe.initialize()
                await probe.shutdown()
                return
            except (NetworkError, TimedOut) as e:
                if attempt == max_attempts:
                    logger.error(f"Не вдалось підключитись до Telegram після {max_attempts} спроб: {e}")
                    raise
                wait = min(10 * attempt, 60)
                logger.warning(
                    f"Немає з'єднання з Telegram (спроба {attempt}/{max_attempts}): {e} "
                    f"— повтор через {wait}с"
                )
                await asyncio.sleep(wait)

    # ВАЖЛИВО: ApplicationBuilder().build() (вище) вже створив внутрішні
    # asyncio-об'єкти (Queue, Event тощо), і на Python 3.9 вони прив'язані
    # саме до того loop'а, який був "поточним" на момент build().
    #
    # asyncio.run() створює й ЗАКРИВАЄ окремий новий loop — після нього
    # run_polling() лишається без loop'а ("Event loop is closed" /
    # "There is no current event loop").
    #
    # А ручне asyncio.new_event_loop() теж не підходить: це ІНШИЙ loop,
    # ніж той, до якого вже прив'язані об'єкти з build() — тому пізніше
    # падає "got Future attached to a different loop".
    #
    # Правильно — взяти вже існуючий (той самий) loop і використати
    # його і для проби, і для run_polling(), нічого не закриваючи.
    loop = asyncio.get_event_loop()
    loop.run_until_complete(_wait_for_telegram())

    app.run_polling(
        drop_pending_updates=True,
        allowed_updates=Update.ALL_TYPES,
    )


if __name__ == "__main__":
    main()
```


## app/vision.py
```python
"""
vision.py — Аналізатор коліс/шин через Gemini Vision.

Архітектура (3 етапи):
  Етап 1 — gemini-2.5-flash читає 1–4 зображення і описує все у вільному тексті
            (без response_schema — модель не перестраховується і не ставить null)
  Етап 2 — gemini-2.5-flash парсить текст у JSON за схемою
            (без зображення — швидко, точно, без таймаутів)
  Етап 3 — Python-валідатор + wheel_database lookup:
            • виправляє ET/IS regex
            • узгоджує locher vs pcd
            • якщо pcd=null але є locher+zoll → шукає кандидатів у wheel_database

  Обидва Gemini-виклики виконуються через asyncio.to_thread (щоб синхронний
  gRPC-виклик не блокував event loop бота) і мають повторні спроби при
  тимчасових помилках API (504/503/500/429). Якщо Етап 2 остаточно провалюється
  після повторів — результат Етапу 1 НЕ викидається: спрацьовує regex-фолбек,
  який витягує ET/PCD/locher/zoll прямо з вільного тексту.

  analyze_tire_photo_pro() — те саме але через gemini-2.5-pro (повільно, зате точно).
  Викликається вручну через кнопку "🧠 Передумати Pro" в боті.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import io
from typing import Any

import google.generativeai as genai
from google.api_core.exceptions import (
    DeadlineExceeded,
    InternalServerError,
    ResourceExhausted,
    ServiceUnavailable,
)
from PIL import Image

from config import GEMINI_API_KEY

logger = logging.getLogger(__name__)

genai.configure(api_key=GEMINI_API_KEY)

# Flash — швидкий аналіз зображення (за замовчуванням)
_model_vision = genai.GenerativeModel("gemini-2.5-flash")
# Pro — точний аналіз (викликається вручну через кнопку)
_model_vision_pro = genai.GenerativeModel("gemini-2.5-pro")
# Flash — для парсингу тексту в JSON (швидко, без зображення)
_model_parse  = genai.GenerativeModel("gemini-2.5-flash")

# ── Response Schema ───────────────────────────────────────────────────────────
# nullable: true обов'язковий для полів де дані можуть бути відсутні на фото.
# Без цього модель заповнює порожні поля вигаданими даними замість null.

_NULLABLE_STR = {"type": "string", "nullable": True}

_RESPONSE_SCHEMA = {
    "type": "object",
    "required": [
        "step1_count_holes_strictly",
        "step2_raw_markings_scan",
        "step3_final_reasoning",
        "type",
    ],
    "properties": {
        # ── Обов'язкові кроки мислення (chain-of-thought) ─────────────────────
        "step1_count_holes_strictly": {
            "type": "string",
            "description": (
                "КРОК 1 — ПІДРАХУНОК ОТВОРІВ. "
                "Знайди геометричний центр диска. Окресли уявне коло кріпильних отворів. "
                "Перелічи кожне гніздо ОКРЕМО: 'Гніздо 1: є, Гніздо 2: є...' "
                "Якщо знімок з тильного боку — рахуй круглі ПРИЛИВИ (опуклості) навколо ЦО. "
                "Запиши підсумок: 'Усього нарахував: N отворів'."
            ),
        },
        "step2_raw_markings_scan": {
            "type": "string",
            "description": (
                "КРОК 2 — СКАНУВАННЯ МІКРОМАРКУВАННЯ. "
                "Проскануй ВСІ поверхні на предмет вибитих/надрукованих символів. "
                "Шукай ТОЧНО: "
                "(a) KBA-номер: 5-значне число (наприклад 47111); "
                "(b) OEM парт-номер: 7-8 цифр (BMW: 6775596); "
                "(c) Виліт: шаблон IS##, IS ##, ET##, ET ## (IS46, IS 46, ET35 — все одне); "
                "(d) Ширина ободу: N J або N 1/2 J (6J, 6.5J, 6 1/2J); "
                "(e) Розболтовка, якщо вибита: NxMMM (5x112, 4x100); "
                "(f) Діаметр: шаблон Rdd або dd (R16, 16). "
                "Виписуй СИРИЙ ТЕКСТ як є на фото. Якщо нічого не знайшов — пиши 'Маркування не видно'."
            ),
        },
        "step3_final_reasoning": {
            "type": "string",
            "description": (
                "КРОК 3 — ФІНАЛЬНЕ ЗІСТАВЛЕННЯ. "
                "Зістав Крок 1 і Крок 2: "
                "1) Кількість отворів з Кроку 1 має відповідати числу перед 'x' у PCD. "
                "2) Якщо знайшов 'IS46' або 'ET46' — et='46', якщо не знайшов — et=null. "
                "3) PCD вгадувати лише за логотипом не варто — тільки якщо вибита на фото. "
                "Якщо KBA/OEM є — зазнач, яке PCD/DIA звідти отримав. "
                "Якщо нічого — пиши 'PCD не підтверджено, ставлю null'."
            ),
        },

        # ── Тип об'єкта ───────────────────────────────────────────────────────
        "type": {
            "type": "string",
            "enum": ["reifen", "felge", "komplett"],
            "description": "Тип: reifen=тільки шина, felge=тільки диск, komplett=диск зі встановленою шиною",
        },
        # ── Поля для ШИНИ (type=reifen) ───────────────────────────────────────
        "marke":     {**_NULLABLE_STR, "description": "Бренд шини (Continental, Michelin...)"},
        "modell":    {**_NULLABLE_STR, "description": "Модель шини АБО маркування диска"},
        "grosse":    {**_NULLABLE_STR, "description": "Шина: ширина/профіль без діаметру (195/55). Диск: ширина ободу (6.5J, 7J)"},
        "felgentyp": {**_NULLABLE_STR, "description": "Тільки для шини: діаметр (R16, R17...)"},
        "dot":       {**_NULLABLE_STR, "description": "DOT-код: останні 4 цифри (2318 = 23-й тиждень 2018р)"},
        "saison": {
            "type": "string",
            "nullable": True,
            "enum": ["Sommer", "Winter", "Ganzjahres"],
            "description": "Сезон за малюнком протектора: M+S/сніжинка=Winter, без=Sommer",
        },
        "profil_mm": {**_NULLABLE_STR, "description": "Залишок протектора в мм (якщо видно на глибиномірі або індикаторі)"},
        "belastung": {**_NULLABLE_STR, "description": "Load index (91, 94, 96...)"},
        "geschw":    {**_NULLABLE_STR, "description": "Speed index (H, V, W, Y...)"},

        # ── ID картки та кількість з етикетки (незалежно від типу) ─────────────
        "id": {
            **_NULLABLE_STR,
            "description": (
                "Числовий ID позиції з паперової картки/бирки/стікера в кадрі "
                "(напр. 'ID: 1042', '#1042'). Тільки цифри. Немає картки → null."
            ),
        },
        "quantity": {
            **_NULLABLE_STR,
            "description": (
                "Кількість шин/дисків, якщо вказана на друкованій етикетці/бирці "
                "на картоні (напр. '4 шт', '2x' → '4', '2'). Тільки цифра. Немає → null."
            ),
        },

        # ── Поля для ДИСКА (type=felge) ───────────────────────────────────────
        "pcd": {
            **_NULLABLE_STR,
            "description": (
                "Розболтовка. ТІЛЬКИ якщо вибита на фото або підтверджена KBA/OEM. "
                "ОБОВ'ЯЗКОВО: число перед 'x' = кількість отворів з Кроку 1. "
                "Не підтверджено → null."
            ),
        },
        "et": {
            **_NULLABLE_STR,
            "description": (
                "Виліт. Витягни ТІЛЬКИ цифру після IS або ET (IS46 → '46', ET-35 → '-35'). "
                "Не знайшов на фото → null. Не вгадуй!"
            ),
        },
        "zoll": {
            **_NULLABLE_STR,
            "description": "Діаметр диска в дюймах: ціле число як рядок ('16', '17', '18')",
        },
        "dia": {
            **_NULLABLE_STR,
            "description": "DIA центрального отвору. ТІЛЬКИ якщо підтверджено OEM/KBA або вибито на фото → інакше null",
        },
        "locher": {
            **_NULLABLE_STR,
            "description": "Кількість кріпильних отворів. СТРОГО з Кроку 1. Тільки цифра: '4', '5', '6'",
        },

        # ── Вкладені об'єкти для КОМПЛЕКТУ (type=komplett) ────────────────────
        "reifen": {
            "type": "object",
            "nullable": True,
            "description": "Параметри шини (тільки для type=komplett)",
            "properties": {
                "marke":     _NULLABLE_STR,
                "modell":    _NULLABLE_STR,
                "grosse":    _NULLABLE_STR,
                "felgentyp": _NULLABLE_STR,
                "dot":       _NULLABLE_STR,
                "saison": {
                    "type": "string",
                    "nullable": True,
                    "enum": ["Sommer", "Winter", "Ganzjahres"],
                },
                "profil_mm": _NULLABLE_STR,
                "belastung": _NULLABLE_STR,
                "geschw":    _NULLABLE_STR,
            },
        },
        "felge": {
            "type": "object",
            "nullable": True,
            "description": "Параметри диска (тільки для type=komplett)",
            "properties": {
                "modell":  _NULLABLE_STR,
                "grosse":  _NULLABLE_STR,
                "pcd":     _NULLABLE_STR,
                "et":      _NULLABLE_STR,
                "zoll":    _NULLABLE_STR,
                "dia":     _NULLABLE_STR,
                "locher":  _NULLABLE_STR,
            },
        },
    },
}

_GEN_CONFIG = genai.types.GenerationConfig(
    response_mime_type="application/json",
    response_schema=_RESPONSE_SCHEMA,
    temperature=0.1,
)

# Крок 1: вільний аналіз без схеми — модель нічого не боїться
# Підтримує 1–4 зображення одного колеса з різних ракурсів
_PROMPT_VISION = """\
Ти — технічний експерт з автомобільних дисків та шин.
Тобі надано {n} фото одного і того ж колеса/шини з різних ракурсів.
Зістав усі фото разом і розкажи ВСЕ що бачиш.

СПОЧАТКУ, перед аналізом самого диска/шини, перевір ОКРЕМИМ пунктом, чи є
в кадрі:
- Паперова картка/бирка/стікер з написаним ID позиції (наприклад "ID: 1042"
  або "#1042") — це найважливіше, що потрібно знайти першим. Якщо картка
  є — випиши число дослівно. Якщо картки немає в кадрі — прямо напиши
  "картки з ID не видно".
- Друкована ЕТИКЕТКА на картоні/коробці з точними технічними даними
  (розмір, індекси, DOT, бренд тощо) — це НАЙТОЧНІШЕ джерело даних. Якщо
  вона є, перепиши всі значення САМЕ з неї, а не з того, що вибито на самій
  гумі чи металі (там може бути бруд, кут зйомки, стирання).
- Вказана кількість шин/дисків на етикетці чи бирці (наприклад "4 шт",
  "2x", "к-сть: 4") — випиши це число.

Далі проаналізуй сам диск/шину:

Для ДИСКІВ знайди і виписуй дослівно (перевіряй кожне фото):
- Кількість отворів для болтів (рахуй уважно, окремо кожен, по колу)
- Всі вибиті або надруковані написи на КОЖНОМУ фото: IS##, ET##, ##J, ##x###, KBA-номер, OEM-номер, POLAND/GERMANY тощо
- Діаметр (R16, R17, або просто число поряд з J)
- Бренд якщо видно
- Якщо одне фото — загальний вигляд, інше — крупний план маркування: використай крупний план для читання цифр

Для ШИН знайди:
- Розмір (наприклад 205/55 R16)
- Бренд і модель
- DOT-код
- Сезон (літо/зима/всесезон)
- Індекси навантаження та швидкості

Пиши все що бачиш, навіть якщо нечітко — пиши "схоже на IS46" або "можливо 6J".
Не пропускай жодного напису на металі, картоні чи етикетці.
"""

# Крок 2: перетворення вільного тексту в JSON (без зображення)
_PROMPT_PARSE = """\
На основі технічного опису нижче заповни JSON-структуру.

ПРАВИЛА:
- locher: кількість отворів, тільки цифра "4"/"5"/"6"
- et: тільки цифра після IS або ET (IS46 → "46", ET-12 → "-12"), null якщо не згадується
- grosse: ширина ободу (6J, 6.5J, 7J) або ширина шини без діаметру (205/55), null якщо немає
- felgentyp: для шини — діаметр (R16), null для дисків
- zoll: діаметр диска числом ("16"), null якщо не згадується
- pcd: розболтовка якщо згадується (5x112), null якщо ні
- dia: null якщо не підтверджено OEM/KBA
- type: "felge" якщо тільки диск, "reifen" якщо тільки шина, "komplett" якщо обидва разом
- id: ID з картки/бирки в кадрі, тільки цифри, null якщо картки не було
- quantity: кількість з етикетки/бирки, тільки цифра, null якщо не вказано

ТЕХНІЧНИЙ ОПИС:
{raw_text}
"""

# ── Post-processing валідатор ─────────────────────────────────────────────────

_ET_RE    = re.compile(r"\b(?:IS|ET)\s*(-?\d{1,3})\b", re.IGNORECASE)
_PCD_RE   = re.compile(r"\b(\d)x(\d{2,5}(?:\.\d)?)\b", re.IGNORECASE)
# Best-effort регекси для fallback-парсингу (див. _fallback_parse_from_text)
_HOLES_RE = re.compile(r"(\d)\s*(?:отвор|кріпильн)", re.IGNORECASE)
_ZOLL_RE  = re.compile(r"\bx\s*(1[2-9]|2[0-2])\b", re.IGNORECASE)


def _extract_et_from_text(raw: str) -> str | None:
    """Витягує ET/IS-значення регулярним виразом із сирого тексту маркування."""
    if not raw:
        return None
    m = _ET_RE.search(raw)
    return m.group(1) if m else None


def _validate_pcd_vs_locher(pcd: str | None, locher: str | None) -> str | None:
    """Виправляє кількість отворів у PCD якщо вона суперечить locher."""
    if not pcd or not locher:
        return pcd
    m = _PCD_RE.match(pcd.strip())
    if not m:
        return pcd
    pcd_holes = m.group(1)
    if pcd_holes != locher.strip():
        logger.warning(
            f"PCD/locher mismatch: pcd={pcd} locher={locher} → виправляю PCD"
        )
        return f"{locher.strip()}x{m.group(2)}"
    return pcd


def _clean_null(val: Any) -> Any:
    """Перетворює рядок 'null' / '' / 'None' на Python None."""
    if isinstance(val, str):
        if val.strip().lower() in ("null", "none", "", "—", "-"):
            return None
    return val


def _db_lookup(locher: str | None, zoll: str | None, et: str | None) -> dict:
    """
    Шукає кандидатів у wheel_database за locher + zoll (+ et для звуження).
    Повертає dict з ключами 'pcd_candidates' і 'dia_candidates' або порожній dict.
    """
    try:
        from wheel_database import ALL_DB
    except ImportError:
        return {}

    if not locher or not zoll:
        return {}

    try:
        locher_int = int(locher.strip())
        zoll_int   = int(zoll.strip())
        et_int     = int(et.strip()) if et else None
    except (ValueError, AttributeError):
        return {}

    matches = [
        spec for spec in ALL_DB
        if zoll_int in spec.zoll
        and int(spec.pcd.split("x")[0]) == locher_int
        and (et_int is None or spec.et_min <= et_int <= spec.et_max)
    ]

    if not matches:
        return {}

    pcds = list(dict.fromkeys(s.pcd for s in matches))
    dias = list(dict.fromkeys(str(s.dia) for s in matches))

    logger.info(
        "DB lookup: locher=%s zoll=%s et=%s → pcd_candidates=%s dia_candidates=%s",
        locher, zoll, et, pcds, dias,
    )

    result: dict = {"pcd_candidates": pcds, "dia_candidates": dias}

    if len(pcds) == 1:
        result["pcd"] = pcds[0]
    if len(dias) == 1:
        result["dia"] = dias[0]

    return result


def _fallback_parse_from_text(raw_text: str) -> dict:
    """
    Грубий regex-фолбек на випадок, якщо Етап 2 (LLM-парсинг у JSON) остаточно
    провалився після повторних спроб (наприклад через постійні 504 від Gemini).

    Краще віддати користувачу часткові дані (ET/PCD/locher/zoll, якщо вдалось
    розпізнати в тексті), ніж порожній результат — Етап 1 (vision, з картинками)
    вже встиг відпрацювати і час/токени на нього вже витрачені.

    Позначає результат прапорцем "_degraded": True, щоб виклична сторона
    (бот) могла, наприклад, показати користувачу попередження або
    запропонувати кнопку "🧠 Передумати Pro" для точнішого аналізу.
    """
    et          = _extract_et_from_text(raw_text)
    pcd_match   = _PCD_RE.search(raw_text)
    holes_match = _HOLES_RE.search(raw_text)
    zoll_match  = _ZOLL_RE.search(raw_text)

    has_disk_markers = bool(et or pcd_match or holes_match or zoll_match)

    if not has_disk_markers and re.search(r"\bDOT\b", raw_text, re.IGNORECASE):
        logger.warning("Fallback-парсинг: розпізнано як шина (без диск-маркерів)")
        return {
            "type": "reifen",
            "_degraded": True,
            "marke": None, "modell": None, "grosse": None, "felgentyp": None,
            "dot": None, "saison": None, "profil_mm": None,
            "belastung": None, "geschw": None,
        }

    logger.warning(
        "Fallback-парсинг: et=%s pcd=%s locher=%s zoll=%s",
        et, pcd_match.group(0) if pcd_match else None,
        holes_match.group(1) if holes_match else None,
        zoll_match.group(1) if zoll_match else None,
    )
    return {
        "type": "felge",
        "_degraded": True,
        "modell": None,
        "grosse": None,
        "pcd": pcd_match.group(0) if pcd_match else None,
        "et": et,
        "zoll": zoll_match.group(1) if zoll_match else None,
        "dia": None,
        "locher": holes_match.group(1) if holes_match else None,
    }


def _post_process(data: dict, raw_markings: str) -> dict:
    """
    Python-рівень валідації після відповіді моделі:
    1. Очищає псевдо-null рядки
    2. ET: якщо null — спробує regex з raw_text
    3. locher vs pcd: узгоджує
    4. pcd/dia: якщо null — шукає у wheel_database за locher+zoll+et
    """
    def _clean_dict(d: dict) -> dict:
        return {k: (_clean_dict(v) if isinstance(v, dict) else _clean_null(v))
                for k, v in d.items()}

    data = _clean_dict(data)

    target: dict | None = None
    if data.get("_type") == "felge":
        target = data
    elif data.get("_type") == "komplett":
        target = data.get("felge") or {}

    if target is not None:
        if not target.get("et"):
            extracted = _extract_et_from_text(raw_markings)
            if extracted:
                logger.info("Post-process: витягнуто ET=%s з raw_markings regex", extracted)
                target["et"] = extracted

        et_val = target.get("et")
        if et_val and isinstance(et_val, str):
            m = _ET_RE.search(et_val)
            if m:
                target["et"] = m.group(1)

        locher = target.get("locher")
        pcd    = target.get("pcd")
        if locher and pcd:
            fixed = _validate_pcd_vs_locher(pcd, locher)
            if fixed != pcd:
                target["pcd"] = fixed

        if not target.get("pcd") or not target.get("dia"):
            db = _db_lookup(
                locher=target.get("locher"),
                zoll=target.get("zoll"),
                et=target.get("et"),
            )
            if db:
                if not target.get("pcd") and db.get("pcd"):
                    target["pcd"] = db["pcd"]
                    logger.info("Post-process: pcd=%s з wheel_database", db["pcd"])
                if not target.get("dia") and db.get("dia"):
                    target["dia"] = db["dia"]
                    logger.info("Post-process: dia=%s з wheel_database", db["dia"])
                if len(db.get("pcd_candidates", [])) > 1:
                    logger.info(
                        "Post-process: кілька PCD кандидатів %s — залишаємо null, потрібне уточнення",
                        db["pcd_candidates"],
                    )

    return data


# ── Препроцесинг зображення ───────────────────────────────────────────────────

def _enhance_for_ocr(image: Image.Image) -> Image.Image:
    """Мінімальний препроцесинг — тільки масштаб і конвертація."""
    if image.mode != "RGB":
        image = image.convert("RGB")

    w, h = image.size
    max_side = 2048
    if max(w, h) > max_side:
        scale = max_side / max(w, h)
        image = image.resize((int(w * scale), int(h * scale)), Image.LANCZOS)

    return image


# ── Retry-обгортка для викликів Gemini API ─────────────────────────────────────
# Покриває тимчасові помилки: 504 DeadlineExceeded, 503 ServiceUnavailable,
# 500 InternalServerError, 429 ResourceExhausted. Усі інші винятки (наприклад
# помилки схеми/аргументів) НЕ ретраяться і одразу летять нагору — як і раніше.

_RETRYABLE_EXC = (DeadlineExceeded, ResourceExhausted, ServiceUnavailable, InternalServerError)


async def _call_model_with_retry(
    model: genai.GenerativeModel,
    contents,
    *,
    generation_config,
    timeout: int,
    retries: int = 1,
    backoff: float = 2.0,
):
    """
    Викликає model.generate_content() через asyncio.to_thread — синхронний
    gRPC-виклик інакше блокує весь event loop бота (а отже й усіх інших
    користувачів) на весь час очікування відповіді Gemini.

    При тимчасових помилках API повторює виклик до `retries` разів з
    лінійним backoff (2с, 4с, 6с...).
    """
    last_exc: Exception | None = None
    for attempt in range(1, retries + 2):
        try:
            return await asyncio.to_thread(
                model.generate_content,
                contents,
                generation_config=generation_config,
                request_options={"timeout": timeout},
            )
        except _RETRYABLE_EXC as e:
            last_exc = e
            if attempt <= retries:
                wait = backoff * attempt
                logger.warning(
                    "%s: спроба %d/%d не вдалась (%s) — повтор через %.1fс",
                    model.model_name, attempt, retries + 1, type(e).__name__, wait,
                )
                await asyncio.sleep(wait)
            else:
                logger.error(
                    "%s: усі %d спроб(и) провалились (%s)",
                    model.model_name, retries + 1, type(e).__name__,
                )
    raise last_exc


# ── Внутрішній pipeline ───────────────────────────────────────────────────────

async def _run_pipeline(photos_raw: list[bytes], vision_model: genai.GenerativeModel) -> dict:
    """
    Спільний двоетапний pipeline для Flash і Pro.
    Етап 1 — vision_model аналізує зображення → вільний текст
    Етап 2 — _model_parse парсить текст → JSON

    Якщо Етап 2 остаточно провалюється після повторів — спрацьовує
    regex-фолбек (_fallback_parse_from_text), щоб не втрачати вже отриманий
    результат Етапу 1.
    """
    images = [_enhance_for_ocr(Image.open(io.BytesIO(b))) for b in photos_raw]
    n = len(images)
    logger.info("Vision: аналіз %d фото (модель: %s)", n, vision_model.model_name)

    # Етап 1: вільний аналіз зображень (дорогий виклик — картинки, 1 повтор)
    prompt_vision = _PROMPT_VISION.format(n=n)
    timeout = 300 if "pro" in vision_model.model_name else 60
    resp1 = await _call_model_with_retry(
        vision_model,
        [prompt_vision, *images],
        generation_config=genai.types.GenerationConfig(temperature=0.2),
        timeout=timeout,
        retries=1,
    )
    raw_text = resp1.text
    logger.info("=== VISION RAW TEXT ===\n%s\n======================", raw_text)

    # Етап 2: парсинг тексту в JSON (дешевий виклик — без картинок, 2 повтори)
    parse_prompt = _PROMPT_PARSE.format(raw_text=raw_text)
    try:
        resp2 = await _call_model_with_retry(
            _model_parse,
            parse_prompt,
            generation_config=_GEN_CONFIG,
            timeout=45,
            retries=2,
        )
        data = json.loads(resp2.text)
    except (*_RETRYABLE_EXC, json.JSONDecodeError) as e:
        logger.error(
            "Етап 2 (JSON-парсинг) остаточно провалився (%s) — fallback на regex-екстракцію з raw_text",
            type(e).__name__, exc_info=True,
        )
        data = _fallback_parse_from_text(raw_text)

    logger.info("=== VISION JSON RESULT ===")
    logger.info("STEP1 holes:    %s", data.pop("step1_count_holes_strictly", "—"))
    logger.info("STEP2 markings: %s", data.pop("step2_raw_markings_scan",    "—"))
    logger.info("STEP3 reason:   %s", data.pop("step3_final_reasoning",       "—"))
    logger.info("==========================")

    item_type = data.pop("type", "reifen")

    # ── ID картки та кількість — нормалізуємо тут, до розгалуження за типом,
    #    бо стосуються всього фото-сету, а не конкретно шини чи диска ─────────
    raw_id = data.get("id")
    if raw_id is not None and str(raw_id).strip().lstrip("#").isdigit():
        data["id"] = str(raw_id).strip().lstrip("#").zfill(4)
    else:
        data["id"] = None

    raw_qty = data.get("quantity")
    if raw_qty:
        m = re.search(r"\d+", str(raw_qty))
        data["quantity"] = m.group(0) if m else None
    else:
        data["quantity"] = None

    logger.info("Vision: id=%s quantity=%s (з картки/етикетки в кадрі)", data["id"], data["quantity"])

    if item_type == "felge":
        data["_type"] = "felge"
        return _post_process(data, raw_text)

    if item_type == "komplett":
        data["_type"] = "komplett"
        reifen = data.get("reifen") or {}
        if reifen.get("grosse") and not reifen.get("felgentyp"):
            from sheets import split_grosse
            reifen["grosse"], reifen["felgentyp"] = split_grosse(reifen["grosse"])
        return _post_process(data, raw_text)

    data["_type"] = "reifen"
    if data.get("grosse") and not data.get("felgentyp"):
        from sheets import split_grosse
        data["grosse"], data["felgentyp"] = split_grosse(data["grosse"])
    return data


# ── Основні публічні функції ──────────────────────────────────────────────────

async def analyze_tire_photo(photo_bytes: bytes | list[bytes]) -> dict:
    """
    Швидкий аналіз через gemini-2.5-flash (за замовчуванням).
    Приймає 1–4 фото. Повертає dict з _type або {} при помилці.
    """
    photos_raw = [photo_bytes] if isinstance(photo_bytes, bytes) else list(photo_bytes[:4])
    try:
        return await _run_pipeline(photos_raw, _model_vision)
    except json.JSONDecodeError as e:
        logger.error("Vision JSON parse error: %s", e)
        return {}
    except Exception as e:
        logger.error("Vision global error: %s", e, exc_info=True)
        return {}


async def analyze_tire_photo_pro(photo_bytes: bytes | list[bytes]) -> dict:
    """
    Точний аналіз через gemini-2.5-pro (повільно, ~1–3 хв).
    Викликається вручну через кнопку '🧠 Передумати Pro'.
    """
    photos_raw = [photo_bytes] if isinstance(photo_bytes, bytes) else list(photo_bytes[:4])
    try:
        return await _run_pipeline(photos_raw, _model_vision_pro)
    except json.JSONDecodeError as e:
        logger.error("Vision Pro JSON parse error: %s", e)
        return {}
    except Exception as e:
        logger.error("Vision Pro global error: %s", e, exc_info=True)
        return {}


# ── Форматери для Telegram ─────────────────────────────────────────────────────

def _v(data: dict, key: str, fallback: str = "—") -> str:
    val = data.get(key)
    return str(val) if val not in (None, "", "null") else fallback


def format_tire_summary(data: dict) -> str:
    grosse    = _v(data, "grosse")
    felgentyp = data.get("felgentyp") or ""
    size_str  = f"{grosse} {felgentyp}".strip() if felgentyp else grosse

    return "\n".join([
        f"🔹 Марка:           *{_v(data, 'marke')}*",
        f"🔹 Модель:          *{_v(data, 'modell')}*",
        f"🔹 Розмір:          *{size_str}*",
        f"🔹 DOT:             *{_v(data, 'dot')}*",
        f"🔹 Сезон:           *{_v(data, 'saison')}*",
        f"🔹 Профіль:         *{_v(data, 'profil_mm')} мм*",
        f"🔹 Belastungsindex: *{_v(data, 'belastung')}*",
        f"🔹 Geschw.index:    *{_v(data, 'geschw')}*",
    ])


def format_disk_summary(data: dict) -> str:
    return "\n".join([
        f"🔹 Модель:  *{_v(data, 'modell')}*",
        f"🔹 Breite:  *{_v(data, 'grosse')}*",
        f"🔹 PCD:     *{_v(data, 'pcd')}*",
        f"🔹 ET:      *{_v(data, 'et')}*",
        f"🔹 Zoll:    *{_v(data, 'zoll')}*",
        f"🔹 DIA:     *{_v(data, 'dia')}*",
        f"🔹 Löcher:  *{_v(data, 'locher')}*",
    ])


def format_komplett_summary(data: dict) -> str:
    lines = []
    felge = data.get("felge") or {}
    lines += [
        "🔩 *Диск:*",
        f"  › Модель: *{_v(felge, 'modell')}*",
        f"  › PCD: *{_v(felge, 'pcd')}*  ET: *{_v(felge, 'et')}*  "
        f"R*{_v(felge, 'zoll')}*  Ширина: *{_v(felge, 'grosse')}*",
        f"  › Löcher: *{_v(felge, 'locher')}*  DIA: *{_v(felge, 'dia')}*",
    ]

    reifen = data.get("reifen") or {}
    grosse    = _v(reifen, "grosse")
    felgentyp = reifen.get("felgentyp") or ""
    size_str  = f"{grosse} {felgentyp}".strip() if felgentyp else grosse

    lines += [
        "\n🏎 *Шина:*",
        f"  › Марка:   *{_v(reifen, 'marke')}*  {_v(reifen, 'modell')}",
        f"  › Розмір:  *{size_str}*",
        f"  › DOT: *{_v(reifen, 'dot')}*  "
        f"Сезон: *{_v(reifen, 'saison')}*  "
        f"Профіль: *{_v(reifen, 'profil_mm')} мм*",
    ]
    return "\n".join(lines)
```


## app/sheets.py
```python
from __future__ import annotations
import logging
import re
import gspread
from typing import Optional
from google.oauth2.service_account import Credentials
from config import (
    GOOGLE_SHEETS_ID, GOOGLE_CREDENTIALS_FILE, SHEET_NAME, FELGEN_SHEET_NAME,
    COL_STATUS, COL_ID, COL_MARKE, COL_MODELL, COL_GROSSE, COL_FELGENTYP,
    COL_DOT, COL_SAISON, COL_SET, COL_DURCHSCHNITT,
    COL_FELGEN, COL_COMMENT, COL_EINKAUF_PR, COL_PREIS, COL_CLIENT,
    COL_VERKAUF_DAT, COL_EINKAUF_DAT, COL_PHOTO,
    COL_BELASTUNG, COL_GESCHW,
    FCOL_STATUS, FCOL_ID, FCOL_MARKE, FCOL_MODELL, FCOL_SET,
    FCOL_EINKAUF_PR, FCOL_VERKAUF_PR,
    FCOL_GROSSE, FCOL_PCD, FCOL_ET, FCOL_ZOLL, FCOL_DIA, FCOL_LOECHER,
    FCOL_CLIENT, FCOL_VERKAUF_DAT, FCOL_EINKAUF_DAT, FCOL_PHOTO_FOLDER,
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# ── Розбиття/збирання grosse ──────────────────────────────────────────────────

def split_grosse(grosse: str) -> tuple[str, str]:
    """
    Розбиває "195/60 R15C" → ("195/60", "R15C").
    Якщо формат не розпізнано — повертає (grosse, "").
    Приклади:
        "215/55 R17"  → ("215/55", "R17")
        "195/60R15C"  → ("195/60", "R15C")
        "205/55R16"   → ("205/55", "R16")
    """
    grosse = grosse.strip()
    m = re.match(r"^(\d{3}/\d{2})\s*(R\d{2,3}[A-Z]*)$", grosse, re.IGNORECASE)
    if m:
        return m.group(1), m.group(2).upper()
    return grosse, ""


def join_grosse(size: str, felgentyp: str) -> str:
    """Збирає "195/60" + "R15C" → "195/60 R15C". Для відображення і постів."""
    size = (size or "").strip()
    felgentyp = (felgentyp or "").strip()
    if size and felgentyp:
        return f"{size} {felgentyp}"
    return size or felgentyp


# ── Google Sheets клієнт ──────────────────────────────────────────────────────

def _get_client() -> gspread.Client:
    creds = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
    return gspread.authorize(creds)


def _get_sheet() -> gspread.Worksheet:
    return _get_client().open_by_key(GOOGLE_SHEETS_ID).worksheet(SHEET_NAME)


def _safe_get_all_rows(sheet: gspread.Worksheet) -> list[dict]:
    """
    Безпечна заміна get_all_records() — не падає на дублікатах заголовків.
    Знаходить перший непорожній рядок як заголовок.
    Повертає сирі dict з ключами = заголовки таблиці.
    """
    all_values = sheet.get_all_values()
    if not all_values:
        return []
    header_idx = next(
        (i for i, row in enumerate(all_values) if any(v.strip() for v in row)),
        None,
    )
    if header_idx is None:
        return []
    raw_headers = all_values[header_idx]
    seen: dict[str, int] = {}
    headers: list[str] = []
    for h in raw_headers:
        h = h.strip()
        if h in seen:
            seen[h] += 1
            headers.append(f"{h}_{seen[h]}")
        else:
            seen[h] = 1
            headers.append(h)
    rows = []
    for raw_row in all_values[header_idx + 1:]:
        padded = raw_row + [""] * (len(headers) - len(raw_row))
        row_dict = {headers[i]: padded[i] for i in range(len(headers))}
        if any(v.strip() for v in row_dict.values()):
            rows.append(row_dict)
    return rows


def _normalize_row(row: dict) -> dict:
    """
    Перетворює сирий рядок із таблиці (ключі = заголовки Google Sheets)
    на внутрішній формат бота.
    """
    def pick(*keys: str) -> str:
        for k in keys:
            v = row.get(k, "")
            if v and str(v).strip():
                return str(v).strip()
        return ""

    raw_size    = pick("Größe", "Grosse", "Groesse", "Розмір")
    raw_felgtyp = pick("Felgentyp", "RType")

    if raw_size and not raw_felgtyp:
        raw_size, raw_felgtyp = split_grosse(raw_size)

    return {
        "id":            pick("ID"),
        "status":        pick("Status", "Статус"),
        "marke":         pick("Marke", "Марка"),
        "modell":        pick("Modell", "Модель"),
        "grosse":        raw_size,
        "felgentyp":     raw_felgtyp,
        "dot":           pick("DOT", "Dot"),
        "saison":        pick("Saison", "Сезон"),
        "set":           pick("Set", "Кількість", "Menge"),
        "profil_mm":     pick("Profil", "Ø mm", "Durchschnitt", "Профіль"),
        "felgen":        pick("Felgen"),
        "comment":       pick("Kommentar", "Zustand", "Коментар", "Comment"),
        "einkaufspreis": pick("Einkaufspreis", "Закупка"),
        "preis":         pick("Preis", "Ціна", "Price"),
        "client":        pick("Client", "Клієнт"),
    }


# ── ID ────────────────────────────────────────────────────────────────────────

def get_next_id(sheet: gspread.Worksheet) -> str:
    """
    Генерує наступний ID типу 0047.
    Перевіряє ID одночасно в поточному листі (Tires) і в листі 'Диски',
    щоб уникнути дублікатів між таблицями.
    """
    tires_ids = sheet.col_values(COL_ID)[1:]
    numeric = [int(i) for i in tires_ids if i.strip().isdigit()]

    try:
        felgen_sheet = sheet.spreadsheet.worksheet(FELGEN_SHEET_NAME)
        felgen_ids = felgen_sheet.col_values(FCOL_ID)[1:]
        numeric += [int(i) for i in felgen_ids if i.strip().isdigit()]
    except Exception as e:
        logger.warning(f"get_next_id: не вдалося прочитати лист 'Диски': {e}")

    next_num = (max(numeric) + 1) if numeric else 1
    return str(next_num).zfill(4)


# ── Запис ─────────────────────────────────────────────────────────────────────

def _append_row_no_autodetect(sheet: gspread.Worksheet, row: list) -> None:
    """
    sheet.append_row(row) БЕЗ явного table_range дозволяє Google Sheets API
    самому "вгадувати" межі таблиці, скануючи вміст листа — і якщо десь у
    даних трапляється щось незвичне (порожні перші колонки в частині рядків,
    сирі дані далеко праворуч тощо), API інколи вирішує, що "таблиця"
    починається не з колонки A, і дописує новий рядок ЗІ ЗСУВОМ управо.
    Те, що масив `row` в Python вже побудований "від колонки A", тут не
    рятує — це не впливає на те, куди API вирішить його вставити.

    Тому визначаємо номер наступного порожнього рядка САМІ і пишемо через
    update() у явно вказаний діапазон — жодного авто-визначення таблиці.
    """
    next_row = len(sheet.get_all_values()) + 1
    end_col_a1 = gspread.utils.rowcol_to_a1(1, len(row))
    end_col_letters = "".join(ch for ch in end_col_a1 if ch.isalpha())
    cell_range = f"A{next_row}:{end_col_letters}{next_row}"
    # ВАЖЛИВО: іменовані аргументи, а не позиційні! У gspread 5.x сигнатура була
    # update(range_name, values, ...), а в gspread 6.x її ПОМІНЯЛИ МІСЦЯМИ на
    # update(values, range_name, ...) — breaking change. Позиційний виклик
    # sheet.update(cell_range, [row], ...) в gspread 6.x підставляв рядок з
    # діапазоном туди, де очікувались значення, а масив даних — туди, де
    # очікувався діапазон, що й спричиняло той самий зсув колонок, тільки з
    # іншої причини. Іменовані kwargs однакові в обох версіях бібліотеки.
    sheet.update(range_name=cell_range, values=[row], value_input_option="USER_ENTERED")

def _is_komplett(vision_data: dict) -> bool:
    """True якщо vision_data містить дані диска → це комплект шина+диск."""
    return any(vision_data.get(k) for k in ("pcd", "et", "zoll", "dia", "felgen_marke", "felgen_grosse"))


def add_felgen(
    felgen_data: dict,
    price: str,
    set_count: str,
    felgen_id: str,
    comment: str = "",
) -> None:
    """Додає рядок у лист «Диски»."""
    try:
        client = _get_client()
        sheet  = client.open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)

        values_by_col = {
            FCOL_ID:         felgen_id,
            FCOL_MARKE:      felgen_data.get("felgen_marke")  or "",
            FCOL_MODELL:     felgen_data.get("felgen_modell") or "",
            FCOL_SET:        set_count,
            FCOL_EINKAUF_PR: f"{price},00€" if price else "",
            FCOL_GROSSE:     felgen_data.get("felgen_grosse") or "",
            FCOL_PCD:        felgen_data.get("pcd")           or "",
            FCOL_ET:         felgen_data.get("et")            or "",
            FCOL_ZOLL:       felgen_data.get("zoll")          or "",
            FCOL_DIA:        felgen_data.get("dia")           or "",
            FCOL_LOECHER:    felgen_data.get("loecher")       or "",
        }

        # Повний рядок від колонки A. Пишемо через _append_row_no_autodetect
        # (явний діапазон), а НЕ sheet.append_row() — той дозволяв Sheets API
        # самому вгадувати стартову колонку "таблиці" і при певних збігах
        # зсував запис управо (див. докстрінг _append_row_no_autodetect).
        max_col = max(values_by_col)
        row = [values_by_col.get(col, "") for col in range(1, max_col + 1)]
        _append_row_no_autodetect(sheet, row)
        logger.info(f"Added felgen {felgen_id} to '{FELGEN_SHEET_NAME}' | pcd={felgen_data.get('pcd')!r}")
    except Exception as e:
        logger.error(f"add_felgen error: {e}")


def add_tire(vision_data: dict, price: str, set_count: str, tire_id: str | None = None) -> str:
    """Додає новий рядок в таблицю Tires починаючи з колонки C."""
    sheet = _get_sheet()
    if tire_id is None:
        tire_id = get_next_id(sheet)

    raw_grosse  = vision_data.get("grosse")    or ""
    raw_felgtyp = vision_data.get("felgentyp") or ""

    if raw_grosse and not raw_felgtyp:
        raw_grosse, raw_felgtyp = split_grosse(raw_grosse)

    values_by_col = {
        COL_ID:           tire_id,
        COL_MARKE:        vision_data.get("marke")     or "",
        COL_MODELL:       vision_data.get("modell")    or "",
        COL_GROSSE:       raw_grosse,
        COL_FELGENTYP:    raw_felgtyp,
        COL_DOT:          vision_data.get("dot")       or "",
        COL_SAISON:       vision_data.get("saison")    or "",
        COL_SET:          set_count,
        COL_DURCHSCHNITT: vision_data.get("profil_mm") or "",
        COL_BELASTUNG:    vision_data.get("belastung") or "",
        COL_GESCHW:       vision_data.get("geschw")    or "",
        COL_FELGEN:       "",
        COL_COMMENT:      vision_data.get("zustand")   or "",
        COL_EINKAUF_PR:   "",
        COL_PREIS:        f"{price},00€" if price else "",
        COL_CLIENT:       "",
    }

    # Повний рядок від колонки A, запис через явний діапазон
    # (див. докстрінг _append_row_no_autodetect — чому не append_row()).
    max_col = max(values_by_col)
    row = [values_by_col.get(col, "") for col in range(1, max_col + 1)]
    _append_row_no_autodetect(sheet, row)
    logger.info(f"Added tire {tire_id} | grosse={raw_grosse!r} felgentyp={raw_felgtyp!r}")

    if _is_komplett(vision_data):
        logger.info(f"Komplett detected for {tire_id} — saving felgen to 'Диски'")
        add_felgen(
            felgen_data=vision_data,
            price=price,
            set_count=set_count,
            felgen_id=tire_id,
            comment=vision_data.get("zustand") or "",
        )

    return tire_id


# ── Оновлення окремих полів (для /scan) ────────────────────────────────────────

_FIELD_COL_MAP: dict[str, int] = {
    "marke":         COL_MARKE,
    "modell":        COL_MODELL,
    "grosse":        COL_GROSSE,
    "felgentyp":     COL_FELGENTYP,
    "dot":           COL_DOT,
    "saison":        COL_SAISON,
    "set":           COL_SET,
    "profil_mm":     COL_DURCHSCHNITT,
    "felgen":        COL_FELGEN,
    "comment":       COL_COMMENT,
    "einkaufspreis": COL_EINKAUF_PR,
    "preis":         COL_PREIS,
    "client":        COL_CLIENT,
    "belastung":     COL_BELASTUNG,
    "geschw":        COL_GESCHW,
}


def update_tire_fields(tire_id: str, updates: dict) -> bool:
    """
    Оновлює вибрані поля ІСНУЮЧОГО запису шини в Tires за ID —
    змінює тільки передані колонки, решта рядка лишається без змін.
    Використовується у /scan, коли ID вже є в базі і бракує лише
    кількох полів (напр. ціни чи профілю).

    updates: dict з ключами як у _FIELD_COL_MAP
             (напр. {"preis": "140", "profil_mm": "6.5"}).
    Порожні/None значення пропускаються. Повертає True при успіху.
    """
    try:
        sheet = _get_sheet()
        numeric = tire_id.lstrip("0") or "0"
        cell = sheet.find(tire_id, in_column=COL_ID) or sheet.find(numeric, in_column=COL_ID)
        if not cell:
            logger.warning(f"update_tire_fields: ID {tire_id} не знайдено в Tires")
            return False

        for field, value in updates.items():
            col = _FIELD_COL_MAP.get(field)
            if not col or value in (None, ""):
                continue
            if field == "preis" and not str(value).rstrip().endswith("€"):
                value = f"{value},00€"
            sheet.update_cell(cell.row, col, value)

        logger.info(f"update_tire_fields: {tire_id} ← {list(updates.keys())}")
        return True
    except Exception as e:
        logger.error(f"update_tire_fields error: {e}")
        return False


# ── Читання ───────────────────────────────────────────────────────────────────

def get_tire_by_id(tire_id: str) -> Optional[dict]:
    """
    Повертає нормалізований dict по ID або None.
    Шукає в Tires та Диски, за потреби об'єднує дані для комплектів.
    Сумісно з Python 3.9.
    """
    tire_data = None
    felgen_data = None

    # 1. Шукаємо в таблиці Tires
    try:
        sheet = _get_sheet()
        numeric = tire_id.lstrip("0") or "0"
        cell = sheet.find(tire_id, in_column=COL_ID) or sheet.find(numeric, in_column=COL_ID)
        if cell:
            row_vals = sheet.row_values(cell.row)

            def g(col: int) -> str:
                idx = col - 1
                return row_vals[idx] if idx < len(row_vals) else ""

            raw_grosse  = g(COL_GROSSE)
            raw_felgtyp = g(COL_FELGENTYP)

            if raw_grosse and not raw_felgtyp:
                raw_grosse, raw_felgtyp = split_grosse(raw_grosse)

            tire_data = {
                "id":            g(COL_ID),
                "status":        g(COL_STATUS),
                "marke":         g(COL_MARKE),
                "modell":        g(COL_MODELL),
                "grosse":        raw_grosse,
                "felgentyp":     raw_felgtyp,
                "dot":           g(COL_DOT),
                "saison":        g(COL_SAISON),
                "set":           g(COL_SET),
                "profil_mm":     g(COL_DURCHSCHNITT),
                "felgen":        g(COL_FELGEN),
                "comment":       g(COL_COMMENT),
                "einkaufspreis": g(COL_EINKAUF_PR),
                "preis":         g(COL_PREIS),
                "client":        g(COL_CLIENT),
                "verkaufsdatum": g(COL_VERKAUF_DAT),
                "einkaufsdatum": g(COL_EINKAUF_DAT),
                "belastung":     g(COL_BELASTUNG),
                "geschw":        g(COL_GESCHW),
            }
    except Exception as e:
        logger.error(f"get_tire_by_id (Tires search) error: {e}")

    # 2. Шукаємо в таблиці Диски (через існуючу функцію)
    try:
        felgen_data = get_felgen_by_id(tire_id)
    except Exception as e:
        logger.error(f"get_tire_by_id (Felgen search) error: {e}")

    # 3. Логіка об'єднання результатів
    if not tire_data and not felgen_data:
        return None

    if tire_data and not felgen_data:
        return tire_data

    if felgen_data and not tire_data:
        # Чистий диск із листа Диски
        felgen_data["felgen_marke"] = felgen_data.get("marke")
        felgen_data["felgen_modell"] = felgen_data.get("modell")
        felgen_data["hat_felgen"] = True
        return felgen_data

    if tire_data and felgen_data:
        # Комплект — об'єднуємо характеристики
        combined = tire_data.copy()
        combined["felgen_marke"]  = felgen_data.get("marke")
        combined["felgen_modell"] = felgen_data.get("modell")
        combined["pcd"]           = felgen_data.get("pcd")
        combined["et"]            = felgen_data.get("et")
        combined["zoll"]          = felgen_data.get("zoll")
        combined["dia"]           = felgen_data.get("dia")
        combined["loecher"]       = felgen_data.get("loecher")
        combined["hat_felgen"]    = True
        
        if not combined.get("preis") and felgen_data.get("preis"):
            combined["preis"] = felgen_data.get("preis")
            
        return combined



# Мапінг українських/розмовних слів → значення в таблиці
_SAISON_ALIASES: dict[str, str] = {
    "зима":     "winter",
    "зимові":   "winter",
    "зимова":   "winter",
    "winter":   "winter",
    "літо":     "sommer",
    "літні":    "sommer",
    "літня":    "sommer",
    "sommer":   "sommer",
    "summer":   "sommer",
    "всесезон": "ganzjahres",
    "всесезонні": "ganzjahres",
    "ganzjahres": "ganzjahres",
    "all season": "ganzjahres",
    "allseason":  "ganzjahres",
}

_STATUS_ALIASES: dict[str, str] = {
    "продано":   "verkauft",
    "sold":      "verkauft",
    "verkauft":  "verkauft",
    "склад":     "lager",
    "lager":     "lager",
    "available": "lager",
}


def _norm_size(s: str) -> str:
    """
    Прибирає пробіли навколо '/' і між 'r' та числом, щоб порівняння розміру
    не залежало від того, як саме його надрукували в таблиці чи в запиті:
    '225 / 45 R 17', '225/45 R17', '225/45R17' — все стає '225/45 r17'.
    """
    s = s.lower()
    s = re.sub(r"\s*/\s*", "/", s)      # "225 / 45" → "225/45"
    s = re.sub(r"r\s+(\d)", r"r\1", s)  # "r 17"     → "r17"
    return s


def _row_searchable_tires(row: dict) -> str:
    """Збирає пошуковий рядок із сирого рядка таблиці Tires.

    Включає і окремі поля (grosse, felgentyp), і склеєний варіант
    '195/60 r16c' — щоб запит типу 'R16C' або '195/60R16C' знаходився
    незалежно від того, як дані розкладені по колонках.
    """
    grosse = (
        row.get("Größe") or row.get("Grosse") or row.get("Groesse") or
        row.get("Розмір") or ""
    )
    felgtyp = row.get("Felgentyp") or row.get("RType") or ""
    joined = f"{grosse} {felgtyp}".strip()  # "195/60 R16C" або "195/60R16C"
    return _norm_size(" ".join([
        str(row.get("ID",      "")),
        str(row.get("Marke",   "") or row.get("Марка",  "")),
        str(row.get("Modell",  "") or row.get("Модель", "")),
        str(grosse),
        str(felgtyp),
        str(joined),
        str(row.get("Saison",  "") or row.get("Сезон",  "")),
        str(row.get("Status",  "") or row.get("Статус", "")),
    ]))


def _row_searchable_felgen(row: dict) -> str:
    """Збирає пошуковий рядок із сирого рядка таблиці Диски."""
    return _norm_size(" ".join([
        str(row.get("ID",     "")),
        str(row.get("Marke",  "") or row.get("Марка",  "")),
        str(row.get("Modell", "") or row.get("Модель", "")),
        str(row.get("Größe",  "") or row.get("Grosse", "") or row.get("Breite", "")),
        str(row.get("PCD",    "")),
        str(row.get("Zoll",   "")),
        str(row.get("ET",     "")),
        str(row.get("Status", "") or row.get("Статус", "")),
    ]))


def _normalize_felgen_row(row: dict) -> dict:
    """Нормалізує сирий рядок із листа Диски у внутрішній формат."""
    def pick(*keys: str) -> str:
        for k in keys:
            v = row.get(k, "")
            if v and str(v).strip():
                return str(v).strip()
        return ""
    return {
        "id":            pick("ID"),
        "status":        pick("Status", "Статус"),
        "marke":         pick("Marke", "Марка"),
        "modell":        pick("Modell", "Модель"),
        "grosse":        pick("Größe", "Grosse", "Breite"),
        "pcd":           pick("PCD"),
        "et":            pick("ET"),
        "zoll":          pick("Zoll"),
        "dia":           pick("DIA", "Dia"),
        "loecher":       pick("Löcher", "Loecher", "Locher"),
        "set":           pick("Set", "Menge", "Кількість"),
        "einkaufspreis": pick("Einkaufspreis", "Закупка"),
        "preis":         pick("Verkaufspreis", "Preis", "Ціна"),
        "item_type":     "felgen",
        "saison":        "",   # дисків сезону нема — для сумісності з ботом
    }


def _normalize_query_token(t: str) -> str:
    """
    Нормалізує один токен запиту:
    - нижній регістр
    - видаляє зайві крапки і пробіли
    - 'r 16' → 'r16', 'r16c' → 'r16c' (без змін)
    """
    return t.strip().lower()


def _expand_query(q_raw: str) -> list[str]:
    """
    Розбиває сирий запит на токени з урахуванням:
    - пробілів, ком, крапок з комою → роздільники
    - слеш (/) — НЕ роздільник (225/55 — єдиний токен)
    - 'R16C' поруч з числом без пробілу: '195/55R16' → ['195/55', 'r16']
    - 'R 16' з пробілом → 'r16' (склеюємо R + число)

    Повертає список токенів у нижньому регістрі.
    """
    # 1. Нижній регістр, прибираємо зайві крапки/коми як роздільники,
    #    і той самий "/"/"r"-нормалайзер, що й на боці даних —
    #    щоб '225 / 45 R 17' і '225/45R17' розбивались однаково.
    raw = _norm_size(q_raw.strip())

    # 2. Спліт по пробілах, комах, крапках з комою (але НЕ по '/')
    parts = [p for p in re.split(r"[\s,;]+", raw) if p]

    tokens: list[str] = []
    i = 0
    while i < len(parts):
        p = parts[i]

        # Склеюємо "r" + "16" або "r" + "16c" якщо йдуть підряд
        if re.fullmatch(r"r", p) and i + 1 < len(parts) and re.fullmatch(r"\d{2,3}[a-z]?", parts[i + 1]):
            tokens.append(p + parts[i + 1])
            i += 2
            continue

        # Розбиваємо "195/55r16" або "195/55r16c" на два токени
        m = re.fullmatch(r"(\d{3}/\d{2})(r\d{2,3}[a-z]*)", p)
        if m:
            tokens.append(m.group(1))   # 195/55
            tokens.append(m.group(2))   # r16c
            i += 1
            continue

        tokens.append(p)
        i += 1

    return tokens


def search_tires(query: str) -> list[dict]:
    """
    Пошук по складу: шукає одночасно в Tires і Диски.
    Підтримує: марку, модель, розмір (225/55, R17, R16C), ID, сезон (зима/літо),
    PCD, ET, Zoll для дисків.
    Залишена під старою назвою для зворотної сумісності з bot.py.
    """
    q_raw = query.strip().lower()

    # Розкладаємо запит на токени з розумним розбиттям
    tokens = _expand_query(q_raw)

    # Підміна сезонних аліасів на німецькі значення
    normalized_tokens: list[str] = []
    for t in tokens:
        normalized_tokens.append(_SAISON_ALIASES.get(t, _STATUS_ALIASES.get(t, t)))

    results: list[dict] = []
    seen_ids: set[str] = set()

    # ── 0. Прямий пошук за ID ────────────────────────────────────────────────
    # Гарантований збіг за номером, незалежно від того, наскільки повно чи
    # акуратно заповнені решта полів рядка (напр. позиції, додані вручну
    # в таблицю, а не через бота).
    raw_id_query = query.strip().lstrip("#")
    if raw_id_query.isdigit():
        tire_id = raw_id_query.zfill(4)
        try:
            direct = get_tire_by_id(tire_id)
            if direct and direct.get("id") not in seen_ids:
                seen_ids.add(direct.get("id"))
                results.append(direct)
        except Exception as e:
            logger.error(f"search_tires (прямий ID {tire_id}): {e}", exc_info=True)

    # ── 1. Шукаємо в Tires ───────────────────────────────────────────────────
    try:
        sheet = _get_sheet()
        tires_rows = _safe_get_all_rows(sheet)
        for row in tires_rows:
            searchable = _row_searchable_tires(row)
            if all(t in searchable for t in normalized_tokens):
                norm = _normalize_row(row)
                rid = norm.get("id", "")
                if rid not in seen_ids:
                    seen_ids.add(rid)
                    results.append(norm)
    except Exception as e:
        logger.error(f"search_tires (Tires): {e}", exc_info=True)

    # ── 2. Шукаємо в Диски ───────────────────────────────────────────────────
    # Пропускаємо якщо запит суто сезонний (зима/літо) — дисків це не стосується
    season_only = all(t in _SAISON_ALIASES.values() for t in normalized_tokens)
    if not season_only:
        try:
            client = _get_client()
            felgen_sheet = client.open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
            felgen_rows = _safe_get_all_rows(felgen_sheet)
            for row in felgen_rows:
                searchable = _row_searchable_felgen(row)
                if all(t in searchable for t in normalized_tokens):
                    norm = _normalize_felgen_row(row)
                    rid = norm.get("id", "")
                    if rid not in seen_ids:
                        seen_ids.add(rid)
                        results.append(norm)
        except Exception as e:
            logger.error(f"search_tires (Диски): {e}", exc_info=True)

    logger.info(f"search_tires('{query}') → tokens={normalized_tokens} → {len(results)} results")
    return results


def get_recent_tires(limit: int = 10) -> list[dict]:
    """Повертає останні N товарів у нормалізованому форматі."""
    try:
        sheet = _get_sheet()
        all_rows = _safe_get_all_rows(sheet)
        return [_normalize_row(r) for r in all_rows[-limit:][::-1]]
    except Exception as e:
        logger.error(f"get_recent_tires error: {e}")
        return []


def get_all_ids() -> list[str]:
    """
    Повертає ВСІ ID з Tires і Диски (нормалізовані до 4-значного формату,
    напр. "82" → "0082"), без дублікатів, відсортовані. Використовується
    для діагностики (ℹ️ Інфо) — на відміну від get_recent_tires не обрізає
    список, показує геть усе, що є в базі.
    """
    ids: set[str] = set()

    try:
        sheet = _get_sheet()
        for raw in sheet.col_values(COL_ID)[1:]:
            raw = raw.strip()
            if raw.isdigit():
                ids.add(raw.zfill(4))
    except Exception as e:
        logger.error(f"get_all_ids (Tires) error: {e}")

    try:
        client = _get_client()
        felgen_sheet = client.open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
        for raw in felgen_sheet.col_values(FCOL_ID)[1:]:
            raw = raw.strip()
            if raw.isdigit():
                ids.add(raw.zfill(4))
    except Exception as e:
        logger.error(f"get_all_ids (Диски) error: {e}")

    return sorted(ids)


# ── Диски ─────────────────────────────────────────────────────────────────────

def get_felgen_by_id(felgen_id: str) -> Optional[dict]:
    """Повертає dict диска з листа 'Диски' по ID або None."""
    try:
        client = _get_client()
        sheet  = client.open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
        numeric = felgen_id.lstrip("0") or "0"
        cell = sheet.find(felgen_id, in_column=FCOL_ID) or sheet.find(numeric, in_column=FCOL_ID)
        if not cell:
            return None
        row_vals = sheet.row_values(cell.row)

        def g(col: int) -> str:
            idx = col - 1
            return row_vals[idx] if idx < len(row_vals) else ""

        return {
            "id":            g(FCOL_ID),
            "status":        g(FCOL_STATUS),
            "marke":         g(FCOL_MARKE),
            "modell":        g(FCOL_MODELL),
            "grosse":        g(FCOL_GROSSE),
            "pcd":           g(FCOL_PCD),
            "et":            g(FCOL_ET),
            "zoll":          g(FCOL_ZOLL),
            "dia":           g(FCOL_DIA),
            "loecher":       g(FCOL_LOECHER),
            "set":           g(FCOL_SET),
            "einkaufspreis": g(FCOL_EINKAUF_PR),
            "preis":         g(FCOL_VERKAUF_PR),
            "client":        g(FCOL_CLIENT),
            "verkaufsdatum": g(FCOL_VERKAUF_DAT),
            "einkaufsdatum": g(FCOL_EINKAUF_DAT),
            "item_type":     "felgen",
        }
    except Exception as e:
        logger.error(f"get_felgen_by_id error: {e}")
        return None


def get_felgen_stock() -> list[dict]:
    """Читає лист 'Диски' і повертає список дисків зі складу."""
    try:
        client = _get_client()
        sheet  = client.open_by_key(GOOGLE_SHEETS_ID).worksheet(FELGEN_SHEET_NAME)
        rows   = _safe_get_all_rows(sheet)
        result = []
        for row in rows:
            r = {k.strip(): v.strip() if isinstance(v, str) else v for k, v in row.items()}
            if not r.get("PCD"):
                continue
            result.append(r)
        return result
    except Exception as e:
        logger.error(f"get_felgen_stock error: {e}")
        return []


def find_felgen_for_car(pcd: str, et_min: int, et_max: int, zoll_list: list[int]) -> list[dict]:
    """Фільтрує диски зі складу за PCD (точний збіг), ET (±5) та Zoll."""
    stock = get_felgen_stock()
    result = []
    for f in stock:
        if f.get("PCD", "").strip() != pcd:
            continue
        try:
            f_et = int(str(f.get("ET", "")).strip())
        except (ValueError, TypeError):
            continue
        try:
            f_zoll = int(str(f.get("Zoll", "")).strip())
        except (ValueError, TypeError):
            continue
        if et_min - 5 <= f_et <= et_max + 5 and f_zoll in zoll_list:
            result.append(f)
    return result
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
    PHOTOS_SHEET_ID, PHOTOS_SHEET_NAME,
    PCOL_TIRE_ID, PCOL_TYPE, PCOL_CLOUDINARY_ID,
    PCOL_URL, PCOL_UPLOADED_AT, PCOL_USED_IN_POST, PCOL_INDEX,
)

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

# Назви заголовків, прив'язані до позицій колонок з конфіга (а не до тексту
# в рядку 1 самої таблиці). Передаються в get_all_records(expected_headers=...),
# щоб gspread не намагався сам визначати унікальність заголовків — він просто
# мапить ці фіксовані назви на колонки за позицією. Це усуває помилку
# "the header row in the worksheet is not unique", яка виникає коли в Google
# Sheets є дублікат або порожній заголовок у рядку 1.
_EXPECTED_HEADERS_BY_COL = {
    PCOL_TIRE_ID:       "Tire_ID",
    PCOL_TYPE:          "Type",
    PCOL_CLOUDINARY_ID: "Cloudinary_ID",
    PCOL_URL:            "URL",
    PCOL_UPLOADED_AT:   "Uploaded_At",
    PCOL_USED_IN_POST:  "Used_In_Post",
    PCOL_INDEX:         "Index",
}


def _expected_headers() -> list[str]:
    """
    Будує список заголовків за позицією колонки: ["", "Tire_ID", "Type", ...].
    Колонка A (порожня/автонумерація рядків) отримує заголовок "" — gspread
    очікує список довжиною = кількості колонок з даними, починаючи з A.
    """
    max_col = max(_EXPECTED_HEADERS_BY_COL)
    return [_EXPECTED_HEADERS_BY_COL.get(col, "") for col in range(1, max_col + 1)]


def _get_sheet() -> gspread.Worksheet:
    creds = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
    client = gspread.authorize(creds)
    return client.open_by_key(PHOTOS_SHEET_ID).worksheet(PHOTOS_SHEET_NAME)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def _cloudinary_id_from_url(url: str) -> str:
    """Витягує public_id з Cloudinary URL"""
    # https://res.cloudinary.com/.../carwheel/tires/0001/quick.jpg
    # → carwheel/tires/0001/quick
    try:
        path = url.split("/upload/")[-1]
        # прибираємо версію (v1234567890/) якщо є
        parts = path.split("/")
        if parts[0].startswith("v") and parts[0][1:].isdigit():
            parts = parts[1:]
        # прибираємо розширення
        parts[-1] = parts[-1].rsplit(".", 1)[0]
        return "/".join(parts)
    except Exception:
        return url


def add_photo(tire_id: str, photo_type: str, url: str, index: int = 0) -> bool:
    """
    Додає один запис фото в photos-таблицю.

    photo_type: "quick" або "gallery"
    index: порядковий номер для gallery-фото (1, 2, 3...), для quick = 0
    """
    try:
        sheet = _get_sheet()
        cloudinary_id = _cloudinary_id_from_url(url)

        # Пишемо починаючи з колонки B (PCOL_TIRE_ID=2).
        # append_row + value_range_option вказує стартову колонку явно,
        # щоб не покладатись на leading empty strings.
        row = [
            tire_id,                                  # B — Tire_ID
            photo_type,                               # C — Type
            cloudinary_id,                            # D — Cloudinary_ID
            url,                                      # E — URL
            _now(),                                   # F — Uploaded_At
            "FALSE",                                  # G — Used_In_Post
            index if photo_type == "gallery" else 0,  # H — Index
        ]

        # Записуємо в діапазон B:H поточного порожнього рядка
        next_row = len(sheet.col_values(PCOL_TIRE_ID)) + 1
        start_cell = f"B{next_row}"
        end_cell   = f"H{next_row}"
        sheet.update(f"{start_cell}:{end_cell}", [row], value_input_option="USER_ENTERED")
        logger.info(f"Photos sheet: added {photo_type} for {tire_id} (index={index})")
        return True

    except Exception as e:
        logger.error(f"add_photo error: {e}")
        return False


def get_photos(tire_id: str, photo_type: Optional[str] = None) -> list[dict]:
    """
    Повертає всі фото для tire_id.
    photo_type: "quick" / "gallery" / None (всі)
    Сортування: quick першим, потім gallery за index.
    """
    try:
        sheet = _get_sheet()
        all_rows = sheet.get_all_records(expected_headers=_expected_headers())

        def match(r):
            if str(r.get("Tire_ID", "")).strip() != tire_id:
                return False
            if photo_type and r.get("Type", "").strip() != photo_type:
                return False
            return True

        rows = [r for r in all_rows if match(r)]

        def sort_key(r):
            t = r.get("Type", "")
            idx = int(r.get("Index", 0) or 0)
            return (0, 0) if t == "quick" else (1, idx)

        rows.sort(key=sort_key)
        return rows

    except Exception as e:
        logger.error(f"get_photos error: {e}")
        return []


def get_gallery_urls(tire_id: str) -> list[str]:
    """Повертає список URL галереї (тільки gallery-фото, відсортовані за Index)"""
    photos = get_photos(tire_id, photo_type="gallery")
    return [p["URL"] for p in photos if p.get("URL")]


def get_quick_url(tire_id: str) -> str:
    """Повертає URL швидкого фото або порожній рядок"""
    photos = get_photos(tire_id, photo_type="quick")
    return photos[0]["URL"] if photos else ""


def get_gallery_count(tire_id: str) -> int:
    """Кількість gallery-фото"""
    return len(get_photos(tire_id, photo_type="gallery"))


def mark_used_in_post(tire_id: str) -> bool:
    """Позначає всі gallery-фото товару як Used_In_Post = TRUE"""
    try:
        sheet = _get_sheet()
        all_rows = sheet.get_all_records(expected_headers=_expected_headers())
        # get_all_records повертає рядки починаючи з row 2
        for i, row in enumerate(all_rows, start=2):
            if (str(row.get("Tire_ID", "")).strip() == tire_id
                    and row.get("Type", "").strip() == "gallery"):
                sheet.update_cell(i, PCOL_USED_IN_POST, "TRUE")
        logger.info(f"Marked gallery photos as used for {tire_id}")
        return True
    except Exception as e:
        logger.error(f"mark_used_in_post error: {e}")
        return False
```


## app/cloudinary_handler.py
```python
"""
cloudinary_handler.py
──────────────────────
Модуль для роботи з Cloudinary API (завантаження, пошук та видалення фото).
Включає автоматичну нормалізацію ID лотів до 4-значного формату (напр., 22 -> 0022).
"""
from __future__ import annotations
import logging
import cloudinary
import cloudinary.uploader
import cloudinary.api
from config import CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, CLOUDINARY_API_SECRET

logger = logging.getLogger(__name__)

# Налаштування Cloudinary API
cloudinary.config(
    cloud_name=CLOUDINARY_CLOUD_NAME,
    api_key=CLOUDINARY_API_KEY,
    api_secret=CLOUDINARY_API_SECRET,
    secure=True,
)

FOLDER_BASE = "tires"

def _folder(tire_id: str) -> str:
    """
    Повертає шлях до папки з автоматичною нормалізацією ID.
    Приводить "22" або " 22 " до "0022", захищаючи від розбіжностей з базою.
    """
    normalized_id = str(tire_id).strip().zfill(4)
    return f"{FOLDER_BASE}/{normalized_id}"

def _public_id(tire_id: str, index: int) -> str:
    """БЕЗ папки в public_id — тільки ім'я файлу."""
    normalized_id = str(tire_id).strip().zfill(4)
    return f"{normalized_id}_{index}"

def _upload(photo_bytes: bytes, tire_id: str, filename: str) -> tuple[str, str]:
    """Базовий upload — folder окремо, filename окремо."""
    result = cloudinary.uploader.upload(
        photo_bytes,
        public_id=filename,
        folder=_folder(tire_id),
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
    normalized_id = str(tire_id).strip().zfill(4)
    return _upload(photo_bytes, tire_id, f"{normalized_id}_quick")

def upload_gallery_photo(
    photo_bytes: bytes,
    tire_id: str,
    index: int,
) -> tuple[str, str]:
    normalized_id = str(tire_id).strip().zfill(4)
    return _upload(photo_bytes, tire_id, f"{normalized_id}_{index}")

def get_all_photo_urls(tire_id: str) -> list[str]:
    """
    Шукає ВСІ фотографії у папці лоту в Cloudinary та повертає їх відсортованими.
    """
    try:
        result = (
            cloudinary.Search()
            .expression(f"folder:{_folder(tire_id)}")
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
        logger.info(f"Found {len(urls)} photos for {tire_id} in Cloudinary")
        return urls
    except Exception as e:
        logger.error(f"Cloudinary list error for {tire_id}: {e}")
        return []

def get_gallery_count(tire_id: str) -> int:
    urls = get_all_photo_urls(tire_id)
    return sum(1 for u in urls if "_quick" not in u)


# ==============================================================================
# ДІАГНОСТИКА (для "ℹ️ Інфо" в боті)
# ==============================================================================

def get_folder_photo_index() -> dict[str, dict]:
    """
    Один bulk-запит по всій папці tires/* (з пагінацією) — читає стан фото
    по КОЖНОМУ ID прямо з назв файлів (public_id), без окремого запиту на
    кожен товар. Значно дешевше за виклик get_all_photo_urls() в циклі.

    Повертає:
        {"0082": {"has_quick": True, "gallery_count": 3}, ...}

    ID, яких немає серед ключів — не мають в Cloudinary ЖОДНОГО фото
    (тобто позиція ніколи не проходила через бот — /add чи /scan завжди
    завантажують хоча б одне фото одразу при збереженні).
    """
    index: dict[str, dict] = {}
    try:
        next_cursor = None
        while True:
            query = (
                cloudinary.Search()
                .expression(f"folder:{FOLDER_BASE}/*")
                .max_results(500)
            )
            if next_cursor:
                query = query.next_cursor(next_cursor)
            result = query.execute()

            for r in result.get("resources", []):
                parts = r["public_id"].split("/")
                if len(parts) < 2:
                    continue
                folder_id = parts[-2]          # tires/0082/0082_quick → "0082"
                filename  = parts[-1]
                entry = index.setdefault(folder_id, {"has_quick": False, "gallery_count": 0})
                if filename.endswith("_quick"):
                    entry["has_quick"] = True
                else:
                    entry["gallery_count"] += 1

            next_cursor = result.get("next_cursor")
            if not next_cursor:
                break
    except Exception as e:
        logger.error(f"Cloudinary get_folder_photo_index error: {e}")

    return index

# ==============================================================================
# ФУНКЦІЇ ДЛЯ ФОЛБЕКУ ТА СУМІСНОСТІ
# ==============================================================================

def get_only_gallery_urls(tire_id: str) -> list[str]:
    """
    Повертає тільки фото галереї (БЕЗ головного фото _quick).
    Використовувати як fallback, якщо в photos_sheet порожньо.
    """
    all_urls = get_all_photo_urls(tire_id)
    return [url for url in all_urls if "_quick" not in url]

def get_all_resources(tire_id: str) -> list[dict]:
    """Повертає всі ресурси Cloudinary для конкретної шини."""
    try:
        result = (
            cloudinary.Search()
            .expression(f"folder:{_folder(tire_id)}")
            .max_results(100)
            .execute()
        )
        return result.get("resources", [])
    except Exception as e:
        logger.error(f"Cloudinary search error for {tire_id}: {e}")
        return []

def delete_all_photos(tire_id: str) -> int:
    """Видаляє всі фото шини з Cloudinary. Повертає кількість видалених файлів."""
    try:
        resources = get_all_resources(tire_id)
        deleted = 0
        for resource in resources:
            public_id = resource["public_id"]
            cloudinary.uploader.destroy(
                public_id,
                resource_type="image",
                invalidate=True,
            )
            deleted += 1
            logger.info(f"Deleted {public_id}")
            
        logger.info(f"Deleted {deleted} photos from {_folder(tire_id)}")
        return deleted
    except Exception as e:
        logger.error(f"Cloudinary delete error for {tire_id}: {e}")
        return 0

def replace_photos(
    tire_id: str,
    quick_photo: bytes | None,
    gallery_photos: list[bytes],
) -> list[str]:
    """Повністю замінює комплект фото: видаляє старі та завантажує нові."""
    delete_all_photos(tire_id)
    uploaded_urls = []
    try:
        if quick_photo:
            url, _ = upload_quick_photo(quick_photo, tire_id)
            uploaded_urls.append(url)
            
        for index, photo_bytes in enumerate(gallery_photos, start=1):
            url, _ = upload_gallery_photo(photo_bytes, tire_id, index)
            uploaded_urls.append(url)
            
        logger.info(f"Replaced photos for {tire_id}. Uploaded: {len(uploaded_urls)}")
        return uploaded_urls
    except Exception as e:
        logger.error(f"Photo replace error for {tire_id}: {e}")
        return []

def delete_quick_photo(tire_id: str) -> bool:
    """Видаляє тільки головне фото."""
    try:
        normalized_id = str(tire_id).strip().zfill(4)
        public_id = f"{_folder(tire_id)}/{normalized_id}_quick"
        cloudinary.uploader.destroy(
            public_id,
            resource_type="image",
            invalidate=True,
        )
        logger.info(f"Deleted quick photo for {tire_id}")
        return True
    except Exception as e:
        logger.error(f"Quick photo delete error for {tire_id}: {e}")
        return False
```


## app/post_generator.py
```python
from __future__ import annotations

import re
import logging

logger = logging.getLogger(__name__)

# ── OEM-марки ─────────────────────────────────────────────────────────────────

_OEM_BRANDS = {"toyota", "bmw", "vw"}


def _is_oem(marke: str) -> bool:
    return marke.strip().lower() in _OEM_BRANDS


# ── Повний рядок розміру ──────────────────────────────────────────────────────

def _full_grosse(item: dict) -> str:
    """
    Збирає повний рядок розміру шини: "195/60" + "R15C" → "195/60 R15C".
    Якщо felgentyp порожній — повертає тільки grosse.
    """
    from sheets import join_grosse
    return join_grosse(
        str(item.get("grosse")    or ""),
        str(item.get("felgentyp") or ""),
    )


def _felgen_grosse(item: dict) -> str:
    """
    Розмір диска для секції Felgen у комплекті: item["felgen_grosse"] ("7Jx17").
    Якщо порожньо — fallback на zoll ("17 Zoll").
    """
    fg = str(item.get("felgen_grosse") or "").strip()
    if fg:
        return fg
    zoll = str(item.get("zoll") or "").strip()
    return f"{zoll} Zoll" if zoll else ""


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


# ── Нормалізація ET ───────────────────────────────────────────────────────────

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
    cleaned = re.sub(r"[^\d]", "", str(tid))
    if cleaned.isdigit():
        return str(int(cleaned))
    return str(tid).strip()


# ── Список авто з wheel_database ──────────────────────────────────────────────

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
    pcd_raw = re.sub(r"\s+", "", pcd_raw).lower()  # "5X112" → "5x112"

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

    all_models = [shorten(r.spec.model) for r in results if r.status in ("✅", "⚠️")]

    result = _group_by_brand(all_models)
    if not result:
        logger.warning("_build_passend_section: check_fitment не знайшов відповідних авто")
        return ""
    return result


def _normalize_grosse(grosse: str) -> str:
    """
    Нормалізує рядок розміру шини до формату з "R":
      "195/60 15"  → "195/60 R15"
      "195/60-15"  → "195/60 R15"
      "195/60 R15C" → без змін
    """
    if not grosse:
        return grosse
    # Якщо вже є R — нічого не міняємо
    if re.search(r"R\s*\d{2}", grosse, re.IGNORECASE):
        return grosse
    # Дефісний або просто пробіл перед числом в кінці: "195/60-15", "195/60 15"
    normalized = re.sub(r"[-\s]+(\d{2})\s*$", r" R\1", grosse.strip())
    return normalized


def _build_passend_reifen(grosse_full: str) -> str:
    """Список авто для шини по повному розміру ("195/60 R15C")."""
    if not grosse_full:
        return ""
    try:
        from wheel_database import check_fitment_by_tyre_size
    except ImportError:
        logger.warning("wheel_database не доступна")
        return ""
    grosse_norm = _normalize_grosse(grosse_full)
    logger.info(f"_build_passend_reifen: grosse_full={grosse_full!r} → normalized={grosse_norm!r}")
    models = check_fitment_by_tyre_size(grosse_norm)
    logger.info(f"_build_passend_reifen: знайдено моделей={len(models)}: {models}")
    if not models:
        return ""
    return _group_by_brand(models)


def _group_by_brand(models: list) -> str:
    """['VW Polo V', 'VW Golf IV', 'BMW 3er'] → '▪ VW Polo, Golf\n▪ BMW 3er'"""
    brand_models: dict = {}
    seen: set = set()
    for name in models:
        parts = name.strip().split(None, 1)
        if not parts:
            continue
        brand = parts[0]
        model_full = parts[1] if len(parts) > 1 else ""
        model_short = model_full.split()[0] if model_full else brand
        key = f"{brand}:{model_short}"
        if key in seen:
            continue
        seen.add(key)
        brand_models.setdefault(brand, []).append(model_short)

    lines = []
    for brand, mods in list(brand_models.items())[:6]:
        lines.append(f"▪ {brand} {', '.join(mods)}")
    return "\n".join(lines)


# ── Zustand варіації ──────────────────────────────────────────────────────────

import hashlib


def _zustand(item_id: str) -> str:
    variants = [
        "Guter gebrauchter Zustand.\nNormale Gebrauchsspuren vorhanden, keine Beschädigungen.",
        "Gepflegter Gebrauchtartikel in gutem Zustand.\nKleinere Gebrauchsspuren sind vorhanden.",
        "Guter Zustand für das Alter.\nNormale Gebrauchsspuren und kleinere Kratzer vorhanden.",
    ]
    idx = int(hashlib.md5(str(item_id).encode()).hexdigest(), 16) % len(variants)
    return variants[idx]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _fmt(val, fallback="") -> str:
    return str(val).strip() if val else fallback


def _get_li(item: dict) -> str:
    """Belastungsindex (колонка T у Sheet)."""
    return _fmt(item.get("belastung"))


def _get_gi(item: dict) -> str:
    """Geschwindigkeitsindex (колонка U у Sheet)."""
    return _fmt(item.get("geschw"))


def _col(label: str, value: str, width: int = 25) -> str:
    """Рядок із вирівняним лейблом: '  Hersteller:            Bridgestone'"""
    if not value:
        return ""
    return f"  {label + ':':<{width}}{value}"


def _passend_lines(passend: str, pcd: str = "") -> str:
    """Форматує блок 'Passend u.a. für' з окремими рядками через тире."""
    if not passend:
        return ""
    cars = [line.lstrip("▪ ").strip() for line in passend.splitlines() if line.strip()]
    lines = "\n".join(f"  — {car}" for car in cars)
    suffix = f"\n  — Weitere Fahrzeuge mit Lochkreis {pcd}" if pcd else ""
    return lines + suffix


# ══════════════════════════════════════════════════════════════════════════════
# ТАЙТЛИ — єдині на тип, використовуються у всіх варіантах
# ══════════════════════════════════════════════════════════════════════════════

def _title_felgen(item: dict, passend: str) -> str:
    """Com4Wheels 15 Zoll Alufelgen 4x108 ET27 Peugeot Citroën Ford"""
    marke    = _fmt(item.get("felgen_marke"))
    zoll     = _fmt(item.get("zoll"))
    pcd      = _fmt(item.get("pcd"))
    et_raw   = _fmt(item.get("et"))
    original = "Original " if _is_oem(marke) else ""
    et_clean = re.sub(r"(?i)^et", "", et_raw).strip()

    car_brands: list[str] = []
    for line in (passend or "").splitlines():
        brand = line.lstrip("▪• ").strip().split()[0] if line.strip() else ""
        if brand and brand not in car_brands:
            car_brands.append(brand)
        if len(car_brands) >= 3:
            break
    cars_str = (" " + " ".join(car_brands)) if car_brands else ""

    return f"{original}{marke} {zoll} Zoll Alufelgen {pcd} ET{et_clean}{cars_str}"


def _title_komplett(item: dict, passend: str) -> str:
    """Audi Alufelgen 17 Zoll 5x112 ET56 mit Winterreifen 225/45 R17 8mm"""
    fmarke   = _fmt(item.get("felgen_marke"))
    zoll     = _fmt(item.get("zoll"))
    pcd      = _fmt(item.get("pcd"))
    et_raw   = _fmt(item.get("et"))
    grosse   = _full_grosse(item)
    saison   = _fmt(item.get("saison"))
    profil   = _fmt(item.get("profil_mm"))
    original = "Original " if _is_oem(fmarke) else ""
    et_clean = re.sub(r"(?i)^et", "", et_raw).strip()

    saison_label = saison + "reifen" if saison else "Reifen"
    profil_str   = f" {profil}mm" if profil else ""

    return f"{original}{fmarke} Alufelgen {zoll} Zoll {pcd} ET{et_clean} mit {saison_label} {grosse}{profil_str}"


def _title_reifen(item: dict) -> str:
    """4x Sommerreifen Continental 215/65 R16 98H"""
    s      = _fmt(item.get("set"), "4")
    marke  = _fmt(item.get("marke"))
    grosse = _full_grosse(item)
    saison = _fmt(item.get("saison"))
    li     = _get_li(item)
    gi     = _get_gi(item)

    saison_label = saison + "reifen" if saison else "Reifen"
    index_str    = f" {li}{gi}" if (li or gi) else ""

    return f"{s}x {saison_label} {marke} {grosse}{index_str}"


# ══════════════════════════════════════════════════════════════════════════════
# ВАРІАНТ A — оригінальний стиль (існуючий)
# ══════════════════════════════════════════════════════════════════════════════

def _post_reifen_a(item: dict, index_str: str) -> str:
    s          = _fmt(item.get("set"), "4")
    marke      = _fmt(item.get("marke"))
    modell     = _fmt(item.get("modell"))
    grosse     = _full_grosse(item)
    saison     = _fmt(item.get("saison"))
    dot        = _fmt(item.get("dot"))
    profil     = _fmt(item.get("profil_mm"))
    tid        = _fmt_id(item.get("id", ""))
    comment    = _fmt(item.get("comment"))

    comment_block = f"\n{comment}\n" if comment else ""

    passend = _build_passend_reifen(grosse)
    if not passend:
        passend = _build_passend_section(item)
    if passend:
        lines = "\n".join(
            f"  — {line.lstrip('▪ ').strip()}"
            for line in passend.splitlines() if line.strip()
        )
        passend_block = f"\nPassend für viele Modelle, z. B.:\n{lines}\n"
    else:
        passend_block = ""

    title = _title_reifen(item)
    return (
        f"{title}\n\n"
        f"Zum Verkauf stehen {s} Sommerreifen der Premium-Marke {marke}.\n\n"
        f"{marke} {modell}\n"
        f"{grosse} {index_str}\n"
        f"DOT {dot}\n"
        f"Profil ca. {profil} mm\n"
        f"{comment_block}\n"
        f"Die Reifen befinden sich in einem sehr guten gebrauchten Zustand.\n\n"
        f"✅ Keine Beschädigungen\n"
        f"✅ Keine Schnitte\n"
        f"✅ Gleichmäßiges Profil\n"
        f"✅ Sofort einsatzbereit\n"
        f"{passend_block}\n"
        f"✅ Montage möglich\n"
        f"✅ Abholung oder Lieferung möglich\n\n"
        f"Außerdem haben wir eine große Auswahl an gebrauchten Reifen und Alufelgen auf Lager – für jedes Budget.\n\n"
        f"Bei Fragen gerne melden.\n"
        f"Schnelle Antwort.\n\n"
        f"{tid}"
    )


def _post_felgen_a(item: dict, passend: str) -> str:
    s      = _fmt(item.get("set"), "4")
    marke  = _fmt(item.get("felgen_marke"))
    zoll   = _fmt(item.get("zoll"))
    pcd    = _fmt(item.get("pcd"))
    et     = _fmt(item.get("et"))
    dia    = _fmt(item.get("dia"))
    loch   = _fmt(item.get("lochzahl"))
    kba    = _fmt(item.get("felgen_modell"))
    grosse = _full_grosse(item)
    tid    = _fmt_id(item.get("id", ""))

    original = "Original " if _is_oem(marke) else ""
    title    = _title_felgen(item, passend)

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
        felg_lines.append(f"Größe: {grosse}")
    felgendaten_block = "\n".join(felg_lines)

    zustand = _zustand(tid)
    passend_block = f"{passend}\n" if passend else ""

    return (
        f"{title}\n\n"
        f"{felgendaten_block}\n\n\n"
        f"Zustand:\n"
        f"{zustand}\n\n\n"
        f"Passend u.a. für:\n"
        f"{passend_block}"
        f"Bitte selbst prüfen, ob die Felgen zu Ihrem Fahrzeug passen.\n\n"
        f"✅ Montage möglich\n\n"
        f"Große Auswahl an gebrauchten Reifen & Alufelgen laufend auf Lager.\n"
        f"Bei Interesse gerne melden — schnelle Antwort!\n\n"
        f"{tid}"
    )


def _post_komplett_a(item: dict, index_str: str, passend: str) -> str:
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
    reifen_grosse = _full_grosse(item)       # розмір шини: "205/45 R17"
    disk_grosse   = _felgen_grosse(item)     # розмір диска: "7Jx17"
    saison   = _fmt(item.get("saison"))
    dot      = _fmt(item.get("dot"))
    profil   = _fmt(item.get("profil_mm"))
    tid      = _fmt_id(item.get("id", ""))
    comment  = _fmt(item.get("comment"))

    original     = "Original " if _is_oem(fmarke) else ""
    saison_label = saison + "reifen" if saison else "Reifen"
    title        = _title_komplett(item, passend)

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
    if disk_grosse:
        felg_lines.append(f"Größe: {disk_grosse}")   # 7Jx17, не 205/45 R17
    felgendaten_block = "\n".join(felg_lines)

    comment_block = f"\n{comment}\n" if comment else ""
    passend_block = f"{passend}\n" if passend else ""
    zustand = _zustand(tid)

    return (
        f"{title}\n\n"
        f"{felgendaten_block}\n\n"
        f"Reifen:\n"
        f"{rmarke} {rmodell}\n"
        f"{reifen_grosse} {index_str}\n"
        f"DOT {dot}\n"
        f"Profil: {profil} mm\n"
        f"{comment_block}\n\n"
        f"Zustand:\n"
        f"{zustand}\n\n\n"
        f"Passend u.a. für:\n"
        f"{passend_block}"
        f"Bitte selbst prüfen, ob die Felgen zu Ihrem Fahrzeug passen.\n\n"
        f"✅ Montage möglich\n\n"
        f"Große Auswahl an gebrauchten Reifen & Alufelgen laufend auf Lager.\n"
        f"Bei Interesse gerne melden — schnelle Antwort!\n\n"
        f"{tid}"
    )


# ══════════════════════════════════════════════════════════════════════════════
# ВАРІАНТ B — новий стиль з вирівняними полями та чіткими розділами
# ══════════════════════════════════════════════════════════════════════════════

def _post_reifen_b(item: dict, index_str: str) -> str:
    s       = _fmt(item.get("set"), "4")
    marke   = _fmt(item.get("marke"))
    modell  = _fmt(item.get("modell"))
    grosse  = _full_grosse(item)
    saison  = _fmt(item.get("saison"))
    dot     = _fmt(item.get("dot"))
    profil  = _fmt(item.get("profil_mm"))
    tid     = _fmt_id(item.get("id", ""))
    comment = _fmt(item.get("comment"))

    li      = _get_li(item)
    gi      = _get_gi(item)

    passend_raw = _build_passend_reifen(grosse)
    if not passend_raw:
        passend_raw = _build_passend_section(item)
    if passend_raw:
        cars = [line.lstrip("▪ ").strip() for line in passend_raw.splitlines() if line.strip()]
        passend_block = "\n".join(f"  — {c}" for c in cars) + "\n  — Weitere Fahrzeuge mit der Reifengroesse " + grosse
    else:
        passend_block = f"  — Weitere Fahrzeuge mit der Reifengroesse {grosse}"

    comment_block = f"\nHinweis: {comment}\n" if comment else ""

    w = 26  # ширина колонки лейблів
    title = _title_reifen(item)
    return (
        f"{title}\n"
        f"\n"
        f"Zum Verkauf stehen {s} {saison}reifen der Marke {marke} in gutem Zustand.\n"
        f"\n"
        f"Technische Daten:\n"
        f"{_col('Hersteller', marke, w)}\n"
        f"{_col('Modell', modell, w)}\n"
        f"{_col('Größe', grosse, w)}\n"
        f"{_col('Saison', saison, w)}\n"
        f"{_col('Lastindex / Geschw.', f'{li} / {gi}' if li or gi else '', w)}\n"
        f"{_col('DOT', dot, w)}\n"
        f"{_col('Profil', f'ca. {profil} mm', w)}\n"
        f"{comment_block}"
        f"\n"
        f"Alle {s} Reifen gleichmäßig abgefahren, keine Flicken, keine Risse.\n"
        f"\n"
        f"Passend u.a. für:\n"
        f"{passend_block}\n"
        f"Kompatibilität bitte vor dem Kauf prüfen.\n"
        f"\n"
        f"Montage möglich.\n"
        f"Bei Interesse oder Fragen gerne melden.\n"
        f"\n"
        f"{tid}"
    )


def _post_felgen_b(item: dict, passend: str) -> str:
    marke  = _fmt(item.get("felgen_marke"))
    pcd    = _fmt(item.get("pcd"))
    et     = _fmt(item.get("et"))
    dia    = _fmt(item.get("dia"))
    kba    = _fmt(item.get("felgen_modell"))
    grosse = _full_grosse(item)
    tid    = _fmt_id(item.get("id", ""))

    original = "Original " if _is_oem(marke) else ""
    title    = _title_felgen(item, passend)

    # Форматуємо KBA
    kba_line = ""
    if kba and kba not in ("-", ""):
        kba_str = kba if kba.upper().startswith("KBA") else f"KBA: {kba}"
        kba_line = f"• {kba_str}\n"

    # Форматуємо DIA
    dia_line = f"• Nabenbohrung (DIA): {dia} mm\n" if dia else ""

    # Форматуємо список авто
    passend_lines = ""
    if passend:
        cars = [line.lstrip("▪ ").strip() for line in passend.splitlines() if line.strip()]
        passend_lines = "\n".join(f"• {car}" for car in cars) + "\n\n"

    pcd_text = pcd if pcd else "Ihres Fahrzeugs"
    passend_lines += f"• Weitere Modelle mit Lochkreis {pcd_text}\n"

    return (
        f"{title}\n"
        f"\n"
        f"{original}{marke} Alufelgen in gutem gebrauchtem Zustand.\n"
        f"Normale Gebrauchsspuren vorhanden, keine Beschädigungen.\n"
        f"\n"
        f"Technische Daten:\n"
        f"\n"
        f"• Hersteller: {original}{marke}\n"
        f"{kba_line}"
        f"• Größe: {grosse}\n"
        f"\n"
        f"• Lochkreis: {pcd}\n"
        f"• ET{et}\n"
        f"{dia_line}"
        f"\n\n"
        f"Passend für:\n"
        f"\n"
        f"{passend_lines}"
        f" \n"
        f"Auf Wunsch können passende Sommer-, Winter- oder Ganzjahresreifen montiert werden.\n"
        f"\n"
        f"Bitte prüfen Sie selbst, ob die Felgen für Ihr Fahrzeug geeignet sind.\n"
        f"Weitere Räder und Fahrzeugteile finden Sie in unseren anderen Anzeigen.\n"
        f"\n"
        f"Bei Interesse gern melden – schnelle Antwort!\n"
        f"\n"
        f"ID: {tid}"
    )


def _post_komplett_b(item: dict, index_str: str, passend: str) -> str:
    s       = _fmt(item.get("set"), "4")
    fmarke  = _fmt(item.get("felgen_marke"))
    fmodell = _fmt(item.get("felgen_modell"))
    zoll    = _fmt(item.get("zoll"))
    pcd     = _fmt(item.get("pcd"))
    et      = _fmt(item.get("et"))
    dia     = _fmt(item.get("dia"))
    loch    = _fmt(item.get("lochzahl"))
    rmarke  = _fmt(item.get("marke"))
    rmodell = _fmt(item.get("modell"))
    reifen_grosse = _full_grosse(item)       # розмір шини: "205/45 R17"
    disk_grosse   = _felgen_grosse(item)     # розмір диска: "7Jx17"
    saison  = _fmt(item.get("saison"))
    dot     = _fmt(item.get("dot"))
    profil  = _fmt(item.get("profil_mm"))
    tid     = _fmt_id(item.get("id", ""))
    comment = _fmt(item.get("comment"))

    original     = "Original " if _is_oem(fmarke) else ""
    saison_label = saison + "reifen" if saison else "Reifen"
    kba_str      = (fmodell if fmodell.upper().startswith("KBA") else f"KBA {fmodell}") if fmodell and fmodell not in ("-", "") else ""
    title        = _title_komplett(item, passend)

    li = _get_li(item)
    gi = _get_gi(item)

    # Розмір диска: якщо є felgen_grosse ("7Jx17") — показуємо його,
    # інакше fallback на "zoll Zoll"
    disk_grosse_display = disk_grosse if disk_grosse else f"{zoll} Zoll"

    passend_block = _passend_lines(passend, pcd)
    comment_block = f"\nHinweis: {comment}\n" if comment else ""
    zustand       = _zustand(tid)

    w = 22
    return (
        f"{title}\n"
        f"\n"
        f"{original}{fmarke} Alufelgen mit montierten {rmarke} {saison_label} —\n"
        f"kompletter {saison}satz, direkt fahrbereit.\n"
        f"\n"
        f"Felgen:\n"
        f"{_col('Hersteller', original + fmarke, w)}\n"
        + (f"{_col('Teilenummer', kba_str, w)}\n" if kba_str else "")
        + f"{_col('Größe', disk_grosse_display, w)}\n"   # 7Jx17, не 205/45 R17
        f"{_col('Lochkreis', pcd, w)}\n"
        f"{_col('Einpresstiefe', f'ET{et}', w)}\n"
        + (f"{_col('Nabenbohrung', f'{dia} mm', w)}\n" if dia else "")
        + (f"{_col('Lochanzahl', f'{loch}-Loch', w)}\n" if loch else "")
        + f"\n"
        f"Reifen:\n"
        f"{_col('Hersteller', rmarke, w)}\n"
        f"{_col('Modell', rmodell, w)}\n"
        f"{_col('Größe', reifen_grosse, w)}\n"           # 205/45 R17
        f"{_col('Saison', saison, w)}\n"
        + (f"{_col('Lastindex / Geschw.', f'{li} / {gi}', w)}\n" if li or gi else "")
        + f"{_col('DOT', dot, w)}\n"
        f"{_col('Profil', f'ca. {profil} mm', w)}\n"
        f"{comment_block}"
        f"\n"
        f"Zustand:\n"
        f"{zustand}\n"
        f"\n"
        f"Passend u.a. für:\n"
        f"{passend_block}\n"
        f"Kompatibilität bitte vor dem Kauf prüfen.\n"
        f"\n"
        f"Montage möglich.\n"
        f"Bei Interesse gerne melden.\n"
        f"\n"
        f"{tid}"
    )


# ══════════════════════════════════════════════════════════════════════════════
# Головна функція — повертає обидва варіанти
# ══════════════════════════════════════════════════════════════════════════════

def generate_kleinanzeigen_post(item: dict) -> str:
    """
    Повертає текст оголошення — рандомно варіант A (оригінальний)
    або B (вирівняні поля). Повертає str, сумісно з bot.py.
    """
    import random

    belastung = _get_li(item)
    geschw    = _get_gi(item)
    index_str = f"{belastung}{geschw}".strip()

    item_type = _detect_type(item)

    logger.info(
        f"generate_kleinanzeigen_post: ID={item.get('id')} type={item_type} "
        f"grosse={item.get('grosse')!r} felgentyp={item.get('felgentyp')!r} "
        f"pcd={item.get('pcd')!r} et={item.get('et')!r} zoll={item.get('zoll')!r}"
    )

    passend = ""
    if item_type in ("felgen", "komplettraeder"):
        passend = _build_passend_section(item)

    if item_type == "reifen":
        variants = [
            _post_reifen_a(item, index_str),
            _post_reifen_b(item, index_str),
        ]
    elif item_type == "felgen":
        variants = [
            _post_felgen_a(item, passend),
            _post_felgen_b(item, passend),
        ]
    else:
        variants = [
            _post_komplett_a(item, index_str, passend),
            _post_komplett_b(item, index_str, passend),
        ]

    chosen = random.choice(variants)
    variant_label = "A" if chosen is variants[0] else "B"
    logger.info(f"Post generated: ID={item.get('id')} type={item_type} variant={variant_label}")
    return chosen
```


## app/wheel_database.py
```python
"""
wheel_database.py
─────────────────
Дані: wheel-size.com, wheelfitment.eu, sizemywheels.com + офіційні специфікації

Покриття:
  VAG    — VW, Audi, Škoda, SEAT/Cupra
  BMW    — 1er–7er, X1–X7
  Mercedes — A/B/C/E/S-Klasse, GLC/GLE/GLS
  Opel   — Astra, Insignia, Corsa, Zafira, Mokka
  Ford   — Focus, Fiesta, Mondeo, Kuga, Puma
  Toyota — Corolla, Camry, RAV4, C-HR, Yaris, Land Cruiser
  Honda  — Civic, Accord, CR-V, HR-V
  Mazda  — 3, 6, CX-5, CX-30
  Hyundai/Kia — i30, Tucson, Santa Fe, Sportage, Stinger
  Renault — Megane, Clio, Kadjar, Arkana
  Volvo  — V40/V60/XC60/XC90
  Porsche — 911, Cayenne, Macan, Panamera
  Nissan  — Qashqai, X-Trail, Juke
  Subaru  — Impreza, Forester, Outback
  Peugeot — 206, 207, 208, 307, 308 I, 2008 I, Partner
  Citroën — C3, C4 I/II, Berlingo, DS3, Xsara Picasso

Перевірка:
  ✅  pcd збігається + ET у діапазоні + DIA <= dia кузова + Zoll у списку
  ⚠️  pcd збігається, але ET або Zoll поза діапазоном
  ❌  pcd не збігається або DIA завеликий
"""

from __future__ import annotations
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process


@dataclass
class WheelSpec:
    model:   str
    pcd:     str
    et_min:  int
    et_max:  int
    dia:     float
    zoll:    list[int]
    width_j: tuple[float, float] = (6.0, 9.0)
    notes:   str = ""


VAG_DB: list[WheelSpec] = [

    # ══ VW ═══════════════════════════════════════════════════════════════════

    WheelSpec("VW Polo V (6R/6C) 2009–2017",
              pcd="5x100", et_min=35, et_max=46, dia=57.1,
              zoll=[14, 15, 16, 17],
              notes="Stock ET46 R15; aftermarket ET35–46 OK"),

    WheelSpec("VW Polo VI (AW) 2017–2023",
              pcd="5x100", et_min=38, et_max=46, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET46 R16; aftermarket ET38–46 OK"),

    WheelSpec("VW Golf IV (1J) 1997–2006",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET43 R15; R4 R32 R18 ET35–38"),

    WheelSpec("VW Golf V (1K) 2003–2008",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET50 R16; aftermarket ET35–45"),

    WheelSpec("VW Golf VI (5K) 2008–2013",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET50 R16; R18 ET40–45 OK"),

    WheelSpec("VW Golf VII (5G) 2012–2020",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19, 20],
              notes="GTI stock ET49 R18; R19 ET40–51 OK"),

    WheelSpec("VW Golf VIII (CD1) 2020+",
              pcd="5x112", et_min=38, et_max=51, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="R18 ET38–51 stock; R20 ET40–51 OK"),

    WheelSpec("VW Passat B5/B5.5 (3B/3BG) 1996–2005",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET38 R15; R17 ET45 OK"),

    WheelSpec("VW Passat B6/B7 (3C) 2005–2014",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET42 R16; R18 ET33–50 OK"),

    WheelSpec("VW Passat B8 (3G) 2014–2023",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19, 20],
              notes="R18 ET40–44 stock; R20 ET33–50 OK"),

    WheelSpec("VW Arteon (3H) 2017+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[18, 19, 20],
              notes="Stock R18 ET33; R20 ET40–50 OK"),

    WheelSpec("VW Tiguan I (5N) 2007–2016",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="Stock ET33 R17; R19 ET40–50 OK"),

    WheelSpec("VW Tiguan II (AD) 2016+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="R18 ET40–43 stock; R20 ET33–50 OK"),

    WheelSpec("VW T-Roc (A1) 2017+",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[17, 18, 19],
              notes="R17 ET38–50 stock; R19 ET40–50 OK"),

    WheelSpec("VW T-Cross (C11) 2018+",
              pcd="5x100", et_min=38, et_max=46, dia=57.1,
              zoll=[16, 17, 18],
              notes="Stock ET38 R16; R18 ET40–46 OK"),

    WheelSpec("VW Touareg I/II (7L/7P) 2002–2018",
              pcd="5x130", et_min=50, et_max=60, dia=71.6,
              zoll=[17, 18, 19, 20, 21],
              notes="5x130 — Porsche/Touareg специфічний"),

    WheelSpec("VW Touareg III (CR7) 2018+",
              pcd="5x112", et_min=33, et_max=50, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="Перейшов на 5x112; DIA 66.6 — кільця для 57.1"),

    WheelSpec("VW Sharan / SEAT Alhambra 2010+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET42 R16; R18 ET33–50 OK"),

    WheelSpec("VW Caddy III/IV 2004+",
              pcd="5x112", et_min=45, et_max=55, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET55 R15; ET45–55 OK"),

    WheelSpec("VW Transporter T5/T6 2003+",
              pcd="5x120", et_min=55, et_max=62, dia=65.1,
              zoll=[16, 17, 18, 19, 20],
              notes="DIA 65.1! Stock ET62 R16; aftermarket ET55–62"),

    WheelSpec("VW ID.3 (E11) 2019+",
              pcd="5x112", et_min=38, et_max=54, dia=57.1,
              zoll=[18, 19, 20, 21],
              notes="R20 ET38–54 stock"),

    WheelSpec("VW ID.4 / ID.5 2020+",
              pcd="5x112", et_min=38, et_max=54, dia=57.1,
              zoll=[19, 20, 21],
              notes="R21 ET38–54 stock"),

    WheelSpec("VW ID.7 2023+",
              pcd="5x112", et_min=38, et_max=54, dia=57.1,
              zoll=[19, 20, 21],
              notes="R20 ET38 stock"),

    # ══ AUDI ══════════════════════════════════════════════════════════════════

    WheelSpec("Audi A1 (8X) 2010–2018",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET43 R16; S1 R18 ET35–43 OK"),

    WheelSpec("Audi A1 (GB) 2018+",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET43 R16; R18 ET35–43 OK"),

    WheelSpec("Audi A3 (8L) 1996–2003",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="5x100; aftermarket ET35–43 OK"),

    WheelSpec("Audi A3 (8P) 2003–2012",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET47 R16; S3 ET40 R18 OK"),

    WheelSpec("Audi A3 (8V) 2012–2020",
              pcd="5x112", et_min=35, et_max=51, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET47 R17; R18 ET35–51 OK"),

    WheelSpec("Audi A3 (8Y) 2020+",
              pcd="5x112", et_min=38, et_max=52, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="R18 ET38–52 stock; R20 ET40–52 OK"),

    WheelSpec("Audi A4 B5 (8D) 1994–2001",
              pcd="5x112", et_min=35, et_max=45, dia=57.1,
              zoll=[15, 16, 17],
              notes="Stock ET45 R15; R17 ET35 OK"),

    WheelSpec("Audi A4 B6/B7 (8E) 2000–2008",
              pcd="5x112", et_min=35, et_max=45, dia=57.1,
              zoll=[16, 17, 18],
              notes="Stock ET45 R16; RS4 R18 ET35 OK"),

    WheelSpec("Audi A4 B8 (8K) 2007–2015",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[16, 17, 18, 19],
              notes="DIA 66.6 — кільця для 57.1; ET28–45"),

    WheelSpec("Audi A4 B9 (8W) 2015+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; R19 ET28–45 stock"),

    WheelSpec("Audi A5 (8T/8F) 2007–2016",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; ET28–45 OK з кільцями"),

    WheelSpec("Audi A5 (F5) 2016+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[18, 19, 20],
              notes="DIA 66.6; R19 ET33 stock"),

    WheelSpec("Audi A6 C5 (4B) 1997–2005",
              pcd="5x112", et_min=35, et_max=45, dia=57.1,
              zoll=[16, 17, 18],
              notes="Stock ET45 R16; RS6 R18 ET35 OK"),

    WheelSpec("Audi A6 C6 (4F) 2004–2011",
              pcd="5x112", et_min=35, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; ET35–45 OK"),

    WheelSpec("Audi A6 C7 (4G) 2011–2018",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; R18 ET28–45 stock"),

    WheelSpec("Audi A6 C8 (4K) 2018+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="DIA 66.6; R20 ET28–45 stock"),

    WheelSpec("Audi A7 (4G/4K) 2010+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="DIA 66.6; R20 ET28–45 stock"),

    WheelSpec("Audi A8 D4/D5 2009+",
              pcd="5x112", et_min=25, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="DIA 66.6; R20 ET25–45 stock"),

    WheelSpec("Audi Q2 (GA) 2016+",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET43 R17; R19 ET38–50 OK"),

    WheelSpec("Audi Q3 (8U) 2011–2018",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[17, 18, 19],
              notes="Stock ET43 R17; R19 ET35–50 OK"),

    WheelSpec("Audi Q3 (F3) 2018+",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="Stock ET43 R18; R20 ET35–50 OK"),

    WheelSpec("Audi Q5 (8R) 2008–2017",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; R18 ET28–45 stock"),

    WheelSpec("Audi Q5 (FY) 2017+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="DIA 66.6; R20 ET28–45 stock"),

    WheelSpec("Audi Q7 (4L) 2005–2015",
              pcd="5x130", et_min=50, et_max=60, dia=71.6,
              zoll=[18, 19, 20, 21],
              notes="5x130 — Porsche/Touareg PCD"),

    WheelSpec("Audi Q7 (4M) 2015+",
              pcd="5x112", et_min=25, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21, 22],
              notes="DIA 66.6; R20 ET25–45 stock"),

    WheelSpec("Audi Q8 (4M) 2018+",
              pcd="5x112", et_min=25, et_max=45, dia=66.6,
              zoll=[20, 21, 22],
              notes="DIA 66.6; R21 ET25–45 stock"),

    WheelSpec("Audi TT (8N) 1998–2006",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[17, 18],
              notes="5x100; TT 225 R17 ET35 OK"),

    WheelSpec("Audi TT (8J/8S) 2006+",
              pcd="5x112", et_min=38, et_max=52, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="Stock ET52 R17; TTS/TTRS R19 ET38–52 OK"),

    WheelSpec("Audi e-tron / Q8 e-tron 2018+",
              pcd="5x112", et_min=25, et_max=45, dia=66.6,
              zoll=[19, 20, 21, 22],
              notes="DIA 66.6; R20 ET25–45 stock"),

    # ══ ŠKODA ══════════════════════════════════════════════════════════════════

    WheelSpec("Škoda Fabia I/II (6Y/5J) 1999–2014",
              pcd="5x100", et_min=38, et_max=46, dia=57.1,
              zoll=[14, 15, 16, 17],
              notes="Stock ET46 R14; R16 ET38–46 OK"),

    WheelSpec("Škoda Fabia III/IV (NJ/PJ) 2014+",
              pcd="5x100", et_min=38, et_max=46, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET46 R15; R17 ET38–46 OK"),

    WheelSpec("Škoda Octavia I (1U) 1996–2010",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[15, 16, 17],
              notes="5x100; ET38–43 stock"),

    WheelSpec("Škoda Octavia II (1Z) 2004–2013",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET50 R15; vRS R18 ET38–50 OK"),

    WheelSpec("Škoda Octavia III (5E) 2012–2020",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET50 R16; RS R18 ET38–50 OK"),

    WheelSpec("Škoda Octavia IV (NX) 2020+",
              pcd="5x112", et_min=38, et_max=51, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="R17 ET38–51 stock; R19 ET40–51 OK"),

    WheelSpec("Škoda Superb I/II (3U/3T) 2001–2015",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET42 R16; R18 ET33–50 OK"),

    WheelSpec("Škoda Superb III (3V) 2015+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="Stock ET42 R17; R19 ET33–50 OK"),

    WheelSpec("Škoda Kodiaq (NS) 2016+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="Stock ET33 R17; R20 ET40–50 OK"),

    WheelSpec("Škoda Karoq (NU) 2017+",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[17, 18, 19],
              notes="Stock ET38 R17; R19 ET40–50 OK"),

    WheelSpec("Škoda Enyaq (5AZ) 2020+",
              pcd="5x112", et_min=38, et_max=54, dia=57.1,
              zoll=[19, 20, 21],
              notes="R20 ET38–54 stock"),

    # ══ SEAT / CUPRA ══════════════════════════════════════════════════════════

    WheelSpec("SEAT Ibiza III/IV (6L/6J) 2002–2017",
              pcd="5x100", et_min=35, et_max=46, dia=57.1,
              zoll=[14, 15, 16, 17],
              notes="Stock ET46 R15; FR R17 ET35–46 OK"),

    WheelSpec("SEAT Ibiza V (KJ) 2017+",
              pcd="5x100", et_min=38, et_max=46, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET46 R16; FR R18 ET38–46 OK"),

    WheelSpec("SEAT Leon I (1M) 1999–2006",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="5x100; Cupra R18 ET38 OK"),

    WheelSpec("SEAT Leon II (1P) 2005–2012",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET50 R16; Cupra R18 ET38–50 OK"),

    WheelSpec("SEAT Leon III (5F) 2012–2020",
              pcd="5x112", et_min=38, et_max=51, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET50 R16; Cupra R19 ET38–51 OK"),

    WheelSpec("SEAT Leon IV / Cupra Leon (KL) 2020+",
              pcd="5x112", et_min=38, et_max=51, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="R18 ET38–51 stock; Cupra R20 ET40–51 OK"),

    WheelSpec("SEAT Ateca / Cupra Ateca 2016+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[17, 18, 19],
              notes="Stock ET33 R17; Cupra R19 ET40–50 OK"),

    WheelSpec("Cupra Formentor 2020+",
              pcd="5x112", et_min=38, et_max=51, dia=57.1,
              zoll=[18, 19, 20],
              notes="Stock ET45 R18; R20 ET38–51 OK"),

    WheelSpec("Cupra Born 2021+",
              pcd="5x112", et_min=38, et_max=54, dia=57.1,
              zoll=[18, 19, 20],
              notes="Stock ET38 R18; R20 ET40–54 OK"),

    # ══ BMW ════════════════════════════════════════════════════════════════════

    WheelSpec("BMW 1er E81/E87 2004–2011",
              pcd="5x120", et_min=20, et_max=47, dia=72.6,
              zoll=[16, 17, 18],
              notes="Stock ET47 R16; M-Sport R18 ET20–47 OK"),

    WheelSpec("BMW 1er F20/F21 2011–2019",
              pcd="5x120", et_min=25, et_max=47, dia=72.6,
              zoll=[16, 17, 18, 19],
              notes="Stock ET47 R16; M135i R18 ET25–47 OK"),

    WheelSpec("BMW 1er F40 2019+",
              pcd="5x112", et_min=30, et_max=45, dia=66.6,
              zoll=[17, 18, 19],
              notes="Перейшов на 5x112! DIA 66.6"),

    WheelSpec("BMW 2er F22/F23/F45 2013–2021",
              pcd="5x120", et_min=25, et_max=47, dia=72.6,
              zoll=[17, 18, 19, 20],
              notes="Stock ET47 R17; M240i R18 ET25–47 OK"),

    WheelSpec("BMW 2er G42/U06 2021+",
              pcd="5x112", et_min=30, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="5x112! DIA 66.6; R18 ET30–45 stock"),

    WheelSpec("BMW 3er E46 1998–2006",
              pcd="5x120", et_min=20, et_max=47, dia=72.6,
              zoll=[16, 17, 18, 19],
              notes="Stock ET47 R16; M3 R18 ET20–40 OK"),

    WheelSpec("BMW 3er E90/E91/E92/E93 2005–2012",
              pcd="5x120", et_min=20, et_max=47, dia=72.6,
              zoll=[16, 17, 18, 19],
              notes="Stock ET34 R17; M3 R18 ET20–40 OK"),

    WheelSpec("BMW 3er F30/F31/F34 2011–2018",
              pcd="5x120", et_min=25, et_max=47, dia=72.6,
              zoll=[16, 17, 18, 19, 20],
              notes="Stock ET34 R17; M-Sport R19 ET25–47 OK"),

    WheelSpec("BMW 3er G20/G21 2018+",
              pcd="5x112", et_min=26, et_max=40, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="5x112! DIA 66.6; R19 ET26–40 stock"),

    WheelSpec("BMW 4er F32/F33/F36 2013–2020",
              pcd="5x120", et_min=25, et_max=47, dia=72.6,
              zoll=[17, 18, 19, 20],
              notes="Stock ET34 R18; M4 R19 ET25–47 OK"),

    WheelSpec("BMW 4er G22/G23/G26 2020+",
              pcd="5x112", et_min=26, et_max=40, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="5x112! DIA 66.6; R19 ET26 stock"),

    WheelSpec("BMW 5er E60/E61 2003–2010",
              pcd="5x120", et_min=20, et_max=43, dia=72.6,
              zoll=[16, 17, 18, 19, 20],
              notes="Stock ET43 R17; M5 R19 ET20–33 OK"),

    WheelSpec("BMW 5er F10/F11 2010–2016",
              pcd="5x120", et_min=20, et_max=43, dia=72.6,
              zoll=[17, 18, 19, 20],
              notes="Stock ET43 R17; M5 R20 ET20–33 OK"),

    WheelSpec("BMW 5er G30/G31 2016+",
              pcd="5x112", et_min=26, et_max=40, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="5x112! DIA 66.6; R18 ET26–40 stock"),

    WheelSpec("BMW 6er E63/E64 2003–2010",
              pcd="5x120", et_min=20, et_max=43, dia=72.6,
              zoll=[18, 19, 20],
              notes="Stock ET43 R18; M6 R19 ET20–33 OK"),

    WheelSpec("BMW 7er E65/E66 2001–2008",
              pcd="5x120", et_min=20, et_max=43, dia=72.6,
              zoll=[18, 19, 20],
              notes="Stock ET43 R18"),

    WheelSpec("BMW 7er F01/F02 2008–2015",
              pcd="5x120", et_min=20, et_max=43, dia=72.6,
              zoll=[18, 19, 20],
              notes="Stock ET43 R18; ET20–43 aftermarket"),

    WheelSpec("BMW X1 E84 2009–2015",
              pcd="5x120", et_min=30, et_max=47, dia=72.6,
              zoll=[17, 18, 19],
              notes="Stock ET47 R17; xDrive R18 ET30–47"),

    WheelSpec("BMW X1 F48 2015–2022",
              pcd="5x112", et_min=30, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="5x112! DIA 66.6; R18 ET30–45 stock"),

    WheelSpec("BMW X2 F39 2017+",
              pcd="5x112", et_min=30, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="5x112! DIA 66.6; R18 ET30–45 stock"),

    WheelSpec("BMW X3 E83 2003–2010",
              pcd="5x120", et_min=30, et_max=47, dia=72.6,
              zoll=[17, 18, 19, 20],
              notes="Stock ET47 R17; ET30–47 aftermarket"),

    WheelSpec("BMW X3 F25 2010–2017",
              pcd="5x120", et_min=25, et_max=43, dia=72.6,
              zoll=[17, 18, 19, 20],
              notes="Stock ET43 R17; M-Sport R20 ET25–43 OK"),

    WheelSpec("BMW X3 G01 / X4 G02 2017+",
              pcd="5x112", et_min=26, et_max=40, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="5x112! DIA 66.6; R19 ET26–40 stock"),

    WheelSpec("BMW X5 E53 1999–2006",
              pcd="5x120", et_min=30, et_max=48, dia=74.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 74.1; Stock ET48 R18"),

    WheelSpec("BMW X5 E70/F15 2006–2018",
              pcd="5x120", et_min=25, et_max=48, dia=74.1,
              zoll=[18, 19, 20, 21],
              notes="DIA 74.1; Stock ET48 R18; M-Sport R20"),

    WheelSpec("BMW X5 G05 / X6 G06 2018+",
              pcd="5x112", et_min=26, et_max=40, dia=66.6,
              zoll=[19, 20, 21, 22],
              notes="5x112! DIA 66.6; R21 ET26–40 stock"),

    # ══ MERCEDES ══════════════════════════════════════════════════════════════

    WheelSpec("Mercedes A-Klasse W168 1997–2004",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[15, 16, 17],
              notes="DIA 66.6; Stock ET50 R15"),

    WheelSpec("Mercedes A-Klasse W169 2004–2012",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[15, 16, 17, 18],
              notes="DIA 66.6; Stock ET50 R16; AMG R18 OK"),

    WheelSpec("Mercedes A-Klasse W176/W177 2012+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[16, 17, 18, 19, 20],
              notes="DIA 66.6; AMG R18/R19 ET35–50 OK"),

    WheelSpec("Mercedes B-Klasse W245/W246/W247 2005+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[16, 17, 18, 19],
              notes="DIA 66.6; Stock ET50 R16"),

    WheelSpec("Mercedes C-Klasse W202 1993–2000",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[15, 16, 17],
              notes="DIA 66.6; Stock ET45 R15"),

    WheelSpec("Mercedes C-Klasse W203 2000–2007",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[16, 17, 18],
              notes="DIA 66.6; AMG R18 ET35–50 OK"),

    WheelSpec("Mercedes C-Klasse W204 2007–2014",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[16, 17, 18, 19],
              notes="DIA 66.6! ET35–50 OK; кільця для 57.1"),

    WheelSpec("Mercedes C-Klasse W205 2014–2021",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6! ET35–50 OK; кільця для 57.1"),

    WheelSpec("Mercedes C-Klasse W206 2021+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[18, 19, 20],
              notes="DIA 66.6; R18 ET35 stock"),

    WheelSpec("Mercedes E-Klasse W210 1995–2002",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[15, 16, 17, 18],
              notes="DIA 66.6; Stock ET45 R15"),

    WheelSpec("Mercedes E-Klasse W211 2002–2009",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[16, 17, 18, 19],
              notes="DIA 66.6; AMG R19 ET35–50 OK"),

    WheelSpec("Mercedes E-Klasse W212 2009–2016",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; ET35–50 OK"),

    WheelSpec("Mercedes E-Klasse W213 2016+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; R18 ET35 stock"),

    WheelSpec("Mercedes GLA X156/H247 2013+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; AMG R19 ET35–50 OK"),

    WheelSpec("Mercedes GLB X247 2019+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[18, 19, 20],
              notes="DIA 66.6; R18 ET35 stock"),

    WheelSpec("Mercedes GLC X253/C253 2015+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="DIA 66.6; ET35–50 OK; кільця для 57.1"),

    WheelSpec("Mercedes GLE W166/C292/W167 2015+",
              pcd="5x112", et_min=31, et_max=50, dia=66.6,
              zoll=[19, 20, 21, 22],
              notes="DIA 66.6; R20 ET31–50 stock"),

    # ══ OPEL ══════════════════════════════════════════════════════════════════

    WheelSpec("Opel Corsa C/D/E (X01/S07/E) 2000–2019",
              pcd="4x100", et_min=35, et_max=49, dia=56.6,
              zoll=[14, 15, 16, 17],
              notes="DIA 56.6; Stock ET49 R15; OPC R17 ET35–49"),

    WheelSpec("Opel Corsa F (X1.2) 2019+",
              pcd="4x100", et_min=35, et_max=49, dia=56.6,
              zoll=[16, 17, 18],
              notes="DIA 56.6; Stock ET49 R16"),

    WheelSpec("Opel Astra G (T98) 1998–2004",
              pcd="5x110", et_min=35, et_max=49, dia=65.1,
              zoll=[15, 16, 17],
              notes="DIA 65.1; Stock ET49 R15; OPC R17 ET35"),

    WheelSpec("Opel Astra H (A04) 2004–2009",
              pcd="5x110", et_min=35, et_max=49, dia=65.1,
              zoll=[16, 17, 18],
              notes="DIA 65.1; Stock ET49 R16; OPC R18 ET35"),

    WheelSpec("Opel Astra J (P10) 2009–2015",
              pcd="5x110", et_min=35, et_max=49, dia=65.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 65.1; Stock ET49 R16; OPC R19 ET35"),

    WheelSpec("Opel Astra K (B16) 2015–2021",
              pcd="5x105", et_min=38, et_max=45, dia=56.6,
              zoll=[16, 17, 18],
              notes="DIA 56.6; 5x105! Stock ET45 R16"),

    WheelSpec("Opel Astra L 2021+",
              pcd="5x108", et_min=27, et_max=41, dia=63.4,
              zoll=[16, 17, 18, 19],
              notes="DIA 63.4; 5x108! Stock ET41 R16"),

    WheelSpec("Opel Insignia A/B (G09/Z18) 2008+",
              pcd="5x110", et_min=35, et_max=50, dia=65.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 65.1; Stock ET50 R17; OPC R20 ET35"),

    WheelSpec("Opel Mokka A/B (J13) 2012+",
              pcd="5x105", et_min=38, et_max=45, dia=56.6,
              zoll=[17, 18, 19],
              notes="DIA 56.6; 5x105! Stock ET45 R17"),

    WheelSpec("Opel Zafira B/C (A05/P12) 2005+",
              pcd="5x110", et_min=35, et_max=49, dia=65.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 65.1; Stock ET49 R16; OPC R18 ET35"),

    # ══ FORD ══════════════════════════════════════════════════════════════════

    WheelSpec("Ford Fiesta VI/VII (JA8/AJ) 2008+",
              pcd="4x108", et_min=37, et_max=52.5, dia=63.4,
              zoll=[15, 16, 17, 18],
              notes="DIA 63.4; Stock ET52.5 R15; ST R18 ET37"),

    WheelSpec("Ford Focus II (DA3) 2004–2011",
              pcd="5x108", et_min=40, et_max=52.5, dia=63.4,
              zoll=[16, 17, 18],
              notes="DIA 63.4; Stock ET52.5 R16; ST R18 ET40"),

    WheelSpec("Ford Focus III (DYB) 2011–2018",
              pcd="5x108", et_min=40, et_max=52.5, dia=63.4,
              zoll=[16, 17, 18, 19],
              notes="DIA 63.4; Stock ET52.5 R16; ST R19 ET40"),

    WheelSpec("Ford Focus IV (DEH) 2018+",
              pcd="5x108", et_min=40, et_max=52.5, dia=63.4,
              zoll=[17, 18, 19, 20],
              notes="DIA 63.4; Stock ET52.5 R17; ST R19 ET40"),

    WheelSpec("Ford Mondeo IV/V (BA7/CD391) 2007+",
              pcd="5x108", et_min=40, et_max=52.5, dia=63.4,
              zoll=[17, 18, 19, 20],
              notes="DIA 63.4; Stock ET52.5 R17"),

    WheelSpec("Ford Kuga I/II/III (CBS/DM2/CX482) 2008+",
              pcd="5x108", et_min=40, et_max=52.5, dia=63.4,
              zoll=[17, 18, 19, 20],
              notes="DIA 63.4; Stock ET52.5 R17; ST-Line R19 ET40"),

    WheelSpec("Ford Puma (CX430) 2019+",
              pcd="5x108", et_min=40, et_max=52.5, dia=63.4,
              zoll=[17, 18, 19],
              notes="DIA 63.4; Stock ET52.5 R17; ST R19 ET40"),

    WheelSpec("Ford Mustang VI (S550) 2015+",
              pcd="5x114.3", et_min=35, et_max=55, dia=70.5,
              zoll=[18, 19, 20],
              notes="DIA 70.5; Stock ET55 R18; GT350 R19 ET35"),

    # ══ TOYOTA ════════════════════════════════════════════════════════════════

    WheelSpec("Toyota Yaris XP10/XP130/XP210 1999+",
              pcd="4x100", et_min=35, et_max=45, dia=54.1,
              zoll=[14, 15, 16, 17],
              notes="DIA 54.1; Stock ET45 R15; GR R17 ET35"),

    WheelSpec("Toyota Corolla E120/E150/E210 2001+",
              pcd="5x100", et_min=39, et_max=45, dia=54.1,
              zoll=[15, 16, 17, 18],
              notes="DIA 54.1; Stock ET45 R15; GR R18 ET39"),

    WheelSpec("Toyota Camry XV50/XV70 2011+",
              pcd="5x114.3", et_min=35, et_max=45, dia=60.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 60.1; Stock ET45 R16; TRD R19 ET35"),

    WheelSpec("Toyota RAV4 XA30/XA40/XA50 2005+",
              pcd="5x114.3", et_min=35, et_max=45, dia=60.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 60.1; Stock ET45 R17; TRD R20 ET35"),

    WheelSpec("Toyota C-HR (AX10) 2016+",
              pcd="5x114.3", et_min=35, et_max=45, dia=60.1,
              zoll=[17, 18, 19],
              notes="DIA 60.1; Stock ET45 R17; GR R19 ET35"),

    WheelSpec("Toyota Land Cruiser 200 (J200) 2007–2021",
              pcd="5x150", et_min=48, et_max=60, dia=110.1,
              zoll=[18, 19, 20],
              notes="DIA 110.1; 5x150! Stock ET60 R18"),

    WheelSpec("Toyota GR86 / Subaru BRZ 2021+",
              pcd="5x114.3", et_min=48, et_max=55, dia=56.1,
              zoll=[17, 18, 19],
              notes="DIA 56.1; Stock ET48 R17; TRD R18 ET48"),

    # ══ HONDA ══════════════════════════════════════════════════════════════════

    WheelSpec("Honda Civic VII/VIII/IX (EP/FD/FB) 2000–2015",
              pcd="5x114.3", et_min=45, et_max=55, dia=64.1,
              zoll=[15, 16, 17, 18],
              notes="DIA 64.1; Stock ET55 R15; Type R R18 ET45"),

    WheelSpec("Honda Civic X/XI (FC/FL) 2016+",
              pcd="5x114.3", et_min=45, et_max=55, dia=64.1,
              zoll=[16, 17, 18, 19, 20],
              notes="DIA 64.1; Type R R20 ET45 stock"),

    WheelSpec("Honda Accord VII/VIII/IX/X (CL/CM/CU/CV) 2002+",
              pcd="5x114.3", et_min=45, et_max=55, dia=64.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 64.1; Stock ET55 R16; Sport R18 ET45"),

    WheelSpec("Honda CR-V III/IV/V (RE/RM/RW) 2006+",
              pcd="5x114.3", et_min=45, et_max=55, dia=64.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 64.1; Stock ET55 R16"),

    WheelSpec("Honda HR-V (RU/RS) 2015+",
              pcd="5x114.3", et_min=45, et_max=55, dia=64.1,
              zoll=[16, 17, 18],
              notes="DIA 64.1; Stock ET55 R16"),

    # ══ MAZDA ══════════════════════════════════════════════════════════════════

    WheelSpec("Mazda 3 BK/BL/BM/BP 2003+",
              pcd="5x114.3", et_min=45, et_max=55, dia=67.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 67.1; Stock ET50 R16; MPS/Turbo R18 ET45"),

    WheelSpec("Mazda 6 GG/GH/GJ/GL 2002+",
              pcd="5x114.3", et_min=45, et_max=55, dia=67.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 67.1; Stock ET50 R16; MPS R18 ET45"),

    WheelSpec("Mazda CX-5 KE/KF 2012+",
              pcd="5x114.3", et_min=45, et_max=55, dia=67.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 67.1; Stock ET50 R17; Turbo R19 ET45"),

    WheelSpec("Mazda CX-30 (DM) 2019+",
              pcd="5x114.3", et_min=45, et_max=55, dia=67.1,
              zoll=[16, 17, 18],
              notes="DIA 67.1; Stock ET50 R16; R18 ET45"),

    WheelSpec("Mazda MX-5 ND 2015+",
              pcd="5x114.3", et_min=45, et_max=55, dia=67.1,
              zoll=[16, 17, 18],
              notes="DIA 67.1; Stock ET50 R16"),

    # ══ HYUNDAI / KIA ══════════════════════════════════════════════════════════

    WheelSpec("Hyundai i30 FD/GD/PD 2007+",
              pcd="5x114.3", et_min=45, et_max=52, dia=67.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 67.1; Stock ET52 R16; N R19 ET45"),

    WheelSpec("Hyundai Tucson TL/NX4 2015+",
              pcd="5x114.3", et_min=48, et_max=52, dia=67.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 67.1; Stock ET52 R17; N-Line R19 ET48"),

    WheelSpec("Hyundai Santa Fe TM/MX5 2018+",
              pcd="5x114.3", et_min=48, et_max=52, dia=67.1,
              zoll=[18, 19, 20],
              notes="DIA 67.1; Stock ET52 R18"),

    WheelSpec("Kia Ceed I/II/III (ED/JD/CD) 2006+",
              pcd="5x114.3", et_min=45, et_max=52, dia=67.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 67.1; Stock ET52 R16; GT R18 ET45"),

    WheelSpec("Kia Sportage III/IV/V (SL/QL/NQ5) 2010+",
              pcd="5x114.3", et_min=48, et_max=52, dia=67.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 67.1; Stock ET52 R17; GT-Line R19 ET48"),

    WheelSpec("Kia Stinger (CK) 2017+",
              pcd="5x114.3", et_min=40, et_max=52, dia=67.1,
              zoll=[18, 19, 20],
              notes="DIA 67.1; Stock ET52 R19 GT; ET40 aftermarket"),

    # ══ RENAULT ════════════════════════════════════════════════════════════════

    WheelSpec("Renault Clio III/IV (R0/BH) 2005–2019",
              pcd="4x100", et_min=36, et_max=49, dia=60.1,
              zoll=[15, 16, 17, 18],
              notes="DIA 60.1; Stock ET49 R15; RS R18 ET36"),

    WheelSpec("Renault Clio V (BJA) 2019+",
              pcd="4x100", et_min=36, et_max=49, dia=60.1,
              zoll=[16, 17, 18],
              notes="DIA 60.1; Stock ET49 R16; RS Line R18 ET36"),

    WheelSpec("Renault Megane II/III/IV (BM/DZ/B9) 2002+",
              pcd="5x108", et_min=40, et_max=50, dia=60.1,
              zoll=[16, 17, 18, 19, 20],
              notes="DIA 60.1; Stock ET50 R16; RS R18 ET40"),

    WheelSpec("Renault Kadjar (HFE) 2015+",
              pcd="5x114.3", et_min=40, et_max=50, dia=66.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.1; Stock ET50 R17"),

    WheelSpec("Renault Arkana (XJA) 2019+",
              pcd="5x114.3", et_min=40, et_max=50, dia=66.1,
              zoll=[17, 18, 19],
              notes="DIA 66.1; Stock ET50 R17"),

    # ══ VOLVO ══════════════════════════════════════════════════════════════════

    WheelSpec("Volvo V40 (525/526) 2012–2019",
              pcd="5x108", et_min=40, et_max=50, dia=63.4,
              zoll=[16, 17, 18, 19],
              notes="DIA 63.4; Stock ET50 R16; R-Design R18 ET40"),

    WheelSpec("Volvo V60/S60 I/II (155/157/224/227) 2010+",
              pcd="5x108", et_min=40, et_max=50, dia=63.4,
              zoll=[17, 18, 19, 20],
              notes="DIA 63.4; Stock ET50 R17; Polestar R20 ET40"),

    WheelSpec("Volvo XC60 (156/246) 2008+",
              pcd="5x108", et_min=40, et_max=50, dia=63.4,
              zoll=[17, 18, 19, 20, 21],
              notes="DIA 63.4; Stock ET50 R17; R-Design R20 ET40"),

    WheelSpec("Volvo XC90 (256) 2014+",
              pcd="5x108", et_min=40, et_max=50, dia=63.4,
              zoll=[19, 20, 21, 22],
              notes="DIA 63.4; Stock ET50 R19; R-Design R21 ET40"),

    # ══ PORSCHE ════════════════════════════════════════════════════════════════

    WheelSpec("Porsche 911 (991/992) 2011+",
              pcd="5x130", et_min=45, et_max=65, dia=71.6,
              zoll=[19, 20, 21],
              notes="5x130; Front ET45/Rear ET65 stock"),

    WheelSpec("Porsche Cayenne I/II (9PA/92A) 2002–2017",
              pcd="5x130", et_min=50, et_max=63, dia=71.6,
              zoll=[18, 19, 20, 21],
              notes="5x130; Stock ET63 R18; Turbo R21 ET50"),

    WheelSpec("Porsche Cayenne III (9YA) 2018+",
              pcd="5x130", et_min=50, et_max=63, dia=71.6,
              zoll=[19, 20, 21, 22],
              notes="5x130; Stock ET63 R19; Turbo R22 ET50"),

    WheelSpec("Porsche Macan I (95B) 2013–2023",
              pcd="5x112", et_min=26, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="5x112! DIA 66.6; Turbo R21 ET26–45"),

    WheelSpec("Porsche Panamera I/II (970/971) 2009+",
              pcd="5x130", et_min=50, et_max=65, dia=71.6,
              zoll=[18, 19, 20, 21],
              notes="5x130; Stock ET63 R18; Sport Turismo R21"),

    # ══ NISSAN ══════════════════════════════════════════════════════════════════

    WheelSpec("Nissan Qashqai J10/J11/J12 2006+",
              pcd="5x114.3", et_min=40, et_max=50, dia=66.1,
              zoll=[16, 17, 18, 19, 20],
              notes="DIA 66.1; Stock ET50 R17; N-Sport R19 ET40"),

    WheelSpec("Nissan X-Trail T30/T31/T32 2001+",
              pcd="5x114.3", et_min=40, et_max=50, dia=66.1,
              zoll=[16, 17, 18, 19, 20],
              notes="DIA 66.1; Stock ET50 R17"),

    WheelSpec("Nissan Juke (F15/F16) 2010+",
              pcd="5x114.3", et_min=40, et_max=50, dia=66.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 66.1; Stock ET50 R17; Nismo R19 ET40"),

    # ══ SUBARU ══════════════════════════════════════════════════════════════════

    WheelSpec("Subaru Impreza GC/GD/GE/GP 1992–2016",
              pcd="5x100", et_min=48, et_max=55, dia=56.1,
              zoll=[15, 16, 17, 18],
              notes="DIA 56.1; Stock ET55 R15; WRX STI R17 ET48"),

    WheelSpec("Subaru Impreza GK/GT/G5 2016+",
              pcd="5x100", et_min=48, et_max=55, dia=56.1,
              zoll=[16, 17, 18],
              notes="DIA 56.1; Stock ET55 R16; Sport R18 ET48"),

    WheelSpec("Subaru Forester SG/SH/SJ/SK 2002+",
              pcd="5x100", et_min=48, et_max=55, dia=56.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 56.1; Stock ET55 R16; XT R18 ET48"),

    WheelSpec("Subaru Outback BP/BR/BS/BT 2003+",
              pcd="5x100", et_min=48, et_max=55, dia=56.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 56.1; Stock ET55 R16; XT R18 ET48"),

    # ══ PEUGEOT ═══════════════════════════════════════════════════════════════

    WheelSpec("Peugeot 206 (2) 1998–2012",
              pcd="4x108", et_min=25, et_max=34, dia=65.1,
              zoll=[14, 15, 16, 17],
              notes="Stock ET34 R14, ET28 R15; GTi/RC R16/R17 ET28 OK"),

    WheelSpec("Peugeot 207 (W) 2006–2015",
              pcd="4x108", et_min=23, et_max=30, dia=65.1,
              zoll=[15, 16, 17],
              notes="Stock ET27 R15, ET26 R16; RC R17 ET26 OK"),

    WheelSpec("Peugeot 208 (CA/CC/UB) 2012+",
              pcd="4x108", et_min=23, et_max=32, dia=65.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET25 R15/R16; GTI R17 ET25; R18 ET32 OK"),

    WheelSpec("Peugeot 307 (3) 2001–2008",
              pcd="4x108", et_min=25, et_max=31, dia=65.1,
              zoll=[15, 16, 17],
              notes="Stock ET31 R15; ET27 R16; R17 ET25–31 OK"),

    WheelSpec("Peugeot 308 I (4) 2007–2013",
              pcd="4x108", et_min=25, et_max=32, dia=65.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET32 R15, ET27 R16; II/III покоління перейшли на 5x108!"),

    WheelSpec("Peugeot Partner I/II 1996–2018",
              pcd="4x108", et_min=23, et_max=30, dia=65.1,
              zoll=[14, 15, 16],
              notes="Stock ET30 R14; Partner Tepee II stock ET27 R15/R16"),

    WheelSpec("Peugeot 2008 I (CU) 2013–2019",
              pcd="4x108", et_min=20, et_max=30, dia=65.1,
              zoll=[15, 16, 17],
              notes="Stock ET25 R16, ET20 R17; II покоління перейшло на 4x108 DIA 65.1 ET32"),

    # ══ CITROËN ═══════════════════════════════════════════════════════════════

    WheelSpec("Citroën C3 I/II/III 2002+",
              pcd="4x108", et_min=20, et_max=30, dia=65.1,
              zoll=[15, 16, 17],
              notes="Stock ET27 R15, ET23 R16; Picasso ET23–25 OK"),

    WheelSpec("Citroën C4 I/II 2004–2018",
              pcd="4x108", et_min=25, et_max=32, dia=65.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET27 R15, ET32 R16; Loeb/VTS R17/R18 ET26 OK; III ген на 5x108"),

    WheelSpec("Citroën Berlingo I/II 1996–2018",
              pcd="4x108", et_min=23, et_max=30, dia=65.1,
              zoll=[14, 15, 16],
              notes="Параметри повністю ідентичні до Peugeot Partner; III ген на 5x108"),

    WheelSpec("Citroën DS3 (S) 2009–2019",
              pcd="4x108", et_min=23, et_max=30, dia=65.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET27 R16, ET25 R17"),

    WheelSpec("Citroën Xsara Picasso (C) 1999–2010",
              pcd="4x108", et_min=15, et_max=25, dia=65.1,
              zoll=[15, 16],
              notes="Stock ET18 R15 — виліт трохи менший, ET27 може сісти заглибоко"),

]


# ══ Зведена база (всі авто) ════════════════════════════════════════════════════

ALL_DB: list[WheelSpec] = VAG_DB


# ══ Пошук ═════════════════════════════════════════════════════════════════════

@dataclass
class FitResult:
    spec:    WheelSpec
    status:  str        # "✅" / "⚠️" / "❌"
    reasons: list[str] = field(default_factory=list)


def check_fitment(
    pcd:   str,
    et:    int,
    zoll:  int,
    dia:   float | None = None,
) -> list[FitResult]:
    """
    Перевіряє диск по всій базі.
    Повертає список FitResult відсортований: ✅ → ⚠️ → ❌
    """
    results: list[FitResult] = []

    # Нормалізуємо pcd — щоб "5X112" / "5x112" / "5×112" збігались
    pcd = pcd.strip().lower()

    for spec in ALL_DB:
        issues:   list[str] = []
        warnings: list[str] = []

        if spec.pcd.lower() != pcd:
            results.append(FitResult(spec, "❌", [f"PCD {pcd} ≠ {spec.pcd}"]))
            continue

        if et < spec.et_min or et > spec.et_max:
            if et < spec.et_min - 10 or et > spec.et_max + 10:
                issues.append(f"ET{et} далеко поза діапазоном ET{spec.et_min}–{spec.et_max}")
            else:
                warnings.append(f"ET{et} поза ET{spec.et_min}–{spec.et_max} (можливо з проставками)")

        if zoll not in spec.zoll:
            warnings.append(f"R{zoll} не в стандартному списку {spec.zoll}")

        if dia:
            if dia > spec.dia + 0.5:
                issues.append(f"DIA {dia} > {spec.dia} — не сяде без переточки")
            elif abs(dia - spec.dia) > 0.5:
                warnings.append(f"DIA {dia} ≠ {spec.dia} — потрібні центрувальні кільця")

        if issues:
            status, reasons = "❌", issues + warnings
        elif warnings:
            status, reasons = "⚠️", warnings
        else:
            status, reasons = "✅", []

        results.append(FitResult(spec, status, reasons))

    order = {"✅": 0, "⚠️": 1, "❌": 2}
    results.sort(key=lambda r: order[r.status])
    return results


def format_fitment_report(
    pcd: str,
    et: int,
    zoll: int,
    dia: float | None = None,
    show_no_fit: bool = False,
) -> str:
    """Форматує звіт для Telegram (Markdown)."""
    results = check_fitment(pcd, et, zoll, dia)

    dia_str = f" DIA {dia}" if dia else ""
    header  = f"🔍 *Перевірка: {pcd} ET{et} R{zoll}{dia_str}*\n\n"

    lines_ok, lines_warn, lines_bad = [], [], []

    for r in results:
        name = r.spec.model
        if r.status == "✅":
            line = f"✅ {name}"
            if r.spec.notes:
                line += f"\n    _{r.spec.notes}_"
            lines_ok.append(line)
        elif r.status == "⚠️":
            lines_warn.append(f"⚠️ {name}\n    _{'; '.join(r.reasons)}_")
        elif show_no_fit:
            lines_bad.append(f"❌ {name}: {'; '.join(r.reasons)}")

    parts = [header]
    if lines_ok:
        parts += ["*Підходить:*"] + lines_ok + [""]
    if lines_warn:
        parts += ["*Можливо (перевір):*"] + lines_warn + [""]
    if lines_bad:
        parts += ["*Не підходить:*"] + lines_bad

    if not lines_ok and not lines_warn:
        parts.append("😔 Жодного збігу в базі. Перевір PCD.")

    parts.append("\n_Завжди перевіряй на wheel-size.com або reifendirekt.de_")
    return "\n".join(parts)


# ══ Реверсний пошук: авто → параметри диска ══════════════════════════════════

import re as _re2

def search_by_car(query: str) -> tuple[list[WheelSpec], bool]:
    """
    Шукає авто в ALL_DB за назвою (нечутливо до регістру, частковий збіг).
    Повертає (список WheelSpec, is_exact):
      - is_exact=True  — знайдено звичайним точним пошуком (всі слова —
                          підрядки назви моделі), як і раніше.
      - is_exact=False — точних збігів не було, це результат нечіткого
                          пошуку (rapidfuzz) на випадок одруку
                          ("octavja" → Octavia, "bmv 3 series" → BMW 3er).

    Приклади запитів:
      "BMW 3er E46"   → точний збіг по моделі
      "Golf 7"        → знайде VW Golf VII (5G)
      "octavia"       → всі Octavia
      "5x112 ET40"    → не для цієї функції, використовуй parse_wheel_string
    """
    q = query.strip().lower()

    # Нормалізація популярних скорочень
    aliases = {
        r"\bgolf\s*7\b":       "golf vii",
        r"\bgolf\s*6\b":       "golf vi",
        r"\bgolf\s*5\b":       "golf v",
        r"\bgolf\s*4\b":       "golf iv",
        r"\bgolf\s*8\b":       "golf viii",
        r"\b3er\b":            "3er",
        r"\b5er\b":            "5er",
        r"\b7er\b":            "7er",
        r"\baudi\s*a3\b":      "audi a3",
        r"\baudi\s*a4\b":      "audi a4",
        r"\bocty\b":           "octavia",
        r"\bskoda\b":          "škoda",
        r"\bskoda\b":          "škoda",
        r"\bmerce\b":          "mercedes",
        r"\bmerc\b":           "mercedes",
        r"\bopel\s*astra\s*g\b": "astra g",
        r"\bopel\s*astra\s*h\b": "astra h",
        r"\bopel\s*astra\s*j\b": "astra j",
        r"\bopel\s*astra\s*k\b": "astra k",
    }
    for pattern, replacement in aliases.items():
        q = _re2.sub(pattern, replacement, q)

    found = []
    words = [w for w in _re2.split(r"[\s/\-]+", q) if w]
    for spec in ALL_DB:
        name_lower = spec.model.lower()
        # Перевіряємо кожне слово запиту (всі мають бути присутні)
        if words and all(w in name_lower for w in words):
            found.append(spec)

    if found:
        return found, True

    # Точних збігів нема — пробуємо нечіткий пошук замість порожньої відповіді
    choices = {i: spec.model.lower() for i, spec in enumerate(ALL_DB)}
    fuzzy_raw = process.extract(q, choices, scorer=fuzz.WRatio, limit=8, score_cutoff=60)
    fuzzy_found = [ALL_DB[key] for _matched, _score, key in fuzzy_raw]
    return fuzzy_found, False


def format_car_search_report(query: str, found: list[WheelSpec], is_exact: bool = True) -> str:
    """
    Форматує результат реверсного пошуку по авто для Telegram (Markdown).
    Повертає параметри дисків що підходять до авто + підказку для /fitment.

    is_exact=False — found прийшов із нечіткого пошуку (точних збігів не
    було), тож звіт відкривається попередженням "можливо ви мали на увазі".
    """
    if not found:
        return (
            f"🚗 *Авто не знайдено:* `{query}`\n\n"
            "Спробуй точніше, наприклад:\n"
            "`BMW 3er E46`, `Golf 7`, `Audi A4 B8`, `Octavia III`\n\n"
            "_База покриває: VW, Audi, Škoda, SEAT, BMW, Mercedes, Opel, Ford, "
            "Toyota, Honda, Mazda, Hyundai, Kia, Renault, Volvo, Porsche, Nissan, Subaru, "
            "Peugeot, Citroën_"
        )

    if is_exact:
        header = f"🚗 *Результати для:* `{query}`\n\n"
    else:
        header = (
            f"🤔 *Точного збігу для* `{query}` *нема, можливо ти мав на увазі:*\n\n"
        )
    lines  = [header]

    for spec in found:
        zoll_str = ", ".join(f"R{z}" for z in spec.zoll)
        dia_str  = f" | DIA {spec.dia}" if spec.dia else ""
        width_str = f" | {spec.width_j[0]}–{spec.width_j[1]}J" if spec.width_j != (6.0, 9.0) else ""

        lines.append(
            f"🔹 *{spec.model}*\n"
            f"   PCD: `{spec.pcd}` | ET: `{spec.et_min}–{spec.et_max}`{dia_str}\n"
            f"   Розміри: `{zoll_str}`{width_str}\n"
        )
        if spec.notes:
            lines.append(f"   _{spec.notes}_\n")

    # Підказка для fitment-перевірки (беремо перший результат)
    first = found[0]
    example_et  = (first.et_min + first.et_max) // 2
    example_z   = first.zoll[len(first.zoll) // 2] if first.zoll else 17
    lines.append(
        f"\n💡 *Перевір свій диск:*\n"
        f"`/fitment {first.pcd} ET{example_et} {example_z}`"
    )

    # ── Диски зі складу ──────────────────────────────────────────────────────
    try:
        from sheets import find_felgen_for_car
        all_zoll: set[int] = set()
        et_min_all = min(s.et_min for s in found)
        et_max_all = max(s.et_max for s in found)
        for s in found:
            all_zoll.update(s.zoll)
        felgen = find_felgen_for_car(first.pcd, et_min_all, et_max_all, sorted(all_zoll))
        if felgen:
            lines.append("\n\n🔩 *Диски зі складу що підходять:*")
            for f in felgen:
                fid    = f.get("ID", "?")
                reifen = f.get("Reifen", "")
                modell = f.get("Modell", "")
                grosse = f.get("Größe", f.get("Größe", ""))
                pcd_f  = f.get("PCD", "")
                et_f   = f.get("ET", "")
                zoll_f = f.get("Zoll", "")
                dia_f  = f.get("DIA", "")
                preis  = f.get("Preis", "")
                lines.append(
                    f"🔸 *#{fid}* {reifen} {modell}\n"
                    f"   {grosse} | {pcd_f} ET{et_f} R{zoll_f}"
                    + (f" DIA {dia_f}" if dia_f else "")
                    + (f" | 💶 {preis}" if preis else "")
                )
    except Exception as _e:
        pass

    lines.append("\n_Завжди перевіряй на wheel\\-size\\.com_")
    return "\n".join(lines)


# ══ Парсер рядка ══════════════════════════════════════════════════════════════

import re as _re

def parse_wheel_string(s: str) -> dict | None:
    """
    Парсить рядок типу:
      "5x112 ET40 R18 57.1"
      "8.5J x 18 | 5x112 | ET40 | DIA 57.1"
      "/fitment 5x112 ET35 18"
    """
    s = s.upper()
    result: dict = {}

    m = _re.search(r"(\d)X(\d{2,5}\.?\d*)", s)
    if m:
        result["pcd"] = f"{m.group(1)}x{m.group(2).rstrip('.')}"

    m = _re.search(r"ET\s*(-?\d+)", s)
    if m:
        result["et"] = int(m.group(1))

    m = _re.search(r"(?:R|X\s*|J\s*|ZOLL\s*)(\d{2})", s)
    if not m:
        m = _re.search(r"\b(1[4-9]|2[0-4])\b", s)
    if m:
        result["zoll"] = int(m.group(1))

    m = _re.search(r"(?:DIA|NAB|CB)[^\d]*(\d{2,3}\.?\d*)", s)
    if m:
        result["dia"] = float(m.group(1))

    return result if "pcd" in result and "et" in result else None


def check_fitment_by_tyre_size(grosse: str) -> list[str]:
    """
    Повертає список моделей авто, для яких підходить розмір шини.
    grosse: рядок типу '215/55 R17', '205/60R16', '225/45R18' тощо.
    Логіка: шукає авто де zoll збігається з розміром шини.
    """
    import re

    # Підтримуємо формати: "195/60 R15", "195/60R15C", "195/60-15", "195/60 15"
    m = re.search(r"R\s*(\d{2})\b", grosse, re.IGNORECASE)
    if not m:
        # дефісний формат: "195/60-15" або просто число в кінці "195/60 15"
        m = re.search(r"[-\s](\d{2})\b\s*(?:C\b)?$", grosse.strip(), re.IGNORECASE)
    if not m:
        return []
    zoll = int(m.group(1))

    seen: set[str] = set()
    models: list[str] = []
    for spec in ALL_DB:
        if zoll in spec.zoll:
            short = re.sub(r"\s*\([^)]*\)\s*\d{4}.*", "", spec.model).strip()
            if short not in seen:
                seen.add(short)
                models.append(short)

    return models[:10]
```


## app/image_processor.py
```python
"""
image_processor.py
──────────────────
Обробка фото перед завантаженням на Cloudinary / передачею у Vision.

Три окремих сценарії:
  1. add_tire → Vision:      контраст підвищений, тільки в пам'яті, НЕ в Cloudinary
  2. add_tire → Cloudinary:  оригінал, тільки HEIC→JPEG + resize до 1600×1200
  3. addphoto / importphoto: файл без змін (тільки HEIC→JPEG якщо потрібно)
  4. post (генерація):       перевіряє URL, конвертує HEIC→JPEG, повертає байти

Залежності:
    pip install pillow pillow-heif
"""
from __future__ import annotations

import io
import logging
from PIL import Image, ImageEnhance, ImageOps

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    logging.getLogger(__name__).warning(
        "pillow-heif не встановлено — HEIC файли не підтримуються. "
        "Встановіть: pip install pillow-heif"
    )

logger = logging.getLogger(__name__)

MAX_WIDTH    = 1600
MAX_HEIGHT   = 1200
JPEG_QUALITY = 88   # 85–92 — оптимальний баланс якість/розмір

# Підсилення для Vision (не впливає на те, що іде в Cloudinary)
VISION_CONTRAST    = 1.4   # 1.0 = без змін, 1.4 = +40% контраст
VISION_SHARPNESS   = 1.3   # трохи різкіше — щоб DOT / маркування читались
VISION_BRIGHTNESS  = 1.05  # мінімальне освітлення для темних гаражних фото


# ── Внутрішній хелпер ─────────────────────────────────────────────────────────

def _to_rgb(img: Image.Image) -> Image.Image:
    """Конвертує будь-який режим у RGB (підтримка PNG/HEIC з прозорістю)."""
    if img.mode in ("RGBA", "LA", "P"):
        background = Image.new("RGB", img.size, (255, 255, 255))
        if img.mode == "P":
            img = img.convert("RGBA")
        mask = img.split()[-1] if img.mode in ("RGBA", "LA") else None
        background.paste(img, mask=mask)
        return background
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def _open(photo_bytes: bytes) -> Image.Image:
    """Відкриває зображення і виправляє орієнтацію по EXIF (важливо для айфона)."""
    img = Image.open(io.BytesIO(photo_bytes))
    img = ImageOps.exif_transpose(img)   # авто-поворот — айфон часто зберігає "на боці"
    return img


def _to_jpeg(img: Image.Image, quality: int = JPEG_QUALITY) -> bytes:
    """Зберігає Image у JPEG-байти."""
    output = io.BytesIO()
    img.save(output, format="JPEG", quality=quality, optimize=True)
    output.seek(0)
    return output.read()


# ── 1. Для Vision: підвищений контраст, тільки в пам'яті ─────────────────────

def prepare_for_vision(photo_bytes: bytes) -> bytes:
    """
    Повертає JPEG-байти з підвищеним контрастом для Gemini Vision.
    НЕ використовувати для Cloudinary.

    Що робить:
      - exif_transpose (авто-поворот)
      - контраст +40%, різкість +30%, яскравість +5%
      - resize до 1600×1200 (Vision не потребує більшого)
      - JPEG 88
    """
    try:
        img = _open(photo_bytes)
        img = _to_rgb(img)

        # Resize для Vision (швидше аналізується, не потрібен оригінальний розмір)
        if img.width > MAX_WIDTH or img.height > MAX_HEIGHT:
            img.thumbnail((MAX_WIDTH, MAX_HEIGHT), Image.LANCZOS)

        # Підсилення
        img = ImageEnhance.Contrast(img).enhance(VISION_CONTRAST)
        img = ImageEnhance.Sharpness(img).enhance(VISION_SHARPNESS)
        img = ImageEnhance.Brightness(img).enhance(VISION_BRIGHTNESS)

        result = _to_jpeg(img)
        logger.info(
            f"prepare_for_vision: {len(photo_bytes)//1024}KB → {len(result)//1024}KB"
        )
        return result

    except Exception as e:
        logger.error(f"prepare_for_vision error: {e}")
        return photo_bytes   # fallback — оригінал краще ніж нічого


# ── 2. Для Cloudinary (add_tire): оригінал, resize, без підсилення ────────────

def prepare_for_cloudinary(photo_bytes: bytes) -> bytes:
    """
    Готує фото для збереження в Cloudinary після add_tire.

    Що робить:
      - exif_transpose
      - HEIC/PNG → RGB
      - resize до 1600×1200 (зберігає пропорції, без кропу)
      - JPEG 88
      НЕ змінює контраст/яскравість.
    """
    try:
        img = _open(photo_bytes)
        img = _to_rgb(img)

        original_size = img.size
        if img.width > MAX_WIDTH or img.height > MAX_HEIGHT:
            img.thumbnail((MAX_WIDTH, MAX_HEIGHT), Image.LANCZOS)
            logger.info(f"prepare_for_cloudinary resize: {original_size} → {img.size}")

        result = _to_jpeg(img)
        logger.info(
            f"prepare_for_cloudinary: {len(photo_bytes)//1024}KB → {len(result)//1024}KB"
        )
        return result

    except Exception as e:
        logger.error(f"prepare_for_cloudinary error: {e}")
        return photo_bytes


# ── 3. Для addphoto / importphoto: тільки HEIC→JPEG, без змін ────────────────

def prepare_for_gallery(photo_bytes: bytes) -> bytes:
    """
    Мінімальна обробка для фото, що додаються вручну (/addphoto, /importphoto).

    Що робить:
      - exif_transpose (авто-поворот)
      - HEIC → JPEG (якщо потрібно)
      - якщо вже JPEG/PNG — повертає без змін
      Розмір, контраст, різкість НЕ змінюються.
    """
    try:
        img = _open(photo_bytes)

        # Якщо вже JPEG і не HEIC — повертаємо оригінал (тільки exif-поворот)
        fmt = getattr(img, "format", None)
        if fmt == "JPEG":
            # Вже JPEG — зберегти з тим самим вмістом але виправленою орієнтацією
            img = _to_rgb(img)
            return _to_jpeg(img, quality=95)   # висока якість — без ресайзу

        # HEIC, PNG або інше — конвертуємо в JPEG без resize
        img = _to_rgb(img)
        result = _to_jpeg(img, quality=95)
        logger.info(
            f"prepare_for_gallery ({fmt}→JPEG): "
            f"{len(photo_bytes)//1024}KB → {len(result)//1024}KB"
        )
        return result

    except Exception as e:
        logger.error(f"prepare_for_gallery error: {e}")
        return photo_bytes


# ── 4. Для генерації посту: перевірити URL / байти → JPEG ────────────────────

def prepare_for_post(photo_bytes: bytes) -> bytes:
    """
    Готує фото для вставки в пост Kleinanzeigen.
    Якщо вже JPEG — повертає без змін.
    Якщо HEIC/PNG — конвертує в JPEG.
    Розмір не змінює (Cloudinary вже зберіг у правильному розмірі).
    """
    return prepare_for_gallery(photo_bytes)


def prepare_for_post_from_url(url: str) -> bytes | None:
    """
    Завантажує фото за URL (з Cloudinary) і конвертує якщо потрібно.
    Повертає JPEG-байти або None у разі помилки.
    """
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            photo_bytes = response.read()
        return prepare_for_post(photo_bytes)
    except Exception as e:
        logger.error(f"prepare_for_post_from_url error ({url}): {e}")
        return None


# ── Зворотна сумісність з bot.py ─────────────────────────────────────────────
# Старі виклики process_photo / process_photo_bytes / process_photo_from_url
# продовжують працювати — маппляться на prepare_for_cloudinary.

def process_photo(photo_bytes: bytes) -> bytes:
    """Зворотна сумісність. Використовуй prepare_for_cloudinary() у новому коді."""
    return prepare_for_cloudinary(photo_bytes)


def process_photos(photos: list[bytes]) -> list[bytes]:
    return [prepare_for_cloudinary(p) for p in photos]


def process_photo_from_url(url: str) -> bytes | None:
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            return prepare_for_cloudinary(response.read())
    except Exception as e:
        logger.error(f"process_photo_from_url error ({url}): {e}")
        return None


def process_photo_bytes(photo_bytes: bytes) -> io.BytesIO | None:
    """Зворотна сумісність — повертає BytesIO для reply_document."""
    try:
        result = prepare_for_cloudinary(photo_bytes)
        buf = io.BytesIO(result)
        buf.name = "photo.jpg"
        return buf
    except Exception as e:
        logger.error(f"process_photo_bytes error: {e}")
        return None
```


## app/sticker_generator.py
```python
"""
sticker_generator.py
════════════════════
Генерує PNG-наліпку А6 × 4 на аркуші А4.

Дизайн одного стікера — у sticker_design.py.
Цей файл відповідає за: А4-компоновку, збереження файлу, Telegram send.

Встановлення:
    pip install pillow qrcode

Тест:
    python sticker_generator.py
"""

import os
import tempfile
from dataclasses import dataclass, field
from typing import Optional

from PIL import Image, ImageDraw


# ╔══════════════════════════════════════════════════════════╗
# ║                      МОДЕЛЬ ШИНИ                        ║
# ╚══════════════════════════════════════════════════════════╝

@dataclass
class Tire:
    id:     int
    grosse: str          # "205/55R16"
    dot:    str          # "2023" або "23"
    marke:  str = ""
    modell: str = ""
    saison: str = ""
    preis:  str = ""

    @property
    def id_str(self) -> str:
        return str(self.id).zfill(4)   # 4 знаки: 0054, 0001, …

    @property
    def dot_short(self) -> str:
        return str(self.dot)[-2:]

    @property
    def size_left(self) -> str:
        """195/60  (до R)"""
        idx = self.grosse.upper().find("R")
        return self.grosse[:idx] if idx != -1 else self.grosse

    @property
    def size_right(self) -> str:
        """R17  (від R включно)"""
        idx = self.grosse.upper().find("R")
        return self.grosse[idx:] if idx != -1 else ""

    @classmethod
    def from_dict(cls, d: dict) -> "Tire":
        def _get(*keys, default=""):
            for k in keys:
                v = d.get(k)
                if v is not None and str(v).strip() != "":
                    return str(v).strip()
            return default

        raw_id   = _get("id", "ID", default="0")
        clean_id = "".join(c for c in raw_id if c.isdigit()) or "0"

        return cls(
            id     = int(clean_id),
            grosse = _get("grosse", "Größe", "groesse"),
            dot    = _get("dot",    "DOT"),
            marke  = _get("marke",  "Marke"),
            modell = _get("modell", "Modell"),
            saison = _get("saison", "Saison"),
            preis  = _get("preis",  "Preis"),
        )


# ╔══════════════════════════════════════════════════════════╗
# ║                   КОНФІГУРАЦІЯ ДИЗАЙНУ                  ║
# ╚══════════════════════════════════════════════════════════╝

@dataclass
class StickerConfig:
    bot_username: str = ""

    # Розмір полотна А6 @ 300 DPI
    sticker_w: int = 1748
    sticker_h: int = 1240

    # Шрифти
    font_priority: list = field(default_factory=lambda: [
        "/System/Library/Fonts/Supplemental/Impact.ttf",
        "/System/Library/Fonts/Supplemental/Arial Black.ttf",
        "C:/Windows/Fonts/impact.ttf",
        "C:/Windows/Fonts/ariblk.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ])
    font_size_id:   int = 650
    font_size_text: int = 270

    # ID
    id_stretch_h: float = 1.3
    id_y:         int   = 90

    # Нижній рядок
    bottom_y:        int   = 880
    size_scale_w:    float = 0.60
    r_scale_w:       float = 0.75
    gap_r_year:      int   = 60

    # Відступи
    margin_left:  int = 90
    margin_right: int = 90

    # QR
    qr_x:        int = 90
    qr_y:        int = 160
    qr_size:     int = 390
    # URL, який кодується в QR-код.
    # cleanUrls=true у vercel.json → tire.html доступний як чистий /tire
    # ⚠️ НЕ корінь "/" — там лежить index.html (каталог), який не вміє
    #    читати 4-значний хеш товару і просто ігнорує його.
    # Формат: https://wheel-ads.vercel.app/tire#0080
    # sticker_design.py викликає  config.qr_url_for(tire)  щоб отримати рядок.
    qr_base_url: str = "https://wheel-ads.vercel.app/tire"

    def qr_url_for(self, tire: "Tire") -> str:
        """Повертає повний URL для QR: https://wheel-ads.vercel.app/tire#0080"""
        return f"{self.qr_base_url.rstrip('/')}#{tire.id_str}"

    # Рамка та лінії
    border_width: int = 8
    border_color: str = "black"
    cut_color:    str = "#E0E0E0"
    cut_width:    int = 4


# ╔══════════════════════════════════════════════════════════╗
# ║                    ГЕНЕРАТОР СТІКЕРІВ                   ║
# ╚══════════════════════════════════════════════════════════╝

class StickerGenerator:
    """
    Відповідає за А4-компоновку, збереження файлу і Telegram send.
    Дизайн стікера делегує StickerDesign із sticker_design.py.
    """

    def __init__(self, config: StickerConfig):
        self.cfg = config
        # Імпорт тут, щоб не створювати циклічну залежність
        from sticker_design import StickerDesign
        self._design = StickerDesign(config)

    # ── Один стікер (делегуємо дизайну) ──────────────────────────────────
    def build_sticker(self, tire: Tire) -> Image.Image:
        return self._design.render(tire)

    # ── А4 з 4 стікерами ─────────────────────────────────────────────────
    def build_a4(self, tire: Tire) -> Image.Image:
        sticker = self.build_sticker(tire)
        rotated = sticker.transpose(Image.ROTATE_270)
        rw, rh  = rotated.size

        a4 = Image.new("RGB", (2480, 3508), "white")
        for ox, oy in [(0, 0), (rw, 0), (0, rh), (rw, rh)]:
            a4.paste(rotated, (ox, oy), rotated)

        d = ImageDraw.Draw(a4)
        d.line([(rw, 0),  (rw, 3508)], fill=self.cfg.cut_color, width=self.cfg.cut_width)
        d.line([(0,  rh), (2480, rh)], fill=self.cfg.cut_color, width=self.cfg.cut_width)
        return a4

    # ── Зберегти файл ─────────────────────────────────────────────────────
    def save(self, tire: Tire, out_dir: Optional[str] = None) -> str:
        a4 = self.build_a4(tire)
        out_dir = out_dir or os.getcwd()
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"sticker_{tire.id_str}.png")
        a4.save(path, "PNG", dpi=(300, 300))
        return path

    # ── generate() — аліас save() для сумісності з bot.py ────────────────
    def generate(self, tire: Tire, out_dir: Optional[str] = None) -> str:
        return self.save(tire, out_dir=out_dir or tempfile.gettempdir())

    # ── Відправити в Telegram ─────────────────────────────────────────────
    async def send(self, bot, chat_id: int, tire: Tire) -> None:
        path = self.save(tire, out_dir=tempfile.gettempdir())
        try:
            with open(path, "rb") as f:
                await bot.send_photo(
                    chat_id=chat_id,
                    photo=f,
                    caption=(
                        f"🏷 #{tire.id_str} · {tire.grosse} · DOT {tire.dot_short}"
                        + (f"\n{tire.marke} {tire.modell}".strip() if tire.marke else "")
                        + (f"\n💶 {tire.preis}" if tire.preis else "")
                    ),
                )
        finally:
            if os.path.exists(path):
                os.unlink(path)


# ╔══════════════════════════════════════════════════════════╗
# ║                         ТЕСТ                            ║
# ╚══════════════════════════════════════════════════════════╝

if __name__ == "__main__":
    import subprocess, platform

    cfg  = StickerConfig(bot_username="MyTyreBot")
    tire = Tire(id=54, grosse="205/55R16", dot="2021", marke="Michelin", modell="Primacy 4", preis="89,90 €")
    gen  = StickerGenerator(cfg)
    path = gen.save(tire, out_dir="/tmp/stickers")
    print(f"✅  #{tire.id_str}  {tire.grosse}  DOT {tire.dot_short}  →  {path}")
    print(f"🔗  QR URL: {cfg.qr_url_for(tire)}")

    if platform.system() == "Darwin":    subprocess.run(["open", path])
    elif platform.system() == "Linux":   subprocess.run(["xdg-open", path])
    elif platform.system() == "Windows": os.startfile(path)
```


## app/config.py
```python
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
COL_FELGENTYP    = 7   # G  — Zoll: "R18"
COL_DOT          = 8   # H
COL_SAISON       = 9   # I
COL_SET          = 10  # J
COL_DURCHSCHNITT = 11  # K  — Протектор
COL_BELASTUNG    = 12  # L  — Lastindex
COL_GESCHW       = 13  # M  — Geschwindigkeit
COL_FELGEN       = 14  # N  — Прив'язка до дисків
COL_COMMENT      = 15  # O  — Coment
COL_EINKAUF_PR   = 16  # P  — Einkaufspreis
COL_PREIS        = 17  # Q  — Preis
COL_CLIENT       = 18  # R  — Client
COL_VERKAUF_DAT  = 19  # S  — Verkaufsdatum
COL_EINKAUF_DAT  = 20  # T  — Einkaufsdatum
COL_PHOTO        = 21  # U  — Photo_Folder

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
```


## app/voice_handler.py
```python
from __future__ import annotations
import logging
import os
import datetime
from telegram import Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)

VOICE_DIR = "voice_raw"


def _ensure_dir() -> None:
    os.makedirs(VOICE_DIR, exist_ok=True)


def build_filename(message_id: int) -> str:
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return os.path.join(VOICE_DIR, f"{ts}_{message_id}.ogg")


async def handle_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Зберігає голосове повідомлення як raw .ogg файл."""
    _ensure_dir()

    voice = update.message.voice
    voice_file = await voice.get_file()
    voice_bytes = bytes(await voice_file.download_as_bytearray())

    filename = build_filename(update.message.message_id)
    with open(filename, "wb") as f:
        f.write(voice_bytes)

    duration = voice.duration  # секунди
    size_kb   = len(voice_bytes) // 1024

    logger.info(f"Voice saved: {filename} ({size_kb} KB, {duration}s)")
    await update.message.reply_text(
        f"🎙 Збережено: `{filename}`\n"
        f"⏱ {duration}с | 💾 {size_kb} KB",
        parse_mode="Markdown",
    )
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
rapidfuzz>=3.0
```
