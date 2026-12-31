from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import time
from io import BytesIO
from typing import Optional

import httpx

from telegram import (
    Bot,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaDocument,
    InputMediaPhoto,
    MenuButtonWebApp,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
    WebAppInfo,
)
from telegram.error import BadRequest as TgBadRequest, NetworkError, TimedOut
from net_resilience import make_persistence, make_request
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from cloudinary_handler import (
    upload_gallery_photo,
    upload_quick_photo,
    get_only_gallery_urls,
    get_folder_photo_index,
    list_all_tire_resources,
    delete_all_photos,
)
from config import (
    ALLOWED_USER_IDS, BOT_USERNAME, MAX_VISION_PHOTOS, SITE_URL, TELEGRAM_BOT_TOKEN,
    VALUATION_TIMEOUT_SECONDS,
)
from parts_mode import register_parts_mode
from fill_mode import register_fill_mode
from parts_rewrite import register_parts_rewrite
from group_watch import register_group_watch
from ka_agent import register_ka_agent
from image_processor import (
    process_photo_bytes,
    process_photo_from_url,
    prepare_for_vision,
    prepare_for_cloudinary,
    prepare_for_gallery,
    prepare_for_kleinanzeigen,
)
from photos_sheet import (
    add_photo,
    add_photos_batch,
    get_gallery_count as photos_gallery_count,
    get_gallery_urls,
    get_quick_url,
    mark_used_in_post,
    get_photo_coverage,
    clear_photos_for_tire,
    sync_photos_from_cloudinary,
)
from kleinanzeigen_draft import build_kleinanzeigen_draft
from post_generator import generate_kleinanzeigen_post
from sheets import add_tire, add_felgen, get_recent_tires, get_tire_by_id, get_felgen_by_id, search_tires, format_find_results, join_grosse, join_felgen_grosse
from sheets import _get_sheet, get_next_id, update_tire_fields, find_size_brand_matches, set_status
from sheets import get_stock_stats, add_expense, clear_stale_photo_folder_paths
from season_model_db import get_known_model_season, record_model_season
from valuation_retry_queue import (
    enqueue_valuation_retry, get_valuation_retry,
    mark_valuation_retry_failed, remove_valuation_retry,
)
from sticker_generator import StickerConfig, StickerGenerator
from sticker_generator import Tire as StickerTire
from valuation import (
    value_item_async,
    format_valuation_summary,
    suggest_price_band_async,
    format_quick_band,
    band_from_valuation,
    market_search_urls,
)
from vision import analyze_tire_photo, format_tire_summary, format_disk_summary, format_komplett_summary
from search_router import smart_search
from voice_handler import handle_voice, voice_confirm_callback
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

# ── Виправлення: глобальний Markdown-fallback, тиші зайвих попереджень ───────
import warnings
from telegram.warnings import PTBUserWarning
from md_safety import install_markdown_fallback, unescape_md

warnings.filterwarnings("ignore", category=PTBUserWarning)
logging.getLogger("httpx").setLevel(logging.WARNING)  # щоб токен не світився в логах
install_markdown_fallback()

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
    ADD_GRAY_CONFIRM,
    BATCH_COLLECT,
    GALLERY_ID,
    GALLERY_WAIT,
    PROCESS_WAIT,
    IMPORT_ID,
    IMPORT_QUICK,
    IMPORT_GALLERY,
) = range(16)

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


def _plain_text(text: str) -> str:
    return unescape_md(text or "")


async def _answer_query(query) -> None:
    if query is None:
        return
    try:
        await query.answer()
    except Exception:
        pass


async def _safe_edit(query, text: str, **kw) -> None:
    """Оновити повідомлення під кнопкою.

    Telegram не вміє edit_message_text на фото/документі (наліпка, JSON KA).
    Тоді пробуємо caption, інакше нове повідомлення — без винятку в чат.
    """
    if query is None:
        return
    markup = kw.get("reply_markup")

    async def _reply_new() -> None:
        msg = getattr(query, "message", None)
        if msg is None:
            return
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            pass
        try:
            await msg.reply_text(text, **kw)
        except TgBadRequest as e:
            err = str(e).lower()
            if "parse" in err or "entities" in err:
                try:
                    await msg.reply_text(_plain_text(text), reply_markup=markup)
                    return
                except Exception as e2:
                    logger.warning("reply after parse error: %s", e2)
                    return
            logger.warning("Не вдалось показати меню після кнопки: %s", e)
        except Exception as e:
            logger.warning("Не вдалось показати меню після кнопки: %s", e)

    try:
        await query.edit_message_text(text, **kw)
        return
    except TgBadRequest as e:
        err = str(e).lower()
        if "not modified" in err:
            return
        if "parse" in err or "entities" in err:
            try:
                await query.edit_message_text(_plain_text(text), reply_markup=markup)
                return
            except TgBadRequest:
                pass
    except Exception as e:
        logger.warning("_safe_edit text: %s", e)

    try:
        cap = text if len(text) <= 1024 else text[:1020] + "…"
        await query.edit_message_caption(caption=cap, **kw)
        return
    except TgBadRequest as e:
        err = str(e).lower()
        if "not modified" in err:
            return
        if "parse" in err or "entities" in err:
            try:
                await query.edit_message_caption(
                    caption=_plain_text(text)[:1024],
                    reply_markup=markup,
                )
                return
            except TgBadRequest:
                pass
    except Exception as e:
        logger.warning("_safe_edit caption: %s", e)

    await _reply_new()


def md_escape(text: str) -> str:
    """Escape Markdown v1 special chars in user-supplied strings."""
    if not text:
        return text
    for ch in ("*", "_", "`", "["):
        text = text.replace(ch, "\\" + ch)
    return text


async def _safe_md(send_fn, text: str, **kw):
    """Надсилає Markdown; якщо Telegram не парсить сутності — повтор без parse_mode."""
    try:
        return await send_fn(text, parse_mode="Markdown", **kw)
    except TgBadRequest as e:
        if "parse" not in str(e).lower() and "entities" not in str(e).lower():
            raise
        plain = unescape_md(text)
        kw.pop("parse_mode", None)
        return await send_fn(plain, **kw)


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
        [
            InlineKeyboardButton("➕ Додати", callback_data="menu_add"),
            InlineKeyboardButton("📦 Пачка", callback_data="menu_addbatch"),
        ],
        [
            InlineKeyboardButton("📸 Фото лоту", callback_data="menu_addphoto"),
            InlineKeyboardButton("📢 Оголошення", callback_data="menu_post"),
        ],
        [
            InlineKeyboardButton("🏷 Наліпка", callback_data="menu_sticker"),
            InlineKeyboardButton("💰 Оцінка", callback_data="menu_value"),
        ],
        [
            InlineKeyboardButton("🔍 Пошук", callback_data="menu_find"),
            InlineKeyboardButton("ℹ️ Склад / фото", callback_data="menu_info"),
        ],
        [
            InlineKeyboardButton("🔧 Деталі", callback_data="mode_parts"),
        ],
    ])


def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Меню", callback_data="menu_back")]])


def info_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 Зведення складу", callback_data="info_stats")],
        [InlineKeyboardButton("❄️ Топ список", callback_data="info_top")],
        [InlineKeyboardButton("🚫 Не пройшли через бота", callback_data="info_notbot")],
        [InlineKeyboardButton("📷 Не сфотографовано", callback_data="info_nophoto")],
        [InlineKeyboardButton("🔄 Треба оновити фото", callback_data="info_needupdate")],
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


def season_choice_row(data: dict) -> list[InlineKeyboardButton]:
    """Швидке ручне підтвердження сезону після підказки AI."""
    current = (data or {}).get("saison")
    choices = (("Sommer", "☀️ Лето"), ("Winter", "❄️ Зима"), ("Ganzjahres", "🌦 Всесезон"))
    return [
        InlineKeyboardButton(
            f"{label}{' ✓' if current == value else ''}",
            callback_data=f"season_set_{value}",
        )
        for value, label in choices
    ]


def _meta_lines(ctx: ContextTypes.DEFAULT_TYPE) -> str:
    """Показує кількість коліс перед рядком ID."""
    lines = []
    qty = ctx.user_data.get("detected_quantity")
    if qty:
        lines.append(f"🔢 *Кількість коліс: {qty} шт.*")

    did = ctx.user_data.get("detected_id")
    if did:
        if ctx.user_data.get("detected_id_source") == "photo":
            lines.append(f"👁️ *На фото побачив ID: #{did}*.")
        elif ctx.user_data.get("detected_id_source") == "manual":
            lines.append(f"✍️ *ID введено вручну: #{did}*.")
        else:
            lines.append(f"🆔 *ID: #{did}*.")
    else:
        lines.append("👁️ ID на фото не розпізнав.")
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
    payload = (args[0] if args else "").strip()
    if payload.startswith("info_") or payload.startswith("edit_") or (
        payload.isdigit() and len(payload) <= 4
    ):
        raw = payload.replace("info_", "").replace("edit_", "")
        tire_id = raw.zfill(4)
        tire = get_tire_by_id(tire_id)
        if not tire:
            await update.message.reply_text(
                f"❌ Шину *#{tire_id}* не знайдено.",
                parse_mode="Markdown",
                reply_markup=main_menu_keyboard(),
            )
            return
        emoji = SAISON_EMOJI.get(tire.get("saison", ""), "")
        size = join_grosse(tire.get("grosse", "") or "", tire.get("felgentyp", "") or "")
        gallery_cnt = photos_gallery_count(tire_id)
        quick_url = get_quick_url(tire_id)
        status = tire.get("status") or "—"
        text = (
            f"🏷 *Лот #{tire_id}* · _{md_escape(str(status))}_\n\n"
            f"🏭 {md_escape(str(tire.get('marke', '')))} {md_escape(str(tire.get('modell', '')))}\n"
            f"📐 {md_escape(size)} {emoji}\n"
            f"📅 DOT {md_escape(str(tire.get('dot', '')))}\n"
            f"🔬 Профіль: {md_escape(str(tire.get('profil_mm', '')))} мм\n"
            f"⚖️ {md_escape(str(tire.get('belastung', '')))} {md_escape(str(tire.get('geschw', '')))}\n"
            f"💶 {md_escape(str(tire.get('preis', '')))}\n"
            f"📸 Галерея: {gallery_cnt} фото"
        )
        buttons = []
        # Сайт «керування» шле /start edit_XXXX — без WebApp кнопки Telegram
        # просто відкриває чат і нічого далі не відбувається.
        if payload.startswith("edit_"):
            web_url = f"{SITE_URL.rstrip('/')}/tire?id={tire_id}"
            buttons.append([
                InlineKeyboardButton(
                    "✏️ Відкрити картку",
                    web_app=WebAppInfo(url=web_url),
                )
            ])
        buttons.append([
            InlineKeyboardButton("📢 Пост", callback_data="menu_post"),
            InlineKeyboardButton("🏷 Наліпка", callback_data=f"print_{tire_id}"),
        ])
        if payload.startswith("edit_") or _is_allowed(update):
            buttons.append([
                InlineKeyboardButton("📸 Додати фото", callback_data="menu_addphoto"),
                InlineKeyboardButton("◀️ Меню", callback_data="menu_back"),
            ])
        else:
            buttons.append([InlineKeyboardButton("◀️ Меню", callback_data="menu_back")])
        await _safe_md(
            update.message.reply_text,
            text,
            reply_markup=InlineKeyboardMarkup(buttons),
        )
        if quick_url:
            try:
                await update.message.reply_photo(quick_url, caption="Головне фото")
            except Exception:
                pass
        return
    await show_main_menu(update)

