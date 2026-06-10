# PROJECT CONTEXT — carwheel-bot


## app/bot.py
```python
from __future__ import annotations

import logging
import os

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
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

from cloudinary_handler import upload_gallery_photo, upload_quick_photo
from config import ALLOWED_USER_IDS, BOT_USERNAME, TELEGRAM_BOT_TOKEN
from image_processor import process_photo_bytes, process_photo_from_url
from photos_sheet import (
    add_photo,
    get_gallery_count as photos_gallery_count,
    get_gallery_urls,
    get_quick_url,
    mark_used_in_post,
)
from post_generator import generate_kleinanzeigen_post
from sheets import add_tire, add_felgen, get_recent_tires, get_tire_by_id, search_tires, join_grosse
from sheets import _get_sheet, get_next_id
from sticker_generator import StickerConfig, StickerGenerator
from sticker_generator import Tire as StickerTire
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
    ADD_CONFIRM,
    ADD_EDIT_FIELD,
    ADD_EDIT_VALUE,
    ADD_PRICE,
    ADD_SET,
    GALLERY_ID,
    GALLERY_WAIT,
    PROCESS_WAIT,
) = range(10)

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


# ── Клавіатури ────────────────────────────────────────────────────────────────

def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Додати шину",          callback_data="menu_add")],
        [InlineKeyboardButton("📸 Додати фото",          callback_data="menu_addphoto")],
        [InlineKeyboardButton("🖼 Обробити фото",         callback_data="menu_process")],
        [InlineKeyboardButton("📋 Список товарів",       callback_data="menu_list")],
        [InlineKeyboardButton("🔍 Пошук шин на складі",  callback_data="menu_stock")],
        [InlineKeyboardButton("📢 Створити оголошення",  callback_data="menu_post")],
        [InlineKeyboardButton("🏷 Друк наліпки",          callback_data="menu_sticker")],
        [InlineKeyboardButton("🔍 Пошук шин",            callback_data="menu_find")],
        [InlineKeyboardButton("🚗 Пошук по авто",        callback_data="menu_car")],
        [InlineKeyboardButton("🔩 Перевірка диска",      callback_data="menu_fitment")],
    ])


def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Меню", callback_data="menu_back")]])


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
                f"🔹 *{t.get('ID', '?')}* — {t.get('Marke', '')} {t.get('Modell', '')} "
                f"{t.get('Größe', '')} | {t.get('Preis', '')} | {t.get('Status', '')}"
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
    # якщо mode == None — просто ігноруємо

# ── Дії: пошук, авто, диск, пост, склад, наліпка ─────────────────────────────

async def _do_find(msg, query: str) -> None:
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

    lines = [f"🔍 *Знайдено {len(results)} шт. для* `{query}`:\n"]
    for t in results:
        set_info = f" | {t['set']}x" if t.get("set") else ""
        profil   = f" | {t['profil_mm']}мм" if t.get("profil_mm") else ""
        emoji    = SAISON_EMOJI.get(t.get("saison", ""), "")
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


async def _do_car(msg, query: str) -> None:
    found = search_by_car(query)
    text  = format_car_search_report(query, found)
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


async def _do_post_by_id(msg, raw_id: str) -> None:
    tire_id = raw_id.strip().zfill(4)
    tire = get_tire_by_id(tire_id)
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
    mark_used_in_post(tire_id)
    await msg.reply_text(
        f"📸 {len(gallery_urls)} фото готові для посту.\nПозначено як Used_In_Post ✅",
        reply_markup=main_menu_keyboard(),
    )


async def _do_stock_search(msg, query: str) -> None:
    results = search_tires(query)
    if not results:
        await msg.reply_text(
            f"❌ За запитом *{query}* нічого не знайдено.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🔍 Шукати ще", callback_data="menu_stock"),
                InlineKeyboardButton("◀️ Меню",      callback_data="menu_back"),
            ]]),
        )
        return

    lines = [f"🔍 *Результати за «{query}»* — знайдено {len(results)}:\n"]
    for t in results:
        tid    = t.get("ID",     t.get("id",     "?"))
        marke  = t.get("Marke",  t.get("marke",  ""))
        modell = t.get("Modell", t.get("modell", ""))
        grosse = t.get("Größe",  t.get("grosse", ""))
        preis  = t.get("Preis",  t.get("preis",  ""))
        status = t.get("Status", t.get("status", ""))
        saison = t.get("Saison", t.get("saison", ""))
        cnt    = t.get("Anzahl", t.get("set",    ""))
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
        await msg.reply_text(f"❌ Помилка генерації наліпки: {e}")

# ── /add CONVERSATION ─────────────────────────────────────────────────────────

@auth
async def add_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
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


async def add_got_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Отримуємо перше фото — зберігаємо і питаємо чи є ще."""
    if not _is_allowed(update):
        return ConversationHandler.END

    photo_file  = await update.message.photo[-1].get_file()
    photo_bytes = bytes(await photo_file.download_as_bytearray())

    photos: list[bytes] = ctx.user_data.setdefault("photos_bytes", [])
    photos.append(photo_bytes)
    if len(photos) == 1:
        ctx.user_data["photo_bytes"] = photo_bytes

    n = len(photos)
    await update.message.reply_text(
        f"📸 *Фото {n} отримано.*\n\n"
        f"Надішли ще фото _(крупний план маркування — IS/ET, J, KBA)_ "
        f"або натисни *Аналізувати*:",
        parse_mode="Markdown",
        reply_markup=analyze_keyboard(n),
    )
    return ADD_PHOTO_WAIT


async def add_more_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Отримуємо 2-е, 3-є, 4-е фото."""
    if not _is_allowed(update):
        return ConversationHandler.END

    photo_file  = await update.message.photo[-1].get_file()
    photo_bytes = bytes(await photo_file.download_as_bytearray())

    photos: list[bytes] = ctx.user_data.setdefault("photos_bytes", [])
    if len(photos) < 4:
        photos.append(photo_bytes)

    n = len(photos)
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

    photos: list[bytes] = ctx.user_data.get("photos_bytes", [])
    if not photos:
        await query.edit_message_text("📸 Спочатку надішли фото.")
        return ADD_PHOTO

    n = len(photos)
    await query.edit_message_text(
        f"🔍 Аналізую {n} фото через Gemini Vision...",
        parse_mode="Markdown",
    )

    data = await analyze_tire_photo(photos)

    if not data:
        await query.message.reply_text(
            "😕 Не вдалось розпізнати. Надішли інше фото або /cancel"
        )
        return ADD_PHOTO

    _type = data.get("_type", "reifen")
    ctx.user_data["item_type"] = _type

    if _type == "felge":
        ctx.user_data["felge"] = data
        summary  = format_disk_summary(data)
        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✅ Зберегти диск",  callback_data="confirm_ok"),
                InlineKeyboardButton("✏️ Виправити",     callback_data="confirm_edit"),
            ],
            [InlineKeyboardButton("📸 Нове фото",         callback_data="confirm_retry")],
        ])
        await query.message.reply_text(
            f"🔩 *Знайдено диск:*\n\n{summary}\n\n_Що робимо?_",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
        return ADD_CONFIRM

    if _type == "komplett":
        ctx.user_data["vision"] = data.get("reifen") or {}
        ctx.user_data["felge"]  = data.get("felge")  or {}
        summary  = format_komplett_summary(data)
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Вірно",      callback_data="confirm_ok"),
            InlineKeyboardButton("✏️ Виправити", callback_data="confirm_edit"),
        ]])
        await query.message.reply_text(
            f"🔄 *Знайдено комплект:*\n\n{summary}\n\n_Дані вірні?_",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
        return ADD_CONFIRM

    ctx.user_data["vision"] = data
    summary  = format_tire_summary(data)
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Вірно",      callback_data="confirm_ok"),
        InlineKeyboardButton("✏️ Виправити", callback_data="confirm_edit"),
    ]])
    await query.message.reply_text(
        f"Знайдено:\n\n{summary}\n\n_Дані вірні?_",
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
    )
    return ADD_PHOTO_WAIT


async def add_confirm_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    item_type = ctx.user_data.get("item_type", "reifen")

    # ── Retry: надіслати інше фото ─────────────────────────────────────────────
    if query.data == "confirm_retry":
        ctx.user_data.pop("item_type",    None)
        ctx.user_data.pop("felge",        None)
        ctx.user_data.pop("photos_bytes", None)
        ctx.user_data.pop("photo_bytes",  None)
        await query.edit_message_text("📸 Надішли фото або /cancel", parse_mode="Markdown")
        return ADD_PHOTO

    # ── Підтвердити → до ціни ─────────────────────────────────────────────────
    if query.data == "confirm_ok":
        label = "диска" if item_type == "felge" else "товару"
        await query.edit_message_text(
            f"💶 Введи ціну {label} (тільки число, наприклад: `140`)",
            parse_mode="Markdown",
        )
        return ADD_PRICE

    # ── Виправити: для komplett — питаємо шина чи диск ───────────────────────
    if query.data == "confirm_edit":
        if item_type == "komplett":
            await query.message.reply_text(
                "Що виправити?",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("🏎 Шину", callback_data="confirm_edit_reifen"),
                    InlineKeyboardButton("🔩 Диск", callback_data="confirm_edit_felge"),
                ]]),
            )
            return ADD_CONFIRM

        # reifen або felge — одразу до вибору поля
        ctx.user_data["editing_part"] = item_type
        labels = list(DISK_FIELD_LABELS.values() if item_type == "felge" else FIELD_LABELS.values())
        rows   = [labels[i:i+2] for i in range(0, len(labels), 2)]
        await query.message.reply_text(
            "Яке поле виправити?",
            reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
        )
        return ADD_EDIT_FIELD

    if query.data == "confirm_edit_reifen":
        ctx.user_data["editing_part"] = "reifen"
        labels = list(FIELD_LABELS.values())
        rows   = [labels[i:i+2] for i in range(0, len(labels), 2)]
        await query.message.reply_text(
            "Яке поле *шини* виправити?",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
        )
        return ADD_EDIT_FIELD

    if query.data == "confirm_edit_felge":
        ctx.user_data["editing_part"] = "felge"
        labels = list(DISK_FIELD_LABELS.values())
        rows   = [labels[i:i+2] for i in range(0, len(labels), 2)]
        await query.message.reply_text(
            "Яке поле *диска* виправити?",
            parse_mode="Markdown",
            reply_markup=ReplyKeyboardMarkup(rows, one_time_keyboard=True, resize_keyboard=True),
        )
        return ADD_EDIT_FIELD

    return ADD_CONFIRM


async def add_edit_field(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END

    chosen_label  = update.message.text.strip()
    editing_part  = ctx.user_data.get("editing_part", "reifen")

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

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Вірно",         callback_data="confirm_ok"),
        InlineKeyboardButton("✏️ Виправити ще", callback_data="confirm_edit"),
    ]])
    text = f"Оновлено:\n\n{summary}\n\n_Дані вірні?_"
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
    await update.message.reply_text(
        "Кількість шин у сеті?",
        reply_markup=InlineKeyboardMarkup([
            [
                InlineKeyboardButton("1", callback_data="set_1"),
                InlineKeyboardButton("2", callback_data="set_2"),
                InlineKeyboardButton("4", callback_data="set_4"),
            ],
            [InlineKeyboardButton("✏️ Інше", callback_data="set_CUSTOM")],
        ]),
    )
    return ADD_SET


async def add_set_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    if query.data == "set_CUSTOM":
        await query.edit_message_text("Введи кількість шин:")
        return ADD_SET

    set_count = query.data.replace("set_", "")
    await _save_tire(query, ctx, set_count)
    return ConversationHandler.END


async def add_set_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END
    await _save_tire(update, ctx, update.message.text.strip())
    return ConversationHandler.END


# ── _save_tire ────────────────────────────────────────────────────────────────
# Логіка збереження:
#   felge    → тільки в «Диски» (add_felgen), Tires НЕ чіпаємо
#   komplett → шина в Tires (add_tire), диск в «Диски» (add_felgen), той самий ID
#   reifen   → тільки в Tires (add_tire)

async def _save_tire(source, ctx: ContextTypes.DEFAULT_TYPE, set_count: str) -> None:
    item_type = ctx.user_data.get("item_type", "reifen")
    price     = ctx.user_data["price"]
    photo_b   = ctx.user_data["photo_bytes"]

    if hasattr(source, "edit_message_text"):
        await source.edit_message_text("⏳ Зберігаю...")
        chat_id = source.message.chat_id
        bot     = source.get_bot()
    else:
        await source.message.reply_text("⏳ Зберігаю...", reply_markup=ReplyKeyboardRemove())
        chat_id = source.message.chat_id
        bot     = source.message.get_bot()

    sheet   = _get_sheet()
    tire_id = get_next_id(sheet)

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
        description = md_escape(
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

        description = md_escape(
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

        description = md_escape(
            f"{vision.get('marke', '')} {vision.get('modell', '')} {vision.get('grosse', '')}"
        ).strip()
        type_emoji = "🏎"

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
        reply_markup=main_menu_keyboard(),
    )
    ctx.user_data.clear()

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
    tire     = get_tire_by_id(tire_id)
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

    photo_file  = await update.message.photo[-1].get_file()
    photo_bytes = bytes(await photo_file.download_as_bytearray())
    idx          = ctx.user_data["gallery_start_index"] + len(ctx.user_data["gallery_new_urls"])
    url, _cid    = upload_gallery_photo(photo_bytes, tire_id, idx)
    add_photo(tire_id, "gallery", url, index=idx)
    ctx.user_data["gallery_new_urls"].append(url)

    await update.message.reply_text(f"✅ Фото {idx} збережено. Надішли ще або /done")
    return GALLERY_WAIT


async def gallery_done(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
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
            f"🔹 *{t.get('ID', '?')}* — {t.get('Marke', '')} {t.get('Modell', '')} "
            f"{t.get('Größe', '')} | {t.get('Preis', '')} | {t.get('Status', '')}"
        )
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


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
        f"*ID {tire['id']}* — {tire['status']}\n"
        f"🔹 {tire['marke']} {tire['modell']} {tire['grosse']}\n"
        f"🔹 DOT: {tire['dot']} | {tire['saison']} | {tire['set']}x\n"
        f"🔹 Профіль: {tire['profil_mm']} мм | LI: {tire['belastung']} | SI: {tire['geschw']}\n"
        f"🔹 Стан: {tire['comment']}\n"
        f"🔹 Ціна: {tire['preis']}\n"
        f"📸 Галерея: {gallery_cnt} фото\n"
        f"{photo_line}",
        parse_mode="Markdown",
        disable_web_page_preview=False,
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
        await update.message.reply_text(f"❌ Помилка друку: {e}")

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
        await query.message.reply_text(f"❌ Помилка друку: {e}")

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

# ── main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

    # ── Conversation: /add ────────────────────────────────────────────────────
    add_conv = ConversationHandler(
        entry_points=[
            CommandHandler("add",       add_start),
            CallbackQueryHandler(add_start, pattern="^menu_add$"),
        ],
        states={
            ADD_PHOTO: [
                MessageHandler(filters.PHOTO, add_got_photo),
            ],
            ADD_PHOTO_WAIT: [
                MessageHandler(filters.PHOTO, add_more_photo),
                CallbackQueryHandler(analyze_now_callback,  pattern="^analyze_now$"),
                CallbackQueryHandler(analyze_more_callback, pattern="^analyze_more$"),
            ],
            ADD_CONFIRM:    [CallbackQueryHandler(add_confirm_callback, pattern="^confirm_")],
            ADD_EDIT_FIELD: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_edit_field)],
            ADD_EDIT_VALUE: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_edit_value)],
            ADD_PRICE:      [MessageHandler(filters.TEXT & ~filters.COMMAND, add_price)],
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
                MessageHandler(filters.PHOTO, gallery_got_photo),
                CommandHandler("done",        gallery_done),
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

    # ── Conversations (реєструємо ПЕРШИМИ, щоб перехоплювали свої callback/команди) ──
    app.add_handler(add_conv)
    app.add_handler(gallery_conv)
    app.add_handler(process_conv)

    # ── Глобальні callbacks (лише після conversations) ────────────────────────
    app.add_handler(CallbackQueryHandler(
        menu_callback,
        pattern="^menu_(list|back|find|car|fitment|post|stock|sticker)$",
    ))
    app.add_handler(CallbackQueryHandler(print_callback,        pattern=r"^print_\d+$"))
    app.add_handler(CallbackQueryHandler(post_nophoto_callback, pattern=r"^post_nophoto_"))

    # ── Команди ───────────────────────────────────────────────────────────────
    app.add_handler(CommandHandler("start",   cmd_start))
    app.add_handler(CommandHandler("menu",    cmd_menu))
    app.add_handler(CommandHandler("list",    cmd_list))
    app.add_handler(CommandHandler("info",    cmd_info))
    app.add_handler(CommandHandler("post",    cmd_post))
    app.add_handler(CommandHandler("find",    cmd_find))
    app.add_handler(CommandHandler("car",     cmd_car))
    app.add_handler(CommandHandler("fitment", cmd_fitment))
    app.add_handler(CommandHandler("print",   cmd_print))

    # ── Текстовий диспетчер (меню-режими) ────────────────────────────────────
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & filters.User(ALLOWED_USER_IDS),
            awaiting_text_handler,
        ),
        group=2,
    )

    app.add_error_handler(error_handler)

    logger.info("✅ CarWheel Bot started")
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
  Етап 1 — gemini-2.5-pro читає 1–4 зображення і описує все у вільному тексті
            (без response_schema — модель не перестраховується і не ставить null)
  Етап 2 — gemini-2.5-flash парсить текст у JSON за схемою
            (без зображення — швидко, точно, без таймаутів)
  Етап 3 — Python-валідатор + wheel_database lookup:
            • виправляє ET/IS regex
            • узгоджує locher vs pcd
            • якщо pcd=null але є locher+zoll → шукає кандидатів у wheel_database
"""

from __future__ import annotations

import json
import logging
import re
import io
from typing import Any

import google.generativeai as genai
from PIL import Image

from config import GEMINI_API_KEY

logger = logging.getLogger(__name__)

genai.configure(api_key=GEMINI_API_KEY)

# Pro — для аналізу зображення (точне розпізнавання маркування)
_model_vision = genai.GenerativeModel("gemini-2.5-pro")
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
Не пропускай жодного напису на металі.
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

ТЕХНІЧНИЙ ОПИС:
{raw_text}
"""

# ── Post-processing валідатор ─────────────────────────────────────────────────

_ET_RE  = re.compile(r"\b(?:IS|ET)\s*(-?\d{1,3})\b", re.IGNORECASE)
_PCD_RE = re.compile(r"\b(\d)x(\d{2,5}(?:\.\d)?)\b", re.IGNORECASE)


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

    Логіка:
    - Перебираємо ALL_DB
    - Фільтруємо за кількістю отворів (locher) і діаметром (zoll)
    - Якщо ET відомий — залишаємо тільки ті де ET у діапазоні et_min..et_max
    - Якщо збіг єдиний — одразу ставимо pcd/dia без питань
    - Якщо кілька — повертаємо список кандидатів для логування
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

    pcds = list(dict.fromkeys(s.pcd for s in matches))  # унікальні, зберігаємо порядок
    dias = list(dict.fromkeys(str(s.dia) for s in matches))

    logger.info(
        "DB lookup: locher=%s zoll=%s et=%s → pcd_candidates=%s dia_candidates=%s",
        locher, zoll, et, pcds, dias,
    )

    result: dict = {"pcd_candidates": pcds, "dia_candidates": dias}

    # Якщо один унікальний PCD — ставимо одразу
    if len(pcds) == 1:
        result["pcd"] = pcds[0]
    # Якщо один унікальний DIA — ставимо одразу
    if len(dias) == 1:
        result["dia"] = dias[0]

    return result


def _post_process(data: dict, raw_markings: str) -> dict:
    """
    Python-рівень валідації після відповіді моделі:
    1. Очищає псевдо-null рядки
    2. ET: якщо null — спробує regex з raw_text
    3. locher vs pcd: узгоджує
    4. pcd/dia: якщо null — шукає у wheel_database за locher+zoll+et
    """
    # Рекурсивно очищаємо null-рядки
    def _clean_dict(d: dict) -> dict:
        return {k: (_clean_dict(v) if isinstance(v, dict) else _clean_null(v))
                for k, v in d.items()}

    data = _clean_dict(data)

    # Визначаємо де лежать поля диска
    target: dict | None = None
    if data.get("_type") == "felge":
        target = data
    elif data.get("_type") == "komplett":
        target = data.get("felge") or {}

    if target is not None:
        # ET: якщо модель поставила null — спробуємо regex
        if not target.get("et"):
            extracted = _extract_et_from_text(raw_markings)
            if extracted:
                logger.info("Post-process: витягнуто ET=%s з raw_markings regex", extracted)
                target["et"] = extracted

        # Якщо et містить 'IS' або 'ET' в рядку — витягаємо тільки цифру
        et_val = target.get("et")
        if et_val and isinstance(et_val, str):
            m = _ET_RE.search(et_val)
            if m:
                target["et"] = m.group(1)

        # locher vs pcd: узгоджуємо
        locher = target.get("locher")
        pcd    = target.get("pcd")
        if locher and pcd:
            fixed = _validate_pcd_vs_locher(pcd, locher)
            if fixed != pcd:
                target["pcd"] = fixed

        # wheel_database lookup — тільки якщо pcd або dia невідомі
        if not target.get("pcd") or not target.get("dia"):
            db = _db_lookup(
                locher=target.get("locher"),
                zoll=target.get("zoll"),
                et=target.get("et"),
            )
            if db:
                # Заповнюємо тільки порожні поля — не перезаписуємо те що модель знайшла
                if not target.get("pcd") and db.get("pcd"):
                    target["pcd"] = db["pcd"]
                    logger.info("Post-process: pcd=%s з wheel_database", db["pcd"])
                if not target.get("dia") and db.get("dia"):
                    target["dia"] = db["dia"]
                    logger.info("Post-process: dia=%s з wheel_database", db["dia"])
                # Якщо кілька кандидатів — логуємо для діагностики
                if len(db.get("pcd_candidates", [])) > 1:
                    logger.info(
                        "Post-process: кілька PCD кандидатів %s — залишаємо null, потрібне уточнення",
                        db["pcd_candidates"],
                    )

    return data


# ── Препроцесинг зображення ───────────────────────────────────────────────────

def _enhance_for_ocr(image: Image.Image) -> Image.Image:
    """
    Мінімальний препроцесинг — тільки масштаб і конвертація.

    Агресивне підсилення контрасту/різкості руйнує дрібні деталі на брудних або
    засвічених дисках. Gemini Pro добре читає оригінальне зображення; наше завдання —
    лише передати розумний розмір і чистий RGB.
    """
    # Конвертуємо в RGB (якщо RGBA / палітра / CMYK)
    if image.mode != "RGB":
        image = image.convert("RGB")

    # Масштаб: Gemini найкраще читає деталі в діапазоні 1024–2048px.
    # Більше — не дає переваг у розпізнаванні, але збільшує токени.
    w, h = image.size
    max_side = 2048
    if max(w, h) > max_side:
        scale = max_side / max(w, h)
        image = image.resize((int(w * scale), int(h * scale)), Image.LANCZOS)

    return image


# ── Основна функція ───────────────────────────────────────────────────────────

async def analyze_tire_photo(photo_bytes: bytes | list[bytes]) -> dict:
    """
    Аналізує 1–4 фото одного колеса через двоетапний pipeline.

    Приймає:
      photo_bytes: bytes        — одне фото (зворотна сумісність)
      photo_bytes: list[bytes]  — до 4 фото одного колеса з різних ракурсів

    Повертає dict з _type='reifen'|'felge'|'komplett', або {} при помилці.
    """
    # Нормалізуємо вхід — завжди список
    if isinstance(photo_bytes, bytes):
        photos_raw = [photo_bytes]
    else:
        photos_raw = list(photo_bytes[:4])  # Gemini обробляє до 4 зображень оптимально

    try:
        # Препроцесинг кожного фото
        images = [_enhance_for_ocr(Image.open(io.BytesIO(b))) for b in photos_raw]
        n = len(images)
        logger.info("Vision: аналіз %d фото", n)

        # ── Етап 1: вільний аналіз зображень (Pro) ───────────────────────────
        prompt_vision = _PROMPT_VISION.format(n=n)
        resp1 = _model_vision.generate_content(
            [prompt_vision, *images],
            generation_config=genai.types.GenerationConfig(temperature=0.2),
            request_options={"timeout": 90},
        )
        raw_text = resp1.text
        logger.info("=== VISION RAW TEXT ===\n%s\n======================", raw_text)

        # ── Етап 2: парсинг тексту в JSON (Flash) ────────────────────────────
        parse_prompt = _PROMPT_PARSE.format(raw_text=raw_text)
        resp2 = _model_parse.generate_content(
            parse_prompt,
            generation_config=_GEN_CONFIG,
            request_options={"timeout": 30},
        )
        data = json.loads(resp2.text)

        # Логуємо chain-of-thought
        logger.info("=== VISION JSON RESULT ===")
        logger.info("STEP1 holes:    %s", data.pop("step1_count_holes_strictly", "—"))
        logger.info("STEP2 markings: %s", data.pop("step2_raw_markings_scan",    "—"))
        logger.info("STEP3 reason:   %s", data.pop("step3_final_reasoning",       "—"))
        logger.info("==========================")

        item_type = data.pop("type", "reifen")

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

    except json.JSONDecodeError as e:
        raw = locals().get("resp2", None)
        logger.error("Vision JSON parse error: %s | Raw: %s", e, getattr(raw, "text", "")[:300])
        return {}
    except Exception as e:
        logger.error("Vision global error: %s", e, exc_info=True)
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
    lines = [
        f"🔹 Модель:  *{_v(data, 'modell')}*",
        f"🔹 Breite:  *{_v(data, 'grosse')}*",
        f"🔹 PCD:     *{_v(data, 'pcd')}*",
        f"🔹 ET:      *{_v(data, 'et')}*",
        f"🔹 Zoll:    *{_v(data, 'zoll')}*",
        f"🔹 DIA:     *{_v(data, 'dia')}*",
        f"🔹 Löcher:  *{_v(data, 'locher')}*",
    ]
    return "\n".join(lines)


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
from google.oauth2.service_account import Credentials
from config import (
    GOOGLE_SHEETS_ID, GOOGLE_CREDENTIALS_FILE, SHEET_NAME,
    COL_STATUS, COL_ID, COL_MARKE, COL_MODELL, COL_GROSSE, COL_FELGENTYP,
    COL_DOT, COL_SAISON, COL_SET, COL_DURCHSCHNITT,
    COL_BELASTUNG, COL_GESCHW, COL_COMMENT, COL_PREIS,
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

    grosse    → тільки розмір: "195/60"
    felgentyp → тип обода:    "R15C"

    Зворотна сумісність: якщо kolonka Felgentyp порожня, але Größe містить
    повний рядок ("195/60 R15C") — автоматично розбиває через split_grosse().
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
        "id":        pick("ID"),
        "status":    pick("Status", "Статус"),
        "marke":     pick("Marke", "Марка"),
        "modell":    pick("Modell", "Модель"),
        "grosse":    raw_size,
        "felgentyp": raw_felgtyp,
        "dot":       pick("DOT", "Dot"),
        "saison":    pick("Saison", "Сезон"),
        "set":       pick("Set", "Кількість", "Menge"),
        "profil_mm": pick("Profil", "Ø mm", "Durchschnitt", "Профіль"),
        "belastung": pick("LI", "Belastung", "Belastungsindex"),
        "geschw":    pick("SI", "Geschw", "Geschwindigkeit"),
        "comment":   pick("Kommentar", "Zustand", "Коментар", "Comment"),
        "preis":     pick("Preis", "Ціна", "Price"),
    }


# ── ID ────────────────────────────────────────────────────────────────────────

def get_next_id(sheet: gspread.Worksheet) -> str:
    """
    Генерує наступний ID типу 0047.
    Перевіряє ID одночасно в поточному листі (Tires) і в листі 'Диски',
    щоб уникнути дублікатів між таблицями.
    """
    # ID з поточного листа (Tires)
    tires_ids = sheet.col_values(COL_ID)[1:]
    numeric = [int(i) for i in tires_ids if i.strip().isdigit()]

    # ID з листа Диски
    try:
        felgen_sheet = sheet.spreadsheet.worksheet("Диски")
        felgen_ids = felgen_sheet.col_values(COL_ID)[1:]
        numeric += [int(i) for i in felgen_ids if i.strip().isdigit()]
    except Exception as e:
        logger.warning(f"get_next_id: не вдалося прочитати лист 'Диски': {e}")

    next_num = (max(numeric) + 1) if numeric else 1
    return str(next_num).zfill(4)


# ── Запис ─────────────────────────────────────────────────────────────────────

# Колонки аркуша «Диски» (A=1 … P=16)
_D_STATUS   = 2   # B — Status
_D_ID       = 3   # C — ID
_D_REIFEN   = 4   # D — Marke диска
_D_MODELL   = 5   # E — KBA / Modell
_D_SET      = 6   # F — Anzahl im Set
_D_STANDORT = 7   # G — Standort
_D_PREIS    = 8   # H — Preis
_D_GROSSE   = 9   # I — Größe (напр. "7,5J x 17")
_D_PCD      = 10  # J — PCD
_D_ET       = 11  # K — ET
_D_ZOLL     = 12  # L — Zoll
_D_DIA      = 13  # M — DIA
_D_LOECHER  = 14  # N — Anzahl der Löcher
_D_PHOTO    = 15  # O — Photo_Folder
_D_COMMENT  = 16  # P — Kommentar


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
    """
    Додає рядок у лист «Диски».

    Очікувані ключі felgen_data (всі необов'язкові):
        pcd, et, zoll, dia, loecher,
        felgen_marke, felgen_modell, felgen_grosse
    """
    try:
        client = _get_client()
        sheet  = client.open_by_key(GOOGLE_SHEETS_ID).worksheet("Диски")

        # Визначаємо номер наступного рядку по колонці C (ID)
        next_row = len(sheet.col_values(_D_ID)) + 1

        # Дані пишемо явно з колонки C — A і B не чіпаємо (статус не пишемо)
        data = [
            felgen_id,                               # C  — ID
            felgen_data.get("felgen_marke")  or "",  # D  — Reifen (марка диска)
            felgen_data.get("felgen_modell") or "",  # E  — Modell / KBA
            set_count,                               # F  — Anzahl im Set
            "",                                      # G  — Standort (порожньо)
            f"{price},00€" if price else "",         # H  — Preis
            felgen_data.get("felgen_grosse") or "",  # I  — Größe
            felgen_data.get("pcd")           or "",  # J  — PCD
            felgen_data.get("et")            or "",  # K  — ET
            felgen_data.get("zoll")          or "",  # L  — Zoll
            felgen_data.get("dia")           or "",  # M  — DIA
            felgen_data.get("loecher")       or "",  # N  — Anzahl der Löcher
            "",                                      # O  — Photo_Folder (порожньо)
            comment,                                 # P  — Kommentar
        ]

        # Записуємо рівно в діапазон C{next_row}:P{next_row}
        end_col = chr(ord("C") + len(data) - 1)   # = "P"
        sheet.update(
            f"C{next_row}:{end_col}{next_row}",
            [data],
            value_input_option="USER_ENTERED",
        )
        logger.info(f"Added felgen {felgen_id} to 'Диски' row {next_row} | pcd={felgen_data.get('pcd')!r}")
    except Exception as e:
        logger.error(f"add_felgen error: {e}")


def add_tire(vision_data: dict, price: str, set_count: str, tire_id: str | None = None) -> str:
    """
    Додає новий рядок в таблицю Tires.
    Якщо vision_data містить дані диска (pcd / et / zoll / dia…) —
    автоматично зберігає диск у лист «Диски» з тим самим ID (комплект).

    vision_data може містити:
      "grosse"    — тільки розмір ("195/60") або повний рядок ("195/60 R15C")
      "felgentyp" — тип обода ("R15C") — якщо вже розбито Gemini
    Якщо felgentyp відсутній — автоматично розбиває grosse через split_grosse().
    """
    sheet = _get_sheet()
    if tire_id is None:
        tire_id = get_next_id(sheet)

    raw_grosse  = vision_data.get("grosse")    or ""
    raw_felgtyp = vision_data.get("felgentyp") or ""

    if raw_grosse and not raw_felgtyp:
        raw_grosse, raw_felgtyp = split_grosse(raw_grosse)

    # 21 колонка A–U
    row = [""] * 21
    row[COL_ID          - 1] = tire_id
    row[COL_MARKE       - 1] = vision_data.get("marke")     or ""
    row[COL_MODELL      - 1] = vision_data.get("modell")    or ""
    row[COL_GROSSE      - 1] = raw_grosse
    row[COL_FELGENTYP   - 1] = raw_felgtyp
    row[COL_DOT         - 1] = vision_data.get("dot")       or ""
    row[COL_SAISON      - 1] = vision_data.get("saison")    or ""
    row[COL_SET         - 1] = set_count
    row[COL_DURCHSCHNITT- 1] = vision_data.get("profil_mm") or ""
    row[COL_BELASTUNG   - 1] = vision_data.get("belastung") or ""
    row[COL_GESCHW      - 1] = vision_data.get("geschw")    or ""
    row[COL_COMMENT     - 1] = vision_data.get("zustand")   or ""
    row[COL_PREIS       - 1] = f"{price},00€" if price else ""

    sheet.append_row(row, value_input_option="USER_ENTERED")
    logger.info(f"Added tire {tire_id} | grosse={raw_grosse!r} felgentyp={raw_felgtyp!r}")

    # ── Якщо комплект — зберігаємо диск у «Диски» з тим самим ID ──────────────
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


# ── Читання ───────────────────────────────────────────────────────────────────

def get_tire_by_id(tire_id: str) -> dict | None:
    """Повертає нормалізований dict по ID або None. Шукає і '0039' і '39'."""
    try:
        sheet = _get_sheet()
        numeric = tire_id.lstrip("0") or "0"
        cell = sheet.find(tire_id, in_column=COL_ID) or sheet.find(numeric, in_column=COL_ID)
        if not cell:
            return None
        row_vals = sheet.row_values(cell.row)

        def g(col: int) -> str:
            idx = col - 1
            return row_vals[idx] if idx < len(row_vals) else ""

        raw_grosse  = g(COL_GROSSE)
        raw_felgtyp = g(COL_FELGENTYP)

        # Зворотна сумісність зі старими рядками без колонки Felgentyp
        if raw_grosse and not raw_felgtyp:
            raw_grosse, raw_felgtyp = split_grosse(raw_grosse)

        return {
            "id":        g(COL_ID),
            "status":    g(COL_STATUS),
            "marke":     g(COL_MARKE),
            "modell":    g(COL_MODELL),
            "grosse":    raw_grosse,
            "felgentyp": raw_felgtyp,
            "dot":       g(COL_DOT),
            "saison":    g(COL_SAISON),
            "set":       g(COL_SET),
            "profil_mm": g(COL_DURCHSCHNITT),
            "belastung": g(COL_BELASTUNG),
            "geschw":    g(COL_GESCHW),
            "comment":   g(COL_COMMENT),
            "preis":     g(COL_PREIS),
        }
    except Exception as e:
        logger.error(f"get_tire_by_id error: {e}")
        return None


def search_tires(query: str) -> list[dict]:
    """
    Пошук шин за маркою, моделлю, розміром, типом обода або ID.
    Повертає нормалізовані dict.
    """
    try:
        sheet = _get_sheet()
        all_rows = _safe_get_all_rows(sheet)
        q = query.strip().lower()
        results = []
        for row in all_rows:
            searchable = " ".join([
                str(row.get("Marke",     "")),
                str(row.get("Modell",    "")),
                str(row.get("Größe",     "") or row.get("Grosse", "")),
                str(row.get("Felgentyp", "")),
                str(row.get("ID",        "")),
            ]).lower()
            if q in searchable:
                results.append(_normalize_row(row))
        return results
    except Exception as e:
        logger.error(f"search_tires error: {e}")
        return []


def get_recent_tires(limit: int = 10) -> list[dict]:
    """Повертає останні N товарів у нормалізованому форматі."""
    try:
        sheet = _get_sheet()
        all_rows = _safe_get_all_rows(sheet)
        return [_normalize_row(r) for r in all_rows[-limit:][::-1]]
    except Exception as e:
        logger.error(f"get_recent_tires error: {e}")
        return []


# ── Диски ─────────────────────────────────────────────────────────────────────

def get_felgen_stock() -> list[dict]:
    """Читає лист 'Диски' і повертає список дисків зі складу."""
    try:
        client = _get_client()
        sheet  = client.open_by_key(GOOGLE_SHEETS_ID).worksheet("Диски")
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

        # 8 колонок: A(auto row#) пропускаємо — пишемо B..H
        row = [""] * 8
        row[PCOL_TIRE_ID - 1]       = tire_id
        row[PCOL_TYPE - 1]          = photo_type
        row[PCOL_CLOUDINARY_ID - 1] = cloudinary_id
        row[PCOL_URL - 1]           = url
        row[PCOL_UPLOADED_AT - 1]   = _now()
        row[PCOL_USED_IN_POST - 1]  = "FALSE"
        row[PCOL_INDEX - 1]         = index if photo_type == "gallery" else 0

        sheet.append_row(row, value_input_option="USER_ENTERED")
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
        all_rows = sheet.get_all_records()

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
        all_rows = sheet.get_all_records()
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

# ── OEM-марки ─────────────────────────────────────────────────────────────────

_OEM_BRANDS = {"toyota", "bmw", "vw"}


def _is_oem(marke: str) -> bool:
    return marke.strip().lower() in _OEM_BRANDS


# ── Повний рядок розміру ──────────────────────────────────────────────────────

def _full_grosse(item: dict) -> str:
    """
    Збирає повний рядок розміру з двох полів: "195/60" + "R15C" → "195/60 R15C".
    Якщо felgentyp порожній — повертає тільки grosse.
    """
    from sheets import join_grosse
    return join_grosse(
        str(item.get("grosse")    or ""),
        str(item.get("felgentyp") or ""),
    )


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

    return "\n".join(f"▪ {car}" for car in cars[:10])


def _build_passend_reifen(grosse_full: str) -> str:
    """Список авто для шини по повному розміру ("195/60 R15C")."""
    if not grosse_full:
        return ""
    try:
        from wheel_database import check_fitment_by_tyre_size
    except ImportError:
        logger.warning("wheel_database не доступна")
        return ""
    models = check_fitment_by_tyre_size(grosse_full)
    if not models:
        return ""
    return ", ".join(models) + " u. a."


# ── Zustand варіації ──────────────────────────────────────────────────────────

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
    s          = _fmt(item.get("set"), "4")
    marke      = _fmt(item.get("marke"))
    modell     = _fmt(item.get("modell"))
    grosse     = _full_grosse(item)          # "195/60 R15C"
    saison     = _fmt(item.get("saison"))
    dot        = _fmt(item.get("dot"))
    profil     = _fmt(item.get("profil_mm"))
    tid        = _fmt_id(item.get("id", ""))
    comment    = _fmt(item.get("comment"))

    comment_block = f"\n{comment}\n" if comment else ""

    passend = _build_passend_reifen(grosse)
    if passend:
        passend_block = f"\nPassend fuer viele Modelle, z. B.:\n{passend}\n"
    else:
        passend_block = _build_passend_section(item)
        if passend_block:
            cars_inline = ", ".join(
                line.lstrip("▪ ").strip() for line in passend_block.splitlines() if line.strip()
            )
            passend_block = f"\nPassend fuer viele Modelle, z. B.:\n{cars_inline} u. a.\n"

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
    grosse = _full_grosse(item)              # "195/60 R15C" якщо є шина
    tid    = _fmt_id(item.get("id", ""))

    original = "Original " if _is_oem(marke) else ""
    title = f"{marke} Alufelgen {zoll}\" — {s} Stück"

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
    grosse   = _full_grosse(item)            # "195/60 R15C"
    saison   = _fmt(item.get("saison"))
    dot      = _fmt(item.get("dot"))
    profil   = _fmt(item.get("profil_mm"))
    tid      = _fmt_id(item.get("id", ""))
    comment  = _fmt(item.get("comment"))

    original    = "Original " if _is_oem(fmarke) else ""
    saison_label = saison + "reifen" if saison else "Reifen"
    title = f"{s}x {original}{fmarke} Alufelgen {zoll} Zoll {saison_label} {grosse}"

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
        f"grosse={item.get('grosse')!r} felgentyp={item.get('felgentyp')!r} "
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

Перевірка:
  ✅  pcd збігається + ET у діапазоні + DIA <= dia кузова + Zoll у списку
  ⚠️  pcd збігається, але ET або Zoll поза діапазоном
  ❌  pcd не збігається або DIA завеликий
"""

from __future__ import annotations
from dataclasses import dataclass, field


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

    for spec in ALL_DB:
        issues:   list[str] = []
        warnings: list[str] = []

        if spec.pcd != pcd:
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

def search_by_car(query: str) -> list[WheelSpec]:
    """
    Шукає авто в ALL_DB за назвою (нечутливо до регістру, частковий збіг).
    Повертає список WheelSpec що відповідають запиту.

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
    for spec in ALL_DB:
        name_lower = spec.model.lower()
        # Перевіряємо кожне слово запиту (всі мають бути присутні)
        words = [w for w in _re2.split(r"[\s/\-]+", q) if w]
        if all(w in name_lower for w in words):
            found.append(spec)

    return found


def format_car_search_report(query: str, found: list[WheelSpec]) -> str:
    """
    Форматує результат реверсного пошуку по авто для Telegram (Markdown).
    Повертає параметри дисків що підходять до авто + підказку для /fitment.
    """
    if not found:
        return (
            f"🚗 *Авто не знайдено:* `{query}`\n\n"
            "Спробуй точніше, наприклад:\n"
            "`BMW 3er E46`, `Golf 7`, `Audi A4 B8`, `Octavia III`\n\n"
            "_База покриває: VW, Audi, Škoda, SEAT, BMW, Mercedes, Opel, Ford, "
            "Toyota, Honda, Mazda, Hyundai, Kia, Renault, Volvo, Porsche, Nissan, Subaru_"
        )

    header = f"🚗 *Результати для:* `{query}`\n\n"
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

    m = re.search(r"R\s*(\d{2})", grosse, re.IGNORECASE)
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
Обробка фото перед завантаженням на Cloudinary.
- Ресайз до 1600x1200 (зберігає пропорції)
- Конвертація в JPEG
- Налаштування якості

Залежності:
    pip install pillow pillow-heif
"""
from __future__ import annotations

import io
import logging
from PIL import Image

# Реєструє декодер HEIC/HEIF у Pillow — потрібно викликати один раз при імпорті.
# Без цього Pillow не вміє читати .HEIC файли (помилка "cannot identify image file").
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    logging.getLogger(__name__).warning(
        "pillow-heif не встановлено — HEIC файли не підтримуються. "
        "Встановіть: pip install pillow-heif"
    )

logger = logging.getLogger(__name__)

# Максимальний розмір для Kleinanzeigen (рекомендований)
MAX_WIDTH  = 1600
MAX_HEIGHT = 1200
JPEG_QUALITY = 88  # 85-92 — оптимальний баланс якість/розмір


def process_photo(photo_bytes: bytes) -> bytes:
    """
    Приймає сирі байти фото, повертає оброблені байти JPEG.

    Що робить:
      - Конвертує RGBA/P → RGB (підтримка PNG з прозорістю)
      - Змінює розмір до MAX_WIDTH x MAX_HEIGHT (зберігає пропорції)
      - Зберігає як JPEG з якістю JPEG_QUALITY
    """
    try:
        img = Image.open(io.BytesIO(photo_bytes))

        # Конвертуємо в RGB якщо потрібно (PNG, HEIC можуть бути RGBA або P)
        if img.mode in ("RGBA", "P", "LA"):
            background = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            background.paste(img, mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None)
            img = background
        elif img.mode != "RGB":
            img = img.convert("RGB")

        original_size = img.size

        # Ресайз тільки якщо фото більше за максимум
        if img.width > MAX_WIDTH or img.height > MAX_HEIGHT:
            img.thumbnail((MAX_WIDTH, MAX_HEIGHT), Image.LANCZOS)
            logger.info(f"Resized: {original_size} → {img.size}")
        else:
            logger.info(f"No resize needed: {original_size}")

        # Зберігаємо в буфер
        output = io.BytesIO()
        img.save(output, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        output.seek(0)

        result = output.read()
        logger.info(
            f"Processed photo: {len(photo_bytes)//1024}KB → {len(result)//1024}KB"
        )
        return result

    except Exception as e:
        logger.error(f"image_processor error: {e}")
        # Якщо щось пішло не так — повертаємо оригінал
        return photo_bytes


def process_photos(photos: list[bytes]) -> list[bytes]:
    """Обробляє список фото. Зручно для gallery_photo."""
    return [process_photo(p) for p in photos]


def process_photo_from_url(url: str) -> bytes | None:
    """
    Завантажує фото за URL і обробляє його.
    Повертає оброблені байти JPEG або None у разі помилки.
    """
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            photo_bytes = response.read()
        return process_photo(photo_bytes)
    except Exception as e:
        logger.error(f"process_photo_from_url error ({url}): {e}")
        return None


def process_photo_bytes(photo_bytes: bytes) -> io.BytesIO | None:
    """
    Аліас для сумісності з bot.py.
    Повертає io.BytesIO щоб reply_document міг одразу передати файл.
    """
    try:
        result = process_photo(photo_bytes)
        buf = io.BytesIO(result)
        buf.name = "photo.jpg"  # деякі клієнти перевіряють .name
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
        return str(self.id).zfill(3)   # ← 3 знаки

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
    qr_x:    int = 90
    qr_y:    int = 160
    qr_size: int = 390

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

    tire = Tire(id=39, grosse="205/55R16", dot="2021", marke="Michelin", modell="Primacy 4", preis="89,90 €")
    gen  = StickerGenerator(StickerConfig(bot_username="MyTyreBot"))
    path = gen.save(tire, out_dir="/tmp/stickers")
    print(f"✅  #{tire.id_str}  {tire.grosse}  DOT {tire.dot_short}  →  {path}")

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
```