# ── Меню callbacks ────────────────────────────────────────────────────────────

async def menu_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await _answer_query(query)

    if not _is_allowed(update):
        return

    data = query.data
    if data == "menu_back":
        ctx.user_data.clear()
    else:
        ctx.user_data.pop("awaiting", None)

    if data == "menu_back":
        await show_main_menu(update)

    elif data in ("menu_find", "menu_stock", "menu_disks", "menu_car", "menu_fitment"):
        # menu_stock лишається тут для сумісності зі старими inline-клавіатурами,
        # що вже висять у чатах користувачів — раніше це був окремий (гірший) пошук,
        # тепер обидва ведуть в один об'єднаний _do_find.
        ctx.user_data["awaiting"] = "find"
        await _safe_edit(
            query,
            "🔍 *Пошук*\n\n"
            "Введи що завгодно — я сам розберусь:\n"
            "• розмір / сезон: `225/45 R17`, `Michelin зима`\n"
            "• ID: `0081`\n"
            "• авто: `Golf 7`, `Fiat Panda` — покажу дані авто, потім диски та шини зі складу\n"
            "• параметри диска: `5x112 ET40 R18`",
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

    elif data == "menu_sticker":
        ctx.user_data["awaiting"] = "sticker"
        await _safe_edit(
            query,
            "🏷 *Наліпка для рулону Zebra ZD-421*\n\n"
            "Введи ID товару (наприклад: `0021`):\n\n"
            "_PNG 148×104 мм, QR відкриває лот у Telegram_",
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
            "ℹ️ *Склад і фото*\n\n⏳ Синхронізую Photos з Cloudinary…",
            parse_mode="Markdown",
        )
        sync_note = ""
        try:
            sync_stats = await asyncio.to_thread(_sync_photos_on_info)
            sync_note = (
                f"\n\n_Photos ↔ Cloudinary: {sync_stats.get('written', 0)} рядків"
                f" (пропущено {sync_stats.get('skipped', 0)})_"
            )
        except Exception as e:
            logger.error(f"menu_info photo sync: {e}", exc_info=True)
            sync_note = "\n\n_⚠️ Синк Photos не вдався — цифри можуть бути застарілі._"
        await _safe_edit(
            query,
            "ℹ️ *Склад і фото*\n\nОбери розділ:" + sync_note,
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

    else:
        # menu_add / menu_addphoto тощо з «залиплої» клавіатури під час іншої дії
        await show_main_menu(update)

# ── Інфо: діагностика (не пройшли через бота / не сфотографовано) ────────────

async def _send_id_list(msg, header: str, lines: list[str], *, markdown: bool = True) -> None:
    """Надсилає список рядків (ID ± мітки), дробить за лімітом Telegram."""
    kw = {"reply_markup": info_back_keyboard()}
    if markdown:
        kw["parse_mode"] = "Markdown"

    if not lines:
        await msg.reply_text(
            f"{header}\n\n(усі ОК)" if not markdown else f"{header}\n\n_(усі ОК ✅)_",
            **kw,
        )
        return

    chunks: list[str] = []
    current = [header, ""]
    current_len = len(header) + 1
    for line in lines:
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
        send_kw = {}
        if markdown:
            send_kw["parse_mode"] = "Markdown"
        if is_last:
            send_kw["reply_markup"] = info_back_keyboard()
        await msg.reply_text(chunk, **send_kw)


async def info_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not _is_allowed(update):
        return

    if query.data not in (
        "info_notbot", "info_nophoto", "info_stats", "info_top", "info_needupdate",
    ):
        return

    await query.message.reply_text("⏳ Рахую...")

    if query.data == "info_top":
        try:
            from sheets import get_winter_top_by_price
            winter = get_winter_top_by_price(include_sold=False)
        except Exception as e:
            logger.error(f"info_top error: {e}", exc_info=True)
            await query.message.reply_text(
                "❌ Помилка читання таблиці.",
                reply_markup=info_back_keyboard(),
            )
            return
        if not winter:
            # діагностика: скільки взагалі живих шин без фільтра сезону
            try:
                from sheets import get_inventory_lots
                live = [
                    L for L in get_inventory_lots(include_sold=False)
                    if L.get("kind") != "felgen"
                ]
                seasons = {}
                for L in live:
                    key = (L.get("saison") or "—").strip() or "—"
                    seasons[key] = seasons.get(key, 0) + 1
                top_s = ", ".join(f"{k}: {v}" for k, v in sorted(seasons.items(), key=lambda x: -x[1])[:8])
                hint = f"\n\n_На складі шин/комплектів: {len(live)}. Saison у табл.: {top_s}_"
            except Exception:
                hint = ""
            await query.message.reply_text(
                "❄️ *Топ список*\n\nНемає зимових лотів (Winter / зима) серед непроданих."
                + hint,
                parse_mode="Markdown",
                reply_markup=info_back_keyboard(),
            )
            return
        header = (
            f"❄️ Топ список — зима ({len(winter)} шт.)\n"
            "від найвищої Preis до найнижчої, без проданих"
        )
        lines = []
        for i, lot in enumerate(winter, 1):
            tid = str(lot.get("id") or "?")
            marke = str(lot.get("marke") or "")
            modell = str(lot.get("modell") or "")
            size = str(lot.get("grosse") or "")
            preis = str(lot.get("preis") or "—")
            grey = " (Сірий)" if lot.get("status") == "grau" else ""
            kind = "🔄" if lot.get("kind") == "komplett" else "🏎"
            lines.append(
                f"{i}. {kind} #{tid} — {marke} {modell}\n"
                f"   {size} · {preis}{grey}"
            )
        await _send_id_list(query.message, header, lines, markdown=False)
        return

    try:
        from sheets import get_inventory_lots
        lots_all = get_inventory_lots(include_sold=True)
        lots_live = [L for L in lots_all if L["status"] != "verkauft"]
        # Cloudinary = наявність файлів; Photos = KA / типи (після синку на menu_info)
        folder_index = get_folder_photo_index()
        sheet_index = get_photo_coverage()
    except Exception as e:
        logger.error(f"info_callback error: {e}", exc_info=True)
        await query.message.reply_text(
            "❌ Помилка звернення до бази або Cloudinary.",
            reply_markup=info_back_keyboard(),
        )
        return

    def _cloud_total(tid: str) -> int:
        return int(folder_index.get(tid, {}).get("total_count") or 0)

    def _ka_ready(tid: str) -> int:
        return int(sheet_index.get(tid, {}).get("ka_ready") or 0)

    # «Пройшли через бота» — є папка/файли в Cloudinary (бот завжди туди грузить)
    def _in_bot(tid: str) -> bool:
        return tid in folder_index

    live_ids = [L["id"] for L in lots_live]
    by_id = {L["id"]: L for L in lots_live}

    def _id_lines(ids: list[str]) -> list[str]:
        lines = []
        for tid in ids:
            lot = by_id.get(tid) or {}
            n = _cloud_total(tid)
            grey = " (Сірий)" if lot.get("status") == "grau" else ""
            extra = f" · {n} фото" if n else ""
            lines.append(f"• #{tid}{extra}{grey}")
        return lines

    if query.data == "info_stats":
        stock = get_stock_stats()
        through = sum(1 for i in live_ids if _in_bot(i))
        # Відфоткані = більше 2 фото в папці Cloudinary
        photographed = sum(1 for i in live_ids if _cloud_total(i) > 2)
        need_upd = sum(1 for i in live_ids if 1 <= _cloud_total(i) <= 2)
        ka_ok = sum(1 for i in live_ids if _ka_ready(i) > 0)
        n_live = len(live_ids)
        text = (
            f"📊 *Зведення складу*\n\n"
            f"Усього лотів: *{stock['total']}*\n"
            f"✅ Доступно: *{stock['lager']}*\n"
            f"⚪️ Без статусу: *{stock.get('empty', 0)}*\n"
            f"🩶 Сірий: *{stock['grau']}*\n"
            f"💰 Продано: *{stock['verkauft']}*\n"
            f"🏎 Шини: {stock['reifen']} · 🔄 Комплекти: {stock['komplett']} · "
            f"🔩 Диски (окремо): {stock['felgen_only']}\n\n"
            f"*Фото* _(без проданих, {n_live} лотів; Cloudinary)_:\n"
            f"🤖 Пройшли через бота: *{through}/{n_live}*\n"
            f"📷 Відфоткані (>2 фото): *{photographed}/{n_live}*\n"
            f"🔄 Треба оновити (1–2 фото): *{need_upd}/{n_live}*\n"
            f"🖼 Готові до Kleinanzeigen: *{ka_ok}/{n_live}*"
        )
        await query.message.reply_text(text, parse_mode="Markdown", reply_markup=info_back_keyboard())
        return

    if query.data == "info_notbot":
        missing = [i for i in live_ids if not _in_bot(i)]
        await _send_id_list(
            query.message,
            f"🚫 *Не пройшли через бота: {len(missing)}* _(без проданих; немає в Cloudinary)_",
            _id_lines(missing),
        )
        return

    if query.data == "info_nophoto":
        missing = [i for i in live_ids if _cloud_total(i) == 0]
        await _send_id_list(
            query.message,
            f"📷 *Не сфотографовано: {len(missing)}* _(0 фото в Cloudinary; сірі — у дужках)_",
            _id_lines(missing),
        )
        return

    if query.data == "info_needupdate":
        # Баг минулого: замість пачки лишилось 1 (або ≤2) фото
        need = [i for i in live_ids if 1 <= _cloud_total(i) <= 2]
        await _send_id_list(
            query.message,
            f"🔄 *Треба оновити фото: {len(need)}* _(1–2 файли в папці; без проданих)_",
            _id_lines(need),
        )
        return


def _sync_photos_on_info() -> dict:
    """
    Автоочистка Photos ↔ Cloudinary при відкритті «Інфо»
    (логіка як Apps Script syncPhotosFromCloudinary + чистка застарілих tires/-шляхів у Notiz).
    """
    resources = list_all_tire_resources()
    stats = sync_photos_from_cloudinary(resources)
    try:
        clear_stale_photo_folder_paths()
    except Exception as e:
        logger.warning("clear_stale_photo_folder_paths: %s", e)
    return stats


# ── Текстовий хендлер (диспетчер за ctx.user_data["awaiting"]) ───────────────

async def awaiting_text_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_allowed(update):
        return

    mode = ctx.user_data.pop("awaiting", None)
    text = update.message.text.strip()

    if mode == "find":
        await _do_find(update.message, text)
    elif mode == "disk_search":
        await _do_disk_search(update.message, text)
    elif mode == "car":
        await _do_car(update.message, text)
    elif mode == "fitment":
        await _do_fitment(update.message, text)
    elif mode == "post_id":
        await _do_post_by_id(update.message, text)
    elif mode == "stock":  # legacy awaiting-стан, тепер веде туди ж, що й "find"
        await _do_find(update.message, text)
    elif mode == "sticker":
        await _do_sticker(update.message, text)
    elif mode == "value":
        await _do_value(update.message, text)
    elif mode == "expense":
        await _do_expense(update.message, text)
    # якщо mode == None — просто ігноруємо

# ── Дії: пошук, авто, диск, пост, склад, наліпка ─────────────────────────────

async def _do_find(msg, query: str) -> None:
    """Єдина точка входу для пошуку по складу (шини + диски) — той самий текст, що й ГС-пошук."""
    chunks = await asyncio.to_thread(smart_search, query)
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🔍 Шукати ще", callback_data="menu_find"),
        InlineKeyboardButton("◀️ Меню",      callback_data="menu_back"),
    ]])
    for i, text in enumerate(chunks):
        markup = kb if i == len(chunks) - 1 else None
        try:
            await msg.reply_text(text, parse_mode="Markdown", disable_web_page_preview=True, reply_markup=markup)
        except Exception as exc:  # крива розмітка — шлемо без форматування
            logger.warning("Markdown у відповіді пошуку не прийнято (%s), шлю без форматування", exc)
            await msg.reply_text(text.replace("*", "").replace("`", ""), disable_web_page_preview=True, reply_markup=markup)


async def _do_car(msg, query: str) -> None:
    await _do_find(msg, query)


async def _do_disk_search(msg, query: str) -> None:
    """Збережено для сумісності: раніше окремий пошук дисків, тепер єдиний пошук (search_router.smart_search)."""
    await _do_find(msg, query)


async def _do_disk_search_legacy(msg, query: str) -> None:
    """(не використовується) Стара логіка окремого пошуку дисків — можна видалити."""
    raw = query.strip()
    if raw.isdigit():
        from sheets import get_felgen_by_id
        disk = get_felgen_by_id(raw.zfill(4))
        if disk:
            lines = [f"🔩 *Диск #{raw.zfill(4)}*"]
            for label, key in (("Марка", "marke"), ("Модель", "modell"), ("Розмір", "grosse"),
                               ("PCD", "pcd"), ("ET", "et"), ("Zoll", "zoll"),
                               ("DIA", "dia"), ("Лунок", "loecher"), ("Ціна", "preis"), ("Статус", "status")):
                if disk.get(key): lines.append(f"{label}: {disk[key]}")
            result = "\n".join(lines)
        else:
            result = f"❌ Диск з ID {raw.zfill(4)} не знайдено."
    elif parse_wheel_string(raw) and all(k in parse_wheel_string(raw) for k in ("pcd", "et", "zoll")):
        parsed = parse_wheel_string(raw)
        result = format_fitment_report(parsed["pcd"], parsed["et"], parsed["zoll"], parsed.get("dia"))
    elif re.search(r"\b(?:golf|bmw|audi|octavia|mercedes|vw|skoda|ford|opel|seat|toyota|honda)\b", raw, re.I):
        found, exact = search_by_car(raw)
        result = format_car_search_report(raw, found, exact)
    else:
        found = search_tires(raw)
        result = format_find_results(raw) if found else format_car_search_report(raw, *search_by_car(raw))
    await msg.reply_text(result, parse_mode="Markdown", disable_web_page_preview=True,
                         reply_markup=InlineKeyboardMarkup([[
                             InlineKeyboardButton("🔩 Шукати ще", callback_data="menu_disks"),
                             InlineKeyboardButton("◀️ Меню", callback_data="menu_back")
                         ]]))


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


async def _animate_valuation_status(status_msg, started_at: float) -> None:
    """Показує прогрес під час пошуку comps і запиту до AI."""
    phases = (
        "🔎 Шукаю схожі товари",
        "📦 Зіставляю кількість у комплектах",
        "🏷 Перевіряю DOT і характеристики",
        "🤖 Отримую оцінку AI",
    )
    index = 0
    while True:
        await asyncio.sleep(4)
        elapsed = int(time.monotonic() - started_at)
        dots = "." * (index % 3 + 1)
        try:
            await status_msg.edit_text(f"{phases[index % len(phases)]}{dots} · {elapsed} с")
        except Exception as exc:
            logger.debug("valuation progress edit failed: %s", exc)
        index += 1


async def _collect_valuation_results(item: dict, msg) -> tuple[dict, dict, bool, int | None]:
    """Паралельно збирає оцінки, повертає швидко й ставить збій AI в локальну чергу."""
    wait_seconds = VALUATION_TIMEOUT_SECONDS + 5
    status_msg = await msg.reply_text("🔎 Шукаю схожі товари та рахую ціну...")
    started_at = time.monotonic()
    animation = asyncio.create_task(_animate_valuation_status(status_msg, started_at))
    quick_task = asyncio.create_task(suggest_price_band_async(item))
    ai_task = asyncio.create_task(value_item_async(item))
    quick: dict = {}
    valuation: dict = {}
    ai_timed_out = False
    retry_id = None
    try:
        done, pending = await asyncio.wait(
            (quick_task, ai_task), timeout=wait_seconds, return_when=asyncio.ALL_COMPLETED,
        )
        for task in pending:
            task.cancel()

        if quick_task in done:
            try:
                quick = quick_task.result()
                if not isinstance(quick, dict):
                    quick = {}
            except Exception as exc:
                logger.warning("valuation quick comps failed: %s", exc)
        else:
            logger.warning("valuation quick comps exceeded %s-second limit", wait_seconds)

        if ai_task in done:
            try:
                valuation = ai_task.result()
                if not isinstance(valuation, dict):
                    valuation = {}
            except Exception as exc:
                logger.warning("valuation AI failed: %s", exc)
        else:
            ai_timed_out = True
            logger.warning("valuation AI exceeded %s-second limit", wait_seconds)

        if quick.get("estimated_target_price_eur") is not None:
            await msg.reply_text(
                format_quick_band(quick, item),
                parse_mode="Markdown", disable_web_page_preview=True,
            )
        if not band_from_valuation(valuation):
            retry_id = enqueue_valuation_retry(
                item, msg.chat_id,
                "AI timeout" if ai_timed_out else "AI returned no usable valuation",
            )
    finally:
        for task in (quick_task, ai_task):
            if not task.done():
                task.cancel()
        animation.cancel()
        try:
            await animation
        except asyncio.CancelledError:
            pass
        try:
            await status_msg.edit_text("✅ Пошук і розрахунок завершено.")
        except Exception:
            pass
    return quick, valuation, ai_timed_out, retry_id


async def valuation_retry_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Retries one persisted failed estimate with the same short timeout."""
    query = update.callback_query
    await query.answer()
    if not _is_allowed(update):
        return
    try:
        retry_id = int(query.data.removeprefix("valuation_retry_"))
    except ValueError:
        return
    queued = get_valuation_retry(retry_id, query.message.chat_id)
    if not queued:
        await query.edit_message_text("Цей запит уже прибрано з черги.")
        return

    retry_wait_seconds = VALUATION_TIMEOUT_SECONDS + 5
    await query.edit_message_text(
        f"🔄 Повторюю AI-оцінку (ліміт {retry_wait_seconds} с)..."
    )
    try:
        result = await asyncio.wait_for(
            value_item_async(queued["item"]), timeout=retry_wait_seconds,
        )
    except Exception as exc:
        result = {}
        error = str(exc) or type(exc).__name__
    else:
        error = "AI returned no usable valuation"

    if band_from_valuation(result):
        remove_valuation_retry(retry_id)
        if ctx.user_data.pop("awaiting_valuation_retry_price", False):
            target = (result.get("valuation_summary") or {}).get("estimated_target_price_eur")
            if target is not None:
                target_str = str(int(target))
                ctx.user_data["suggested_price"] = target_str
                await query.message.reply_text(
                    f"💰 *AI-оцінка після повтору: {target_str}€* за весь лот. "
                    "Прийняти або введи свою ціну:",
                    parse_mode="Markdown",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton(f"✅ Прийняти {target_str}€", callback_data="price_accept")],
                        [InlineKeyboardButton("❌ Скасувати", callback_data="menu_back")],
                    ]),
                )
                return ADD_PRICE
        await query.message.reply_text(
            format_valuation_summary(result), parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Меню", callback_data="menu_back")]]),
        )
        return

    mark_valuation_retry_failed(retry_id, error)
    retry_in_add = bool(ctx.user_data.get("awaiting_valuation_retry_price"))
    await query.message.reply_text(
        f"⏱ AI поки не відповів. Запит #{retry_id} залишився в локальній черзі.",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔁 Повторити пізніше", callback_data=f"valuation_retry_{retry_id}")],
            [InlineKeyboardButton("❌ Скасувати", callback_data="menu_back")]
            if retry_in_add else [InlineKeyboardButton("◀️ Меню", callback_data="menu_back")],
        ]),
    )
    return ADD_PRICE if retry_in_add else None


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
        "quantity":         (tire.get("set") if tire else None) or (felgen.get("set") if felgen else None) or 4,
    }

    quick, result, ai_timed_out, retry_id = await _collect_valuation_results(item, msg)
    # Оцінка лише в чат — у таблицю Markt_* / Preis не пишемо
    urls = market_search_urls(item)
    if result.get("valuation_summary", {}).get("estimated_target_price_eur") is None:
        summary = "⏱ AI не відповів вчасно. " if ai_timed_out else "⚠️ AI-оцінка недоступна. "
        if quick.get("estimated_target_price_eur") is not None:
            summary += (
                f"Швидкий орієнтир для {item['quantity']} шт.: "
                f"*{quick['estimated_target_price_eur']} €* (ціна за весь лот)."
            )
        else:
            summary += "Не вдалося отримати оцінку. Спробуй ще раз пізніше."
    else:
        summary = format_valuation_summary(result)
    summary += f"\n\n[KA пошук]({urls['kleinanzeigen']}) · [eBay sold]({urls['ebay']})"
    result_buttons = []
    if retry_id:
        result_buttons.append([InlineKeyboardButton(
            "🔁 Повторити AI пізніше", callback_data=f"valuation_retry_{retry_id}"
        )])
    result_buttons.append([
        InlineKeyboardButton("💰 Ще раз", callback_data="menu_value"),
        InlineKeyboardButton("◀️ Меню", callback_data="menu_back"),
    ])
    await msg.reply_text(
        summary,
        parse_mode="Markdown",
        disable_web_page_preview=True,
        reply_markup=InlineKeyboardMarkup(result_buttons),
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
        "quantity":         ctx.user_data.get("detected_quantity") or 4,
    }


async def _ask_set_count(msg, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """
    Підтверджує кількість до оцінки, щоб розрахувати суму для правильного розміру лоту.
    """
    qty  = ctx.user_data.get("detected_quantity")
    rows = [[
        InlineKeyboardButton("1", callback_data="set_1"),
        InlineKeyboardButton("2", callback_data="set_2"),
        InlineKeyboardButton("4", callback_data="set_4"),
    ]]
    text = "Спочатку підтвердь кількість у лоті — автооцінка буде за весь цей комплект."
    if qty and qty not in ("1", "2", "4"):
        rows.append([InlineKeyboardButton(f"{qty} (з фото)", callback_data=f"set_{qty}")])
    elif qty:
        qty_source = ctx.user_data.get("detected_quantity_source")
        if qty_source == "manual":
            text += f"\n\n_Підтверджено вручну: {qty}_"
        else:
            text += f"\n\n_На фото розпізнано: {qty}_"
    rows.append([InlineKeyboardButton("✏️ Інше", callback_data="set_CUSTOM")])
    rows.append([InlineKeyboardButton("❌ Скасувати", callback_data="menu_back")])

    await msg.reply_text(text, reply_markup=InlineKeyboardMarkup(rows))
    return ADD_SET


async def _send_ka_draft(msg, item: dict, gallery_urls: list) -> None:
    """JSON-чернетка + посилання на форму KA. Публікацію/оплату не робить."""
    try:
        draft = build_kleinanzeigen_draft(item, photo_urls=gallery_urls)
        raw = json.dumps(draft, ensure_ascii=False, indent=2)
        buf = BytesIO(raw.encode("utf-8"))
        buf.name = filename = f"ka_{draft['id']}.json"
        buf.seek(0)
        hint = draft.get("category_hint") or ""
        caption = (
            f"🧩 Чернетка KA #{draft['id']}\n"
            f"{draft['category_name']}\n"
            f"{hint}\n"
            f"{draft['title'][:80]}\n"
            f"{draft['price']} € · PLZ {draft['zip'] or '—'}\n\n"
            "Розширення: «Взяти JSON з буфера» або завантаж файл. "
            "Оплату буста тицяєш сам."
        )
        await msg.reply_document(
            document=buf,
            filename=filename,
            caption=caption[:1024],
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🌐 Форма Kleinanzeigen", url=draft["form_url"])],
                [InlineKeyboardButton("📋 JSON у буфер", callback_data=f"ka_json_{draft['id']}")],
                [
                    InlineKeyboardButton("◀️ Назад", callback_data="menu_post"),
                    InlineKeyboardButton("◀️ Меню", callback_data="menu_back"),
                ],
            ]),
        )
    except Exception as e:
        logger.error(f"KA draft error: {e}", exc_info=True)
        await msg.reply_text(f"⚠️ Чернетку KA не зібрав: {e}")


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
                InlineKeyboardButton("◀️ Назад",         callback_data="menu_post"),
                InlineKeyboardButton("◀️ Меню",          callback_data="menu_back"),
            ]]),
        )
        return

    await msg.reply_text(
        "✍️ Генерую текст посту...",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("◀️ Назад", callback_data="menu_post"),
            InlineKeyboardButton("◀️ Меню", callback_data="menu_back"),
        ]]),
    )
    tire["gallery_urls"] = gallery_urls
    post_text = generate_kleinanzeigen_post(tire)
    await msg.reply_text(post_text)

    # ── Завантажуємо фото з Cloudinary і надсилаємо як файли (без стиснення) ──
    await msg.reply_text(f"📥 Завантажую {len(gallery_urls)} фото з Cloudinary…")
    media: list[InputMediaDocument] = []

    async def _fetch_ka_photo(client: httpx.AsyncClient, i: int, url: str):
        resp = await client.get(url)
        resp.raise_for_status()
        buf = BytesIO(resp.content)
        buf.name = f"img_{i + 1}.jpg"
        return InputMediaDocument(media=buf)

    async with httpx.AsyncClient(timeout=30) as client:
        fetched = await asyncio.gather(
            *[_fetch_ka_photo(client, i, url) for i, url in enumerate(gallery_urls)],
            return_exceptions=True,
        )
    for i, item in enumerate(fetched):
        if isinstance(item, Exception):
            logger.warning(
                f"Не вдалося завантажити фото {i + 1}/{len(gallery_urls)} ({gallery_urls[i]}): {item}"
            )
            continue
        media.append(item)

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
    )
    await _send_ka_draft(msg, tire, gallery_urls)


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

    await msg.reply_text("🖨 Генерую наліпку для рулону...")
    try:
        sticker = StickerTire.from_dict(tire)
        png_path = _sticker_gen.generate(sticker)
        size = join_grosse(str(tire.get("grosse", "")), str(tire.get("felgentyp", ""))) or sticker.grosse
        with open(png_path, "rb") as f:
            await msg.reply_document(
                document=f,
                filename=f"sticker_{tire_id}_roll.png",
                caption=(
                    f"🏷 Наліпка #{tire_id} · рулон Zebra 148×104 мм\n"
                    f"{tire.get('marke', '')} {tire.get('modell', '')} "
                    f"{size} | DOT {str(tire.get('dot', ''))[-2:]}\n"
                    f"QR: відкриває лот у Telegram"
                ),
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


async def _do_expense(msg, raw: str) -> None:
    """Формат: 12.99 anzeige 0080 коментар"""
    parts = raw.strip().split()
    if not parts:
        await msg.reply_text("Введи суму, наприклад: `12.99 anzeige 0080 буст`", parse_mode="Markdown")
        return
    amount = parts[0].replace(",", ".").replace("€", "")
    exp_type = parts[1].lower() if len(parts) > 1 else "anzeige"
    if exp_type not in ("anzeige", "boost", "einkauf", "sonstiges"):
        exp_type = "sonstiges"
    item_id = ""
    note_parts = parts[2:]
    if note_parts and note_parts[0].replace("#", "").isdigit():
        item_id = note_parts[0].replace("#", "").zfill(4)
        note_parts = note_parts[1:]
    note = " ".join(note_parts)
    status = ""
    if item_id:
        item = get_tire_by_id(item_id) or {}
        status = item.get("status") or ""
    ok = add_expense(amount, exp_type, item_id, note, status)
    if not ok:
        await msg.reply_text("❌ Не вдалось записати витрату.", reply_markup=main_menu_keyboard())
        return
    await msg.reply_text(
        f"✅ Витрата {amount}€ · {exp_type}"
        + (f" · #{item_id}" if item_id else "")
        + (f" · {note}" if note else ""),
        reply_markup=main_menu_keyboard(),
    )

# ── /add CONVERSATION ─────────────────────────────────────────────────────────

@auth
async def add_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    ctx.user_data.clear()
    ctx.user_data["_add_photo_lock"] = asyncio.Lock()
    text = (
        "📸 Надішли фото шини.\n"
        "Gemini Vision розпізнає дані автоматично.\n\n"
        "💡 _Дрібні штампи (ET/IS, KBA) краще читаються, якщо надіслати як файл (Document)_\n\n"
        "_/cancel — повернутись у меню_"
    )
    kb = back_keyboard()
    if update.callback_query:
        await _answer_query(update.callback_query)
        await _safe_edit(
            update.callback_query, text, parse_mode="Markdown", reply_markup=kb,
        )
        ctx.user_data["add_photo_prompt_message_id"] = update.callback_query.message.message_id
    else:
        prompt = await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)
        ctx.user_data["add_photo_prompt_message_id"] = prompt.message_id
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
        await _answer_query(update.callback_query)
        await _safe_edit(
            update.callback_query, text, parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )
    else:
        await update.message.reply_text(
            text, parse_mode="Markdown", reply_markup=back_keyboard(),
        )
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
                vis_bytes = await asyncio.to_thread(prepare_for_vision, photo_bytes)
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
        queue.append((photo_bytes, data))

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
    ctx.user_data["label_photo_indices"] = data.get("label_photo_indices") or []

    # Без цього ID/кількість не показувались на екрані підтвердження для
    # жодного лоту в пакеті, крім гілки "вже є в базі" нижче — той самий
    # захват, що робить analyze_now_callback у звичайному /add.
    if data.get("id"):
        ctx.user_data["detected_id"] = data["id"]
        ctx.user_data["detected_id_source"] = "photo"
    if data.get("quantity"):
        ctx.user_data["detected_quantity"] = data["quantity"]
        ctx.user_data["detected_quantity_source"] = data.get("quantity_source")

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
    rows = [
        [InlineKeyboardButton(
            f"🔍 Аналізувати ({n} фото)",
            callback_data="analyze_now",
        )],
    ]
    rows.append([InlineKeyboardButton(
        "📸 Додати ще фото (+крупний план маркування)",
        callback_data="analyze_more",
    )])
    rows.append([InlineKeyboardButton("◀️ Меню", callback_data="menu_back")])
    return InlineKeyboardMarkup(rows)


async def _update_add_photo_prompt(update: Update, ctx: ContextTypes.DEFAULT_TYPE, n: int) -> None:
    """Показує лічильник фото в одному повідомленні, оновлюючи кнопку аналізу."""
    text = (
        f"📸 *Фото прийнято: {n}.*\n"
        + (f"🔎 Для аналізу буде створено {(n + 3) // 4} колажів по 4 фото.\n\n" if n > 6 else "\n")
        + "Надішли ще фото _(крупний план маркування — IS/ET, J, KBA)_ "
        "або натисни *Аналізувати* нижче.\n\n"
        "💡 _Дрібний текст краще видно, якщо надіслати фото як файл (Document)_"
    )
    message_id = ctx.user_data.get("add_photo_prompt_message_id")
    if message_id:
        try:
            await ctx.bot.edit_message_text(
                chat_id=update.effective_chat.id,
                message_id=message_id,
                text=text,
                parse_mode="Markdown",
                reply_markup=analyze_keyboard(n),
            )
            return
        except TgBadRequest as e:
            if "message is not modified" in str(e).lower():
                return
            logger.warning("Не вдалось оновити єдине повідомлення лічильника фото: %s", e)
            return
        except Exception as e:
            logger.warning("Не вдалось оновити єдине повідомлення лічильника фото: %s", e)
            return

    msg = await update.effective_message.reply_text(
        text, parse_mode="Markdown", reply_markup=analyze_keyboard(n),
    )
    ctx.user_data["add_photo_prompt_message_id"] = msg.message_id


async def _animate_vision_status(bot, chat_id: int, message_id: int, photo_count: int) -> None:
    """Оновлює індикатор очікування, поки модель аналізує фото."""
    loop = asyncio.get_running_loop()
    started = loop.time()
    dots = (".", "..", "...")
    frame = 0
    while True:
        await asyncio.sleep(1.2)
        elapsed = int(loop.time() - started)
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=f"🔍 Аналізую {photo_count} фото{dots[frame % len(dots)]}\n⏱ {elapsed} с",
            )
        except TgBadRequest as e:
            if "message is not modified" not in str(e).lower():
                logger.debug("Не удалось обновить индикатор анализа: %s", e)
        except Exception as e:
            logger.debug("Не удалось обновить индикатор анализа: %s", e)
        frame += 1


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


async def _warn_photo_limit(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Одне попередження на лот, коли фото більше, ніж MAX_VISION_PHOTOS (раніше зайві мовчки ігнорувались)."""
    if ctx.user_data.get("_photo_limit_warned"):
        return
    ctx.user_data["_photo_limit_warned"] = True
    try:
        await update.effective_message.reply_text(
            f"⚠️ Максимум {MAX_VISION_PHOTOS} фото на лот — зайві пропускаю. "
            "Натисни *Аналізувати* або прибери непотрібні.",
            parse_mode="Markdown",
        )
    except Exception as e:
        logger.warning("Не вдалося показати попередження про ліміт фото: %s", e)


async def add_got_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Отримуємо перше фото — зберігаємо і питаємо чи є ще."""
    if not _is_allowed(update):
        return ConversationHandler.END

    photo_bytes = await _extract_photo_bytes(update)
    if photo_bytes is None:
        await update.message.reply_text("❌ Не вдалось прочитати фото. Спробуй ще раз.")
        return ADD_PHOTO

    vis_bytes = await asyncio.to_thread(prepare_for_vision, photo_bytes)
    lock = ctx.user_data.setdefault("_add_photo_lock", asyncio.Lock())
    async with lock:
        # Media-group photos can arrive in quick succession. Serialize state
        # updates so all of them edit the same prompt instead of sending copies.
        raw: list[bytes] = ctx.user_data.setdefault("photos_bytes", [])
        if len(raw) < MAX_VISION_PHOTOS:
            raw.append(photo_bytes)
            if len(raw) == 1:
                ctx.user_data["photo_bytes"] = photo_bytes
            ctx.user_data.setdefault("photos_vision", []).append(vis_bytes)
        else:
            await _warn_photo_limit(update, ctx)
        await _update_add_photo_prompt(update, ctx, len(raw))
    return ADD_PHOTO_WAIT


async def add_more_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Отримуємо 2-е й наступні фото (до MAX_VISION_PHOTOS)."""
    if not _is_allowed(update):
        return ConversationHandler.END

    photo_bytes = await _extract_photo_bytes(update)
    if photo_bytes is None:
        await update.message.reply_text("❌ Не вдалось прочитати фото. Спробуй ще раз.")
        return ADD_PHOTO_WAIT

    vis_bytes = await asyncio.to_thread(prepare_for_vision, photo_bytes)
    lock = ctx.user_data.setdefault("_add_photo_lock", asyncio.Lock())
    async with lock:
        raw: list[bytes] = ctx.user_data.setdefault("photos_bytes", [])
        if len(raw) < MAX_VISION_PHOTOS:
            raw.append(photo_bytes)
            ctx.user_data.setdefault("photos_vision", []).append(vis_bytes)
        else:
            await _warn_photo_limit(update, ctx)
        await _update_add_photo_prompt(update, ctx, len(raw))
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
    await query.edit_message_text(f"🔍 Аналізую {n} фото...\n⏱ 0 с")
    animation = asyncio.create_task(
        _animate_vision_status(
            query.message.get_bot(), query.message.chat_id,
            query.message.message_id, n,
        )
    )
    try:
        data = await analyze_tire_photo(vision_photos)
    finally:
        animation.cancel()
        try:
            await animation
        except asyncio.CancelledError:
            pass

    if not data:
        await query.edit_message_text(
            "😕 Не вдалося розпізнати фото. Можна додати фото або повторити аналіз:",
            reply_markup=analyze_keyboard(n),
        )
        return ADD_PHOTO_WAIT

    ctx.user_data["label_photo_indices"] = data.get("label_photo_indices") or []

    await query.edit_message_text("✅ Аналіз фото завершено.")

    # ── ID картки та кількість з етикетки — не залежать від типу товару,
    #    тож ловимо їх завжди, до будь-якого розгалуження ────────────────────
    if data.get("id") and not ctx.user_data.get("detected_id"):
        ctx.user_data["detected_id"] = data["id"]
        ctx.user_data["detected_id_source"] = "photo"
    if data.get("quantity") and not ctx.user_data.get("detected_quantity"):
        ctx.user_data["detected_quantity"] = data["quantity"]
        ctx.user_data["detected_quantity_source"] = data.get("quantity_source")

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
            label_photo = 1 in set(ctx.user_data.get("label_photo_indices") or [])
            if photo_bytes and not label_photo:
                idx = photos_gallery_count(tire_id) + 1
                asyncio.create_task(
                    _upload_gallery_ka_background(
                        query.message.get_bot(), query.message.chat_id, tire_id, photo_bytes, idx
                    )
                )
        except Exception as e:
            logger.error(f"idmatch_update error: {e}", exc_info=True)
            await query.message.reply_text(
                "❌ Помилка оновлення запису.", reply_markup=main_menu_keyboard(),
            )
            ctx.user_data.clear()
            return ConversationHandler.END

        fields_txt = ", ".join(updates.keys()) if updates else "(нових даних не було)"
        photo_note = "🧾 Фото етикетки не зберігав." if label_photo else "📸 Фото додано в галерею."
        await query.message.reply_text(
            f"✅ Запис *#{tire_id}* оновлено.\n"
            f"Оновлені поля: {fields_txt}\n"
            f"{photo_note}",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard(),
        )
        ctx.user_data.clear()
        return ConversationHandler.END

    return ADD_ID_MATCH


async def _apply_known_model_season(vision: dict) -> dict:
    """Підхоплює сезон, який користувач раніше підтвердив для тієї самої моделі."""
    if not vision or (
        vision.get("saison")
        and vision.get("saison_confidence") == "high"
        and vision.get("saison_evidence")
    ):
        return vision
    brand, model = vision.get("marke"), vision.get("modell")
    if not brand or not model:
        return vision
    try:
        known_season = await asyncio.to_thread(get_known_model_season, brand, model)
    except Exception as exc:
        logger.warning("season memory lookup failed: %s", exc)
        return vision
    if known_season:
        vision = dict(vision)
        vision["saison"] = known_season
        vision["saison_confidence"] = "medium"
        vision["saison_evidence"] = "Сезон раніше підтверджено для цієї моделі."
    return vision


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
        await _safe_md(msg.reply_text,
            f"🔩 *Знайдено диск:*\n\n{_meta_lines(ctx)}{summary}\n\n_Що робимо?_",
            reply_markup=keyboard,
        )
        return ADD_CONFIRM

    if _type == "komplett":
        ctx.user_data["vision"] = await _apply_known_model_season(data.get("reifen") or {})
        ctx.user_data["felge"]  = data.get("felge")  or {}
        summary  = format_komplett_summary(data)
        keyboard = confirm_keyboard(extra_row=season_choice_row(ctx.user_data["vision"]))
        await _safe_md(msg.reply_text,
            f"🔄 *Знайдено комплект:*\n\n{_meta_lines(ctx)}{summary}\n\n_Дані вірні?_",
            reply_markup=keyboard,
        )
        return ADD_CONFIRM

    vision = await _apply_known_model_season(data)
    ctx.user_data["vision"] = vision
    summary  = format_tire_summary(vision)
    keyboard = confirm_keyboard(extra_row=season_choice_row(vision))
    await _safe_md(msg.reply_text,
        f"Знайдено:\n\n{_meta_lines(ctx)}{summary}\n\n_Дані вірні?_",
        reply_markup=keyboard,
    )
    return ADD_CONFIRM


async def set_season_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Застосовує вибір користувача поверх необов'язкової AI-підказки."""
    query = update.callback_query
    await query.answer()
    if not _is_allowed(update):
        return ConversationHandler.END

    value = query.data.removeprefix("season_set_")
    if value not in {"Sommer", "Winter", "Ganzjahres"}:
        return ADD_CONFIRM
    vision = ctx.user_data.setdefault("vision", {})
    vision["saison"] = value
    await _show_summary_with_confirm(query, ctx)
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


async def _start_add_valuation(source, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    """Оцінює лот після того, як його кількість уже підтверджено."""
    item_type = ctx.user_data.get("item_type", "reifen")
    label = "диска" if item_type == "felge" else "товару"
    if hasattr(source, "answer") and hasattr(source, "message"):
        await source.edit_message_text("⏳ Рахую оцінку для підтвердженої кількості...")
        msg = source.message
    else:
        msg = source
        await msg.reply_text("⏳ Рахую оцінку для підтвердженої кількості...")

    item = _build_valuation_item(ctx)
    quick, valuation, ai_timed_out, retry_id = await _collect_valuation_results(item, msg)
    vs = valuation.get("valuation_summary") if valuation else None
    ctx.user_data["market_band"] = band_from_valuation(valuation) or quick

    if vs and vs.get("estimated_target_price_eur") is not None:
        target = vs["estimated_target_price_eur"]
        vmin, vmax = vs.get("estimated_min_price_eur"), vs.get("estimated_max_price_eur")
        target_str = str(int(target)) if float(target).is_integer() else str(target)
        ctx.user_data["suggested_price"] = target_str
        range_line = f"\n_Діапазон: {vmin}–{vmax}€_" if vmin is not None and vmax is not None else ""
        urls = market_search_urls(item)
        await msg.reply_text(
            f"💰 *Автооцінка {label} ({item['quantity']} шт.): {target_str}€*{range_line}\n"
            f"_Gemini · comps з таблиці + ринок KA/eBay_\n"
            f"[KA пошук]({urls['kleinanzeigen']}) · [eBay sold]({urls['ebay']})\n\n"
            f"Ціна за весь лот. Прийняти або введи свою ціну (тільки число, наприклад `140`):",
            parse_mode="Markdown", disable_web_page_preview=True,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(f"✅ Прийняти {target_str}€", callback_data="price_accept")],
                [InlineKeyboardButton("❌ Скасувати", callback_data="menu_back")],
            ]),
        )
    else:
        if retry_id:
            ctx.user_data["awaiting_valuation_retry_price"] = True
        qb = ctx.user_data.get("market_band") or quick
        if qb.get("estimated_target_price_eur") is not None:
            t = int(qb["estimated_target_price_eur"])
            ctx.user_data["suggested_price"] = str(t)
            await msg.reply_text(
                f"💶 {'Gemini не відповів вчасно' if ai_timed_out else 'Gemini недоступний'}. "
                f"Швидкий орієнтир для {item['quantity']} шт.: *{t}€* "
                f"({qb.get('estimated_min_price_eur')}–{qb.get('estimated_max_price_eur')}€).\n"
                "_Ціна за весь лот._ Прийняти або введи свою ціну:",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(f"✅ Прийняти {t}€", callback_data="price_accept")],
                    *([[InlineKeyboardButton("🔁 Повторити AI пізніше", callback_data=f"valuation_retry_{retry_id}")]] if retry_id else []),
                    [InlineKeyboardButton("❌ Скасувати", callback_data="menu_back")],
                ]),
            )
        else:
            await msg.reply_text(
                f"💶 {'AI не відповів вчасно. ' if ai_timed_out else ''}Автооцінка недоступна. "
                f"Введи загальну ціну {label} для {item['quantity']} шт. "
                "(тільки число, наприклад: `140`)",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([
                    *([[InlineKeyboardButton("🔁 Повторити AI пізніше", callback_data=f"valuation_retry_{retry_id}")]] if retry_id else []),
                    [InlineKeyboardButton("❌ Скасувати", callback_data="menu_back")],
                ]),
            )
    return ADD_PRICE


async def add_confirm_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    item_type = ctx.user_data.get("item_type", "reifen")

    # ── Retry: надіслати інше фото ─────────────────────────────────────────────
    if query.data == "confirm_retry":
        ctx.user_data.pop("item_type",        None)
        ctx.user_data.pop("felge",            None)
        ctx.user_data.pop("photos_bytes",     None)
        ctx.user_data.pop("photos_vision",    None)
        ctx.user_data.pop("_photo_limit_warned", None)
        ctx.user_data.pop("photo_bytes",      None)
        ctx.user_data.pop("detected_id",      None)
        ctx.user_data.pop("detected_id_source", None)
        ctx.user_data.pop("detected_quantity", None)
        ctx.user_data.pop("detected_quantity_source", None)
        ctx.user_data.pop("label_photo_indices", None)
        ctx.user_data.pop("id_collision_ack", None)
        ctx.user_data.pop("id_match_ack",     None)
        ctx.user_data.pop("_pending_vision_data", None)
        ctx.user_data["add_photo_prompt_message_id"] = query.message.message_id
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

        ctx.user_data["awaiting_valuation_quantity"] = True
        return await _ask_set_count(query.message, ctx)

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

    if field == "profil_mm":
        if not re.fullmatch(r"[1-9]\d*", value):
            await update.message.reply_text(
                "Введи одне натуральне ціле число в мм, наприклад `6` — без діапазону.",
                parse_mode="Markdown",
            )
            return ADD_EDIT_VALUE

    if field == "__id__":
        raw = value.strip().lstrip("#")
        if not raw.isdigit():
            await update.message.reply_text(
                "Введи тільки цифри, наприклад: `1042`",
                parse_mode="Markdown",
            )
            return ADD_EDIT_VALUE
        ctx.user_data["detected_id"] = raw.zfill(4)
        ctx.user_data["detected_id_source"] = "manual"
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
        ctx.user_data["detected_id_source"] = "manual"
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

    tire_data = ctx.user_data.get("vision", {})
    keyboard = confirm_keyboard(
        "✅ Вірно", save_data="confirm_ok",
        extra_row=season_choice_row(tire_data) if item_type in ("reifen", "komplett") else None,
    )
    text = f"Оновлено:\n\n{_meta_lines(ctx)}{summary}\n\n_Дані вірні?_"
    if hasattr(source, "edit_message_text"):
        await _safe_edit(source, text, parse_mode="Markdown", reply_markup=keyboard)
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
    set_count = ctx.user_data.get("pending_set_count") or ctx.user_data.get("detected_quantity") or "4"
    return await _save_after_price(update, ctx, str(set_count))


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
    set_count = ctx.user_data.get("pending_set_count") or ctx.user_data.get("detected_quantity") or "4"
    return await _save_after_price(query, ctx, str(set_count))


async def _save_after_price(source, ctx: ContextTypes.DEFAULT_TYPE, set_count: str) -> int:
    """Після оцінки кількість уже підтверджена, одразу переходимо до збереження."""
    ctx.user_data["pending_set_count"] = set_count
    dup = await _check_duplicates_and_prompt(source, ctx)
    if dup is not None:
        return dup
    if hasattr(source, "callback_query") and source.callback_query:
        msg = source.callback_query.message
    elif hasattr(source, "message") and not hasattr(source, "reply_text"):
        msg = source.message
    else:
        msg = source
    await msg.reply_text("⏳ Зберігаю в базу...")
    return await _save_tire(source, ctx, set_count)


async def add_set_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    if query.data == "set_CUSTOM":
        await query.edit_message_text("Введи кількість предметів у лоті (ціле число):")
        return ADD_SET

    set_count = query.data.replace("set_", "")
    if ctx.user_data.pop("awaiting_valuation_quantity", False):
        if not set_count.isdigit() or int(set_count) < 1:
            await query.message.reply_text("Введи натуральне число кількості.")
            return ADD_SET
        ctx.user_data["detected_quantity"] = str(int(set_count))
        ctx.user_data["detected_quantity_source"] = "manual"
        ctx.user_data["pending_set_count"] = str(int(set_count))
        return await _start_add_valuation(query, ctx)
    ctx.user_data["pending_set_count"] = set_count
    dup = await _check_duplicates_and_prompt(query, ctx)
    if dup is not None:
        return dup
    await query.edit_message_text("⏳ Зберігаю в базу...")
    return await _save_tire(query, ctx, set_count)


async def add_set_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END
    set_count = update.message.text.strip()
    if ctx.user_data.get("awaiting_valuation_quantity"):
        if not set_count.isdigit() or int(set_count) < 1:
            await update.message.reply_text("Введи натуральне число кількості.")
            return ADD_SET
        ctx.user_data.pop("awaiting_valuation_quantity", None)
        set_count = str(int(set_count))
        ctx.user_data["detected_quantity"] = set_count
        ctx.user_data["detected_quantity_source"] = "manual"
        ctx.user_data["pending_set_count"] = set_count
        return await _start_add_valuation(update.message, ctx)
    ctx.user_data["pending_set_count"] = set_count
    dup = await _check_duplicates_and_prompt(update, ctx)
    if dup is not None:
        return dup
    await update.message.reply_text("⏳ Зберігаю в базу...")
    return await _save_tire(update, ctx, set_count)


# ── Попередження про дублікати ("сірий статус") ──────────────────────────────
# Перед фактичним збереженням перевіряємо, чи вже є на складі НЕ продані лоти
# з тим самим брендом + повним розміром. Якщо так — питаємо користувача, чи
# зробити НОВИЙ лот "сірим" (резерв, не рекламується окремо), щоб не плодити
# однакові оголошення на площадках. Автоматично статус НІКОЛИ не змінюємо —
# тільки за явним підтвердженням.

def _dup_check_params(ctx: ContextTypes.DEFAULT_TYPE) -> tuple[str, str, str]:
    """Повертає (lookup_item_type, marke, size_full) для перевірки дублікатів."""
    item_type = ctx.user_data.get("item_type", "reifen")
    if item_type == "felge":
        felge = ctx.user_data.get("felge", {}) or {}
        marke = felge.get("modell") or ""
        size_full = join_felgen_grosse(felge.get("grosse") or "", felge.get("zoll") or "")
        return "felge", marke, size_full
    # reifen і komplett — перевіряємо по шинній частині (спільний ID для komplett)
    vision = ctx.user_data.get("vision", {}) or {}
    marke = vision.get("marke") or ""
    size_full = f"{vision.get('grosse') or ''}{vision.get('felgentyp') or ''}"
    return "reifen", marke, size_full


async def _check_duplicates_and_prompt(source, ctx: ContextTypes.DEFAULT_TYPE) -> Optional[int]:
    """
    Якщо знайдено збіг — показує клавіатуру підтвердження і повертає
    ADD_GRAY_CONFIRM (щоб conversation-handler зупинився на цьому кроці).
    Якщо збігів нема — повертає None (виклик має продовжити збереження сам).
    """
    lookup_type, marke, size_full = _dup_check_params(ctx)
    matches = find_size_brand_matches(lookup_type, marke, size_full)
    if not matches:
        return None

    # Зберігаємо посилання на перший (найкраще ранжований) збіг, щоб новий
    # сірий/дублікатний лот мав зв'язок із вихідним ID у колонці коментаря.
    duplicate_of_id = str(matches[0].get("id") or "").strip()
    if duplicate_of_id:
        ctx.user_data["duplicate_of_id"] = duplicate_of_id

    lines = [f"⚠️ *Знайшов схожі лоти* ({md_escape(marke)} {md_escape(size_full)}):\n"]
    for m in matches:
        st = m.get("status") or ""
        if st == "lager":
            icon, label = "🟢", "доступно"
        elif st == "grau":
            icon, label = "🩶", "сірий"
        else:
            icon, label = "⚪️", "без статусу"
        lines.append(f"{icon} #{md_escape(m['id'])} — {label}")
    if duplicate_of_id:
        lines.append(f"\nУ коментарі нового лота буде ID дубліката: *{md_escape(duplicate_of_id)}*.")
    lines.append("\n_Зробити НОВИЙ лот сірим (резерв, не рекламувати окремо)?_")

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("🩶 Так, зробити сірим", callback_data="gray_yes"),
        InlineKeyboardButton("⚪️ Ні, без статусу",   callback_data="gray_no"),
    ]])
    text = "\n".join(lines)
    if hasattr(source, "edit_message_text"):
        await source.edit_message_text(text, parse_mode="Markdown", reply_markup=keyboard)
    elif hasattr(source, "callback_query") and source.callback_query:
        await source.callback_query.edit_message_text(text, parse_mode="Markdown", reply_markup=keyboard)
    else:
        await source.message.reply_text(text, parse_mode="Markdown", reply_markup=keyboard)
    return ADD_GRAY_CONFIRM


async def add_gray_confirm_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    if not _is_allowed(update):
        return ConversationHandler.END

    set_count = ctx.user_data.pop("pending_set_count", None)
    if not set_count:
        await query.edit_message_text("❌ Сесія застаріла, почни додавання заново.")
        return ConversationHandler.END

    force_status = "grau" if query.data == "gray_yes" else None
    await query.edit_message_text("⏳ Зберігаю в базу...")
    return await _save_tire(query, ctx, set_count, force_status=force_status)


# ── _save_tire ────────────────────────────────────────────────────────────────
# Логіка збереження:
#   felge    → тільки в «Диски» (add_felgen), Tires НЕ чіпаємо
#   komplett → шина в Tires (add_tire), диск в «Диски» (add_felgen), той самий ID
#   reifen   → тільки в Tires (add_tire)

def _product_photos_without_labels(ctx: ContextTypes.DEFAULT_TYPE, photos: list[bytes]) -> tuple[list[bytes], int]:
    """Етикетки потрібні для OCR, але не потрапляють у товарну галерею."""
    label_indices = set()
    for value in ctx.user_data.get("label_photo_indices") or []:
        try:
            label_indices.add(int(value))
        except (TypeError, ValueError):
            continue
    kept = [photo for index, photo in enumerate(photos, start=1) if index not in label_indices]
    return kept, len(photos) - len(kept)


def _persist_lot_photos(
    tire_id: str,
    photos: list[bytes],
    *,
    replace: bool = False,
) -> dict:
    """
    Зберігає фото лота в Cloudinary + Photos sheet.

    ≤2 фото: перше → quick, усі → gallery (KA-ready).
    ≥3 фото: лише gallery (без quick).

    replace=True: спочатку зносить старі файли в Cloudinary і рядки Photos.
    """
    tid = str(tire_id).strip().zfill(4)
    raw = [p for p in (photos or []) if p]
    if not raw:
        return {"quick": False, "gallery": 0, "replaced": False}

    if replace:
        try:
            delete_all_photos(tid)
        except Exception as e:
            logger.warning("delete_all_photos %s: %s", tid, e)
        try:
            clear_photos_for_tire(tid)
        except Exception as e:
            logger.warning("clear_photos_for_tire %s: %s", tid, e)

    from concurrent.futures import ThreadPoolExecutor

    keep_quick = len(raw) <= 2

    def _job_quick():
        q = prepare_for_cloudinary(raw[0])
        url, _ = upload_quick_photo(q, tid)
        return ("quick", 0, url)

    def _job_gallery(i: int, photo_b: bytes):
        jpeg = prepare_for_kleinanzeigen(photo_b)
        url, _ = upload_gallery_photo(jpeg, tid, i)
        return ("gallery", i, url)

    # Підготовка JPEG + завантаження в Cloudinary — паралельно.
    # Порядок результатів = порядок submit (quick, потім gallery 1..N).
    results: list[tuple] = []
    failed = 0
    with ThreadPoolExecutor(max_workers=min(4, len(raw) + 1)) as pool:
        futures = []
        if keep_quick:
            futures.append(("quick", 0, pool.submit(_job_quick)))
        for i, photo_b in enumerate(raw, start=1):
            futures.append(("gallery", i, pool.submit(_job_gallery, i, photo_b)))
        for kind, idx, fut in futures:
            try:
                results.append(fut.result())
            except Exception as e:
                failed += 1
                logger.error("upload %s %s #%s: %s", tid, kind, idx, e, exc_info=True)

    # Один запис у Photos замість N окремих.
    items = [
        (tid, kind, url, idx, kind == "gallery")
        for kind, idx, url in results
    ]
    sheet_failed = 0
    if items:
        written = add_photos_batch(items)
        if written != len(items):
            logger.warning("add_photos_batch записав %s з %s — пишу по одному", written, len(items))
            for t, kind, url, idx, ka in items:
                if not add_photo(t, kind, url, index=idx, ka_ready=ka):
                    sheet_failed += 1
        if sheet_failed:
            logger.error("_persist_lot_photos %s: у Photos НЕ записано %s з %s рядків", tid, sheet_failed, len(items))

    gallery_n = sum(1 for kind, _, _ in results if kind == "gallery")
    quick_ok = any(kind == "quick" for kind, _, _ in results)
    if failed:
        logger.warning("_persist_lot_photos %s: не завантажено %s фото", tid, failed)
    return {"quick": quick_ok, "gallery": gallery_n, "replaced": replace, "failed": failed, "sheet_failed": sheet_failed}


async def _save_tire(source, ctx: ContextTypes.DEFAULT_TYPE, set_count: str, force_status: str | None = None) -> int:
    # Знімаємо pending одразу — повторний gray_/set_ клік після помилки
    # не повинен знову викликати збереження з тим самим set_count
    # (лог 2026-09-26: два Added tire 0140 через NameError на `band`).
    ctx.user_data.pop("pending_set_count", None)

    item_type = ctx.user_data.get("item_type", "reifen")
    price     = ctx.user_data["price"]
    # Усі оригінали з прийому (до MAX_VISION_PHOTOS); fallback на перше photo_bytes
    intake_photos: list[bytes] = list(ctx.user_data.get("photos_bytes") or [])
    if not intake_photos and ctx.user_data.get("photo_bytes"):
        intake_photos = [ctx.user_data["photo_bytes"]]
    intake_photos, skipped_label_photos = _product_photos_without_labels(ctx, intake_photos)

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
    duplicate_id = str(ctx.user_data.get("duplicate_of_id") or "").strip()
    duplicate_comment = f"Дублікат до #{duplicate_id}" if duplicate_id else ""

    # ── Тільки диск → зберігаємо виключно в «Диски» ──────────────────────────
    if item_type == "felge":
        felge = ctx.user_data.get("felge", {})

        felgen_data = {
            "felgen_marke":  felge.get("modell")  or "Felge",
            "felgen_modell": felge.get("pcd")     or "",
            "felgen_grosse": join_felgen_grosse(felge.get("grosse") or "", felge.get("zoll") or ""),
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
        photo_stats = await asyncio.to_thread(_persist_lot_photos, tire_id, intake_photos)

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
        saved_id = add_tire(
            vision, price, set_count, tire_id=tire_id, comment=duplicate_comment,
        )

        # 2) Диск → «Диски» з тим самим ID
        felgen_data = {
            "felgen_marke":  felge.get("modell")  or "",
            "felgen_modell": felge.get("pcd")     or "",
            "felgen_grosse": join_felgen_grosse(felge.get("grosse") or "", felge.get("zoll") or ""),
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

        photo_stats = await asyncio.to_thread(_persist_lot_photos, saved_id, intake_photos)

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

        saved_id = add_tire(
            vision, price, set_count, tire_id=tire_id, comment=duplicate_comment,
        )
        photo_stats = await asyncio.to_thread(_persist_lot_photos, saved_id, intake_photos)

        description = (
            f"{vision.get('marke', '')} {vision.get('modell', '')} {vision.get('grosse', '')}"
        ).strip()
        type_emoji = "🏎"

    # Зберігаємо сезон моделі лише після підтвердження картки та успішного запису лота.
    learned_tire = ctx.user_data.get("vision", {}) or {}
    if item_type in ("reifen", "komplett") and learned_tire.get("marke") and learned_tire.get("modell") and learned_tire.get("saison"):
        try:
            await asyncio.to_thread(
                record_model_season,
                learned_tire["marke"], learned_tire["modell"], learned_tire["saison"],
            )
        except Exception as exc:
            logger.warning("Не вдалося запам'ятати сезон моделі: %s", exc)

    if force_status:
        set_status(saved_id, force_status)

    # Markt_* у таблицю під час оцінки/збереження більше не пишемо

    is_last_in_batch = not ctx.user_data.get("batch_queue")
    status_note = "\n🩶 Статус: *сірий* (резерв, не рекламувати окремо)" if force_status else ""
    price_note = ""
    # market_band кладеться в confirm_ok (оцінка); раніше тут був undefined `band`
    # → NameError ПІСЛЯ запису в Sheets → юзер тиснув ще раз → дубль рядка (див. #0140).
    band = ctx.user_data.get("market_band") or {}
    if band.get("estimated_target_price_eur") is not None:
        try:
            p = float(str(price).replace(",", "."))
            lo = float(band["estimated_min_price_eur"])
            hi = float(band["estimated_max_price_eur"])
            if p < lo:
                price_note = f"\n⚠️ Ціна *нижче* ринку ({int(lo)}–{int(hi)}€)"
            elif p > hi:
                price_note = f"\n⚠️ Ціна *вище* ринку ({int(lo)}–{int(hi)}€)"
        except (TypeError, ValueError):
            pass

    g_n = photo_stats.get("gallery", 0)
    if photo_stats.get("quick"):
        photo_line = f"📸 Quick + {g_n} у галереї (KA)"
    else:
        photo_line = f"📸 {g_n} фото в галереї (KA)" if g_n else "📸 Без фото"
    if photo_stats.get("sheet_failed"):
        photo_line += (
            f"\n⚠️ Фото завантажено, але в таблицю Photos НЕ записано "
            f"({photo_stats['sheet_failed']}). Відновити: відкрий «Інфо» (синхронізація з Cloudinary)"
        )
    if photo_stats.get("failed"):
        photo_line += f"\n⚠️ Не завантажено фото: {photo_stats['failed']}"
    if skipped_label_photos:
        photo_line += f"\n🧾 Фото етикетки не збережено: {skipped_label_photos}"

    await bot.send_message(
        chat_id=chat_id,
        text=(
            f"✅ *Товар #{saved_id} додано!*\n\n"
            f"{type_emoji} {description}\n"
            f"🔹 Ціна: {price}€ | {set_count}x\n"
            f"{photo_line}"
            f"{status_note}{price_note}\n\n"
            f"_Статус порожній — постав «Доступно» лише коли викладеш оголошення._\n"
            f"Перезняти галерею: /addphoto {saved_id}"
        ),
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard() if is_last_in_batch else None,
    )
    return await _advance_batch_or_finish(bot, chat_id, ctx)

# ── /addphoto CONVERSATION ────────────────────────────────────────────────────

@auth
async def addphoto_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    # Новий вхід у розмову — скидаємо залишки попередньої (мережевий збій / ID edit)
    ctx.user_data.clear()
    text = (
        "Введи ID товару (наприклад: `0021`)\n\n"
        "_Після /done старі фото цього лота заміняться новими._\n"
        "_/cancel — повернутись у меню_"
    )
    args = ctx.args

    if update.callback_query:
        await _answer_query(update.callback_query)
        await _safe_edit(
            update.callback_query, text, parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )
        return GALLERY_ID

    if args:
        return await _gallery_start(update, ctx, args[0])

    await update.message.reply_text(
        text, parse_mode="Markdown", reply_markup=back_keyboard(),
    )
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
    ctx.user_data["gallery_id"]     = tire_id
    ctx.user_data["gallery_photos"] = []  # bytes; запис лише на /done (заміна старих)
    ctx.user_data["_gallery_photo_lock"] = asyncio.Lock()

    warn = (
        f"_(зараз є {existing} фото — після /done їх замінять нові)_\n\n"
        if existing else
        "_(після /done збережу в галерею; ≤2 фото також як quick)_\n\n"
    )
    prompt = await update.message.reply_text(
        f"📸 *ID {tire_id} · фото: 0*\n"
        f"Надсилай фото. Коли все — натисни «Завершити» або /done.\n\n"
        f"{warn.strip()}",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Завершити", callback_data="done_gallery"),
        ]]),
    )
    ctx.user_data["gallery_progress_message_id"] = prompt.message_id
    return GALLERY_WAIT


async def _upload_gallery_ka_background(bot, chat_id: int, tire_id: str, photo_bytes: bytes, idx: int) -> str | None:
    """Локальний 4:3 JPEG, потім один простий upload — без Cloudinary-трансформацій."""
    try:
        jpeg = await asyncio.to_thread(prepare_for_kleinanzeigen, photo_bytes)
        url, _ = await asyncio.to_thread(upload_gallery_photo, jpeg, tire_id, idx)
        add_photo(tire_id, "gallery", url, index=idx, ka_ready=True)
        await bot.send_message(
            chat_id=chat_id,
            text=f"✅ Фото {idx} готове для Kleinanzeigen (1600×1200, 4:3).",
        )
        return url
    except Exception as e:
        logger.error(f"KA background upload {tire_id} #{idx}: {e}", exc_info=True)
        try:
            await bot.send_message(chat_id=chat_id, text=f"⚠️ Фото {idx} не вдалось підготувати: {e}")
        except Exception:
            pass
        return None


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
    lock = ctx.user_data.setdefault("_gallery_photo_lock", asyncio.Lock())
    async with lock:
        photos: list[bytes] = ctx.user_data.setdefault("gallery_photos", [])
        photos.append(photo_bytes)
        n = len(photos)
        progress_id = ctx.user_data.get("gallery_progress_message_id")
        if progress_id:
            try:
                await ctx.bot.edit_message_text(
                    chat_id=update.effective_chat.id,
                    message_id=progress_id,
                    text=(
                        f"📸 *ID {tire_id} · фото: {n}*\n"
                        "Надсилай ще або натисни «Завершити» (/done).\n"
                        "_Після завершення заміню старі фото._"
                    ),
                    parse_mode="Markdown",
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton("✅ Завершити", callback_data="done_gallery"),
                    ]]),
                )
            except TgBadRequest as exc:
                if "message is not modified" not in str(exc).lower():
                    logger.warning("Не вдалось оновити лічильник галереї: %s", exc)
            except Exception as exc:
                logger.warning("Не вдалось оновити лічильник галереї: %s", exc)
    return GALLERY_WAIT


async def gallery_done(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> int:
    if not _is_allowed(update):
        return ConversationHandler.END

    if update.callback_query:
        await update.callback_query.answer()
        reply_func = update.callback_query.message.reply_text
    else:
        reply_func = update.message.reply_text

    tire_id = ctx.user_data.get("gallery_id")
    photos: list[bytes] = list(ctx.user_data.get("gallery_photos") or [])

    if not tire_id or not photos:
        await reply_func("Жодного фото не надіслано.", reply_markup=main_menu_keyboard())
        ctx.user_data.clear()
        return ConversationHandler.END

    await reply_func(f"⏳ Зберігаю {len(photos)} фото (старі видаляю)…")
    stats = await asyncio.to_thread(
        _persist_lot_photos, tire_id, photos, replace=True,
    )
    q = " + quick" if stats.get("quick") else ""
    await reply_func(
        f"✅ *Галерея #{tire_id} оновлена*\n"
        f"{stats.get('gallery', 0)} фото{q}\n\n"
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
        await _answer_query(update.callback_query)
        await _safe_edit(
            update.callback_query, text, parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )
        return IMPORT_ID

    if args:
        return await _import_got_id(update, ctx, args[0])

    await update.message.reply_text(
        text, parse_mode="Markdown", reply_markup=back_keyboard(),
    )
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
    idx = ctx.user_data["import_gallery_idx"] + len(ctx.user_data["import_new_urls"])
    ctx.user_data["import_new_urls"].append(f"pending:{idx}")
    await msg.reply_text(
        f"⏳ Фото {idx} прийнято, готую для Kleinanzeigen у фоні…",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Завершити", callback_data="done_import")]]),
    )
    asyncio.create_task(
        _upload_gallery_ka_background(msg.get_bot(), msg.chat_id, tire_id, photo_bytes, idx)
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
        await _answer_query(update.callback_query)
        await _safe_edit(
            update.callback_query, text, parse_mode="Markdown",
            reply_markup=back_keyboard(),
        )
    else:
        await update.message.reply_text(
            text, parse_mode="Markdown", reply_markup=back_keyboard(),
        )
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
    result = await asyncio.to_thread(process_photo_bytes, photo_bytes)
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
            f"🔹 *{md_escape(str(t.get('id', '?')))}* — {md_escape(str(t.get('marke', '')))} {md_escape(str(t.get('modell', '')))} "
            f"{md_escape(join_grosse(str(t.get('grosse', '')), str(t.get('felgentyp', ''))))} | {md_escape(str(t.get('preis', '')))} | {md_escape(str(t.get('status', '')))}"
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
            f"⚙️ Обробляю {len(urls)} фото для ID {tire_id}...\n_(crop 4:3 → 1600×1200, локально)_",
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

async def ka_json_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    """Кидає JSON текстом — довге натискання → копіювати → розширення з буфера."""
    query = update.callback_query
    await query.answer()
    if not _is_allowed(update):
        return
    tire_id = query.data.replace("ka_json_", "").zfill(4)
    tire = get_tire_by_id(tire_id) or get_felgen_by_id(tire_id)
    if not tire:
        await query.message.reply_text(f"❌ Товар #{tire_id} не знайдено.")
        return
    urls = get_gallery_urls(tire_id) or get_only_gallery_urls(tire_id)
    draft = build_kleinanzeigen_draft(tire, photo_urls=urls)
    raw = json.dumps(draft, ensure_ascii=False, separators=(",", ":"))
    if len(raw) <= 3500:
        await query.message.reply_text(
            "Скопіюй повідомлення нижче → у розширенні «Взяти JSON з буфера».\n"
            f"<pre>{html.escape(raw)}</pre>",
            parse_mode="HTML",
        )
        return
    buf = BytesIO(json.dumps(draft, ensure_ascii=False, indent=2).encode("utf-8"))
    buf.name = f"ka_{tire_id}.json"
    await query.message.reply_document(
        document=buf,
        filename=buf.name,
        caption="JSON завеликий для чату — відкрий файл і скопіюй увесь текст.",
    )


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
    await query.message.reply_text(
        "✍️ Генерую текст посту...",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("◀️ Назад", callback_data="menu_post"),
            InlineKeyboardButton("◀️ Меню", callback_data="menu_back"),
        ]]),
    )
    post_text = generate_kleinanzeigen_post(tire)
    await query.message.reply_text(post_text)
    await query.message.reply_text(
        f"✅ Пост для *#{tire_id}* готовий _(без фото)_",
        parse_mode="Markdown",
    )
    await _send_ka_draft(query.message, tire, [])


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
    """Вихід з будь-якого стану через ◀️ Меню / Назад / пункти головного меню."""
    ctx.user_data.clear()
    try:
        await menu_callback(update, ctx)
    except Exception:
        logger.exception("Навігація з розмови")
        query = update.callback_query
        msg = getattr(query, "message", None) if query else None
        if msg is not None:
            try:
                await msg.reply_text(
                    "🚗 *CarWheel Bot*\nОберіть дію:",
                    parse_mode="Markdown",
                    reply_markup=main_menu_keyboard(),
                )
            except Exception:
                pass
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
    if isinstance(err, (NetworkError, TimedOut)) and not isinstance(err, TgBadRequest):
        logger.warning(f"Мережева помилка (ігнорується): {err}")
        return
    logger.error("Необроблена помилка:", exc_info=err)

    # Типові збої edit після ◀️ Меню / Назад на фото й JSON — уже оброблені
    # у _safe_edit; якщо щось проскочило, не спамимо «Сталася помилка».
    err_s = str(err).lower()
    if isinstance(err, TgBadRequest) and any(
        s in err_s
        for s in (
            "not modified",
            "there is no text in the message",
            "message can't be edited",
            "message to edit not found",
            "message_id_invalid",
            "query is too old",
            "query is invalid",
        )
    ):
        return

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
        try:
            await app.bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="Склад",
                    web_app=WebAppInfo(url=f"{SITE_URL.rstrip('/')}/tire"),
                )
            )
        except Exception as e:
            logger.warning("Не вдалось поставити Menu Button WebApp: %s", e)

    # concurrent_updates=True — БЕЗ цього PTB обробляє updates ОДИН ЗА ОДНИМ
    # по всьому боту (навіть з різних чатів): поки триває аналіз фото одного
    # користувача (~10-30с на Gemini-виклик), усі інші апдейти буквально
    # чекають у черзі. Це, ймовірно, головна причина "5 хвилин" — не сама
    # робота повільна, а черга.
    app = (
        Application.builder()
        .token(TELEGRAM_BOT_TOKEN)
        .concurrent_updates(20)
        .request(make_request())
        .persistence(make_persistence())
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
                CallbackQueryHandler(set_season_callback,   pattern="^season_set_"),
            ],
            ADD_EDIT_FIELD: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_edit_field)],
            ADD_EDIT_VALUE: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_edit_value)],
            ADD_PRICE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_price),
                CallbackQueryHandler(add_price_accept_callback, pattern="^price_accept$"),
                CallbackQueryHandler(valuation_retry_callback, pattern=r"^valuation_retry_\d+$"),
            ],
            ADD_SET: [
                CallbackQueryHandler(add_set_callback, pattern="^set_"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_set_text),
            ],
            ADD_GRAY_CONFIRM: [
                CallbackQueryHandler(add_gray_confirm_callback, pattern="^gray_"),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel),
            CommandHandler("menu",   cancel),
            CallbackQueryHandler(
                cancel_via_menu,
                pattern="^menu_(back|post|sticker|find|stock|car|fitment|disks|info|value|acc|list)$",
            ),
        ],
        name="add_tire",
        persistent=True,
        per_message=False,
        allow_reentry=True,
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
            CallbackQueryHandler(
                cancel_via_menu,
                pattern="^menu_(back|post|sticker|find|stock|car|fitment|disks|info|value|acc|list)$",
            ),
        ],
        name="add_gallery",
        persistent=True,
        per_message=False,
        allow_reentry=True,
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
            CallbackQueryHandler(
                cancel_via_menu,
                pattern="^menu_(back|post|sticker|find|stock|car|fitment|disks|info|value|acc|list)$",
            ),
        ],
        name="process_photos",
        persistent=True,
        per_user=True,
        per_message=False,
        allow_reentry=True,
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
            CallbackQueryHandler(
                cancel_via_menu,
                pattern="^menu_(back|post|sticker|find|stock|car|fitment|disks|info|value|acc|list)$",
            ),
        ],
        name="import_photos",
        persistent=True,
        per_message=False,
        allow_reentry=True,
    )

    # ── Conversations (реєструємо ПЕРШИМИ, щоб перехоплювали свої callback/команди) ──
    app.add_handler(add_conv)
    app.add_handler(gallery_conv)
    app.add_handler(import_conv)
    app.add_handler(process_conv)
    async def _menu_hook(update, text, as_new=False):
        # as_new=True: нове повідомлення (не чіпаємо те, що вже є в чаті); інакше редагуємо натиснуту кнопку
        if as_new or not update.callback_query:
            await update.effective_message.reply_text(
                text, parse_mode="Markdown", reply_markup=main_menu_keyboard(),
            )
        else:
            await show_main_menu(update, text)

    app.bot_data["show_main_menu"] = _menu_hook
    register_group_watch(app)
    register_parts_mode(app)
    register_parts_rewrite(app)   # /rewritepartstable — переписати Other_Parts з CSV
    register_fill_mode(app)   # /fill — доповнити лот за ID (фото / текст / голос)
    register_ka_agent(app)

    # ── Глобальні callbacks (лише після conversations) ────────────────────────
    app.add_handler(CallbackQueryHandler(
        menu_callback,
        pattern="^menu_(list|back|find|car|fitment|disks|post|stock|sticker|info|value|acc)$",
    ))
    app.add_handler(CallbackQueryHandler(valuation_retry_callback, pattern=r"^valuation_retry_\d+$"))
    app.add_handler(CallbackQueryHandler(info_callback,         pattern="^info_(notbot|nophoto|stats|top|needupdate)$"))
    app.add_handler(CallbackQueryHandler(print_callback,        pattern=r"^print_\d+$"))
    app.add_handler(CallbackQueryHandler(post_nophoto_callback, pattern=r"^post_nophoto_"))
    app.add_handler(CallbackQueryHandler(ka_json_callback, pattern=r"^ka_json_\d+$"))
    app.add_handler(CallbackQueryHandler(voice_confirm_callback, pattern=r"^voice_(ok|no)_\d+$"))
    app.add_handler(MessageHandler(filters.VOICE | filters.VIDEO_NOTE, handle_voice))
    app.add_handler(
        MessageHandler(
            filters.UpdateType.CHANNEL_POST & (filters.VOICE | filters.VIDEO_NOTE),
            handle_voice,
        )
    )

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
        drop_pending_updates=False,  # повідомлення, надіслані поки бот був офлайн, обробляємо
        allowed_updates=Update.ALL_TYPES,
    )


if __name__ == "__main__":
    main()
