"""Режим «Запчастини» для CarWheel Bot (одноразова акція).

/parts — увімкнути режим, /tires — повернутися до шин і дисків, /mode — кнопки.

У режимі запчастин бот приймає:
  • текст — або рядок через «|», або вільний текст (розбирає ШІ);
  • голос — Whisper (voice_handler) → розбір ШІ;
  • фото — ШІ читає етикетку/номер/стан (підпис до фото — підказка).
Далі картка → «Зберегти» → рядок у вкладку Other_Parts.

Сумісність: якщо вказали ви — «вручну». Якщо її запропонував ШІ — тільки як
гіпотеза зі статусом «ШІ, не верифіковано» (бот не має доступу до інтернету
і довідника TecDoc). Перед продажем такі рядки треба перевірити.
Якщо у картці немає ціни — надішліть її числом.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import re
import shutil
import threading
import time
from datetime import date
from pathlib import Path

import gspread
from google.oauth2.service_account import Credentials
from openai import OpenAI
from PIL import Image, ImageOps
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import (
    ALLOWED_USER_IDS, GOOGLE_CREDENTIALS_FILE, GOOGLE_SHEETS_ID,
    OMNIROUTER_API_KEY, OMNIROUTER_BASE_URL, VISION_MODEL, VISION_PARSE_MODEL,
)

logger = logging.getLogger(__name__)

PARTS_SHEET = "Other_Parts"
HEADERS = [
    "Дата", "ID", "Назва", "Номер деталі (OE)", "Ціна", "Стан",
    "Кількість", "Сумісність", "Джерело сумісності", "Статус сумісності",
    "Статус продажу", "Коментар", "Фото (Cloudinary)",
]
PHOTO_FOLDER = "tools"  # Cloudinary: tools/<ID>/ — візуальні докази, що товар існував
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]
MODES_KEY = "modes"
PENDING_KEY = "parts_pending"

BASE = Path(__file__).parent
DRAFT_DIR = BASE / "parts_drafts"      # незавершені картки (переживають перезапуск)
MODES_FILE = BASE / "parts_modes.json"  # режим кожного користувача
PARTS_WHISPER_PROMPT = (
    "Запчастини для авто. Датчик ABS, номер 1K0927803, 25 євро, б/в, Golf 5, BMW, Audi, Mercedes. "
    "Генератор, стартер, форсунка, радіатор, блок управління, лямбда-зонд, амортизатор. "
    "Артикул, OE, Gebraucht, Gut, Defekt."
)

_client = OpenAI(api_key=OMNIROUTER_API_KEY or "missing", base_url=OMNIROUTER_BASE_URL, timeout=120)

PARTS_HELP = (
    "🔧 Режим запчастин увімкнено\n\n"
    "Що можна надіслати (будь-що з цього):\n"
    "🎙 Голосове: «датчик ABS, номер 1K0927803, 25 євро, б/в, одна штука, Golf 5»\n"
    "📷 Фото деталі або етикетки: прочитаю номер і назву. Підпис до фото — підказка. "
    "Щоб зберегти в найкращій якості, надсилайте як файл\n"
    "✍️ Текст: вільно або рядком  назва | номер | ціна | стан | кількість | сумісність\n\n"
    "Що я роблю:\n"
    "• розпізнаю назву, номер, ціну, стан і кількість\n"
    "• показую картку, ви перевіряєте і тиснете «Зберегти»\n"
    "• записую рядок у вкладку Other_Parts і зберігаю фото в Cloudinary (папка tools)\n"
    "• сумісність від ШІ позначаю як «не верифіковано», без номера деталі її не вгадую\n\n"
    "Корисно:\n"
    "• Немає ціни — надішліть її числом\n"
    "• Після фото можна надіслати голосове або текст — фото перейдуть на уточнену картку\n"
    "• «❌ Скасувати» залишає таблицю без змін\n\n"
    "Команди: /parts — ця підказка · /tires — відміна режиму · /mode — вибір режиму"
)


def _help_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🛞 Шини й диски", callback_data="mode_tires"),
    ]])

_PROMPT_COMMON = """\
Ти помічник, що вносить вживані автозапчастини в склад. Поверни ТІЛЬКИ один JSON-об'єкт без тексту навколо:
{{
 "name": "коротка назва деталі (мовою користувача; якщо не ясно — null)",
 "oe": "номер деталі/OE/артикул, лише символи як є (напр. 1K0927803) або null",
 "price": число в євро або null,
 "condition": "Gut | Gebrauchsspuren | Defekt | Neu | null",
 "qty": ціле число, за замовчуванням 1,
 "fitment": "марки/моделі/роки/двигуни, до яких підходить, одним рядком, або null",
 "fitment_src": "user якщо сумісність назвав користувач; ai якщо це твоя гіпотеза; null якщо немає",
 "note": "що ще важливо (дефекти, комплектація) або null"
}}
Правила:
- Нічого не вигадуй. Не вказуй ціну, номер чи стан, якщо їх немає у вхідних даних.
- Сумісність від себе (ai) пиши лише коли впевнений за номером деталі; сумнів — null.
- «б/в», «gebraucht» без деталей = Gebrauchsspuren; «нова» = Neu.
"""

_PROMPT_TEXT = _PROMPT_COMMON + "\nВХІД ВІД КОРИСТУВАЧА (текст або транскрипт голосу):\n{text}"
_PROMPT_PHOTO = _PROMPT_COMMON + (
    "\nНа фото деталь і/або її етикетка. Номер бери ЛИШЕ з читабельного напису на деталі чи етикетці, "
    "ніколи не здогадуйся. Ціну з фото не бери, якщо вона не написана. "
    "Підказка користувача (може бути порожня): {hint}"
)


# ── Режим ─────────────────────────────────────────────────────────────────────

def _allowed(update: Update) -> bool:
    user = update.effective_user
    return bool(user and user.id in ALLOWED_USER_IDS)


def _modes(app: Application) -> dict:
    modes = app.bot_data.get(MODES_KEY)
    if modes is None:
        try:
            modes = {int(k): v for k, v in json.loads(MODES_FILE.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError):
            modes = {}
        app.bot_data[MODES_KEY] = modes
    return modes


def get_mode(app: Application, uid: int) -> str:
    return _modes(app).get(uid, "tires")


def set_mode(app: Application, uid: int, mode: str) -> None:
    modes = _modes(app)
    modes[uid] = mode
    try:
        MODES_FILE.write_text(json.dumps({str(k): v for k, v in modes.items()}), encoding="utf-8")
    except OSError:
        logger.exception("Не вдалося зберегти режим")


# ── Чернетка картки: у пам'яті + на диску (щоб вижити після перезапуску) ───────────────

def _set_pending(ctx, uid: int, item: dict) -> None:
    ctx.user_data[PENDING_KEY] = item
    try:
        d = DRAFT_DIR / str(uid)
        d.mkdir(parents=True, exist_ok=True)
        for f in d.glob("photo_*.bin"):
            f.unlink()
        photos = item.get("photos") or []
        for i, raw in enumerate(photos):
            (d / f"photo_{i}.bin").write_bytes(raw)
        meta = {k: v for k, v in item.items() if k not in ("photos", "_urls", "_urls_for")}
        meta["photo_count"] = len(photos)
        (d / "draft.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    except OSError:
        logger.exception("Не вдалося зберегти чернетку на диск")


def _get_pending(ctx, uid: int) -> dict | None:
    item = ctx.user_data.get(PENDING_KEY)
    if item:
        return item
    d = DRAFT_DIR / str(uid)
    try:
        meta = json.loads((d / "draft.json").read_text(encoding="utf-8"))
        count = int(meta.pop("photo_count", 0))
        meta["photos"] = [(d / f"photo_{i}.bin").read_bytes() for i in range(count)]
    except (OSError, ValueError):
        return None
    ctx.user_data[PENDING_KEY] = meta
    return meta


def _clear_pending(ctx, uid: int) -> None:
    ctx.user_data.pop(PENDING_KEY, None)
    shutil.rmtree(DRAFT_DIR / str(uid), ignore_errors=True)


async def cmd_parts(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not _allowed(update):
        return
    set_mode(ctx.application, update.effective_user.id, "parts")
    await update.message.reply_text(PARTS_HELP, reply_markup=_help_keyboard())


async def cmd_tires(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not _allowed(update):
        return
    set_mode(ctx.application, update.effective_user.id, "tires")
    _clear_pending(ctx, update.effective_user.id)
    await update.message.reply_text("🛞 Режим шин і дисків. Запчастини: /parts")


async def cmd_mode(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not _allowed(update):
        return
    current = get_mode(ctx.application, update.effective_user.id)
    label = "Запчастини" if current == "parts" else "Шини й диски"
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🛞 Шини й диски", callback_data="mode_tires")],
        [InlineKeyboardButton("🔧 Запчастини", callback_data="mode_parts")],
    ])
    await update.message.reply_text(f"Поточний режим: {label}.\nОберіть:", reply_markup=keyboard)


async def mode_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not _allowed(update):
        return
    mode = "parts" if query.data == "mode_parts" else "tires"
    set_mode(ctx.application, update.effective_user.id, mode)
    if mode == "parts":
        await query.edit_message_text(PARTS_HELP, reply_markup=_help_keyboard())
    else:
        _clear_pending(ctx, update.effective_user.id)
        await query.edit_message_text("🛞 Режим шин і дисків. Запчастини: /parts")


# ── Розбір вводу ──────────────────────────────────────────────────────────────

def _to_float(v) -> float | None:
    try:
        f = float(str(v).replace(",", ".").replace("€", "").strip())
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


def _to_qty(v) -> int:
    try:
        q = int(v)
        return q if q >= 1 else 1
    except (TypeError, ValueError):
        return 1


def _clean(v) -> str:
    if v is None:
        return ""
    s = str(v).strip()
    return "" if s.lower() in ("null", "none", "—", "-") else s


def _normalize_item(d: dict) -> dict:
    fitment = _clean(d.get("fitment"))
    src = _clean(d.get("fitment_src")).lower()
    return {
        "name": _clean(d.get("name")),
        "oe": _clean(d.get("oe")).replace(" ", ""),
        "price": _to_float(d.get("price")),
        "condition": _clean(d.get("condition")),
        "qty": _to_qty(d.get("qty")),
        "fitment": fitment,
        "fitment_src": ("user" if src == "user" else "ai") if fitment else "",
        "note": _clean(d.get("note")),
    }


def parse_part_line(text: str) -> dict | None:
    """Рядок через «|»: назва | номер | ціна | стан | кількість | сумісність."""
    f = [p.strip() for p in text.split("|")]
    if len(f) < 3 or not f[0]:
        return None
    return _normalize_item({
        "name": f[0],
        "oe": f[1] if len(f) > 1 else "",
        "price": f[2] if len(f) > 2 else None,
        "condition": f[3] if len(f) > 3 else "",
        "qty": f[4] if len(f) > 4 else 1,
        "fitment": f[5] if len(f) > 5 else "",
        "fitment_src": "user",
    })


def _extract_json(text: str) -> dict | None:
    m = re.search(r"\{.*\}", str(text or ""), re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def _ai_text_sync(text: str) -> dict | None:
    resp = _client.chat.completions.create(
        model=VISION_PARSE_MODEL,
        messages=[{"role": "user", "content": _PROMPT_TEXT.format(text=text)}],
        temperature=0,
    )
    return _extract_json(resp.choices[0].message.content)


def _prepare_photo(raw: bytes) -> str:
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    img.thumbnail((1600, 1600))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def _ai_photo_sync(raw: bytes, hint: str) -> dict | None:
    b64 = _prepare_photo(raw)
    resp = _client.chat.completions.create(
        model=VISION_MODEL,
        messages=[{
            "role": "user",
            "content": [
                {"type": "text", "text": _PROMPT_PHOTO.format(hint=hint or "—")},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
            ],
        }],
        temperature=0,
    )
    return _extract_json(resp.choices[0].message.content)


# ── Картка ────────────────────────────────────────────────────────────────────

def _card_text(item: dict, header: str = "Перевірте запис:") -> str:
    if item["fitment"]:
        mark = "ШІ-гіпотеза, не верифіковано" if item["fitment_src"] == "ai" else "з вашого вводу"
        fitment = f"{item['fitment']} ({mark})"
    else:
        fitment = "не вказано → «очікує перевірки»"
    lines = [
        header,
        f"Назва: {item['name'] or '⚠️ немає'}",
        f"Номер: {item['oe'] or '—'}",
        f"Ціна: {('%g €' % item['price']) if item['price'] else '⚠️ немає, надішліть числом'}",
        f"Стан: {item['condition'] or '—'}",
        f"Кількість: {item['qty']}",
        f"Сумісність: {fitment}",
    ]
    if item.get("note"):
        lines.append(f"Нотатка: {item['note']}")
    if item.get("photos"):
        lines.append(f"Фото: {len(item['photos'])} (буде збережено в Cloudinary, папка {PHOTO_FOLDER})")
    return "\n".join(lines)


def _confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Зберегти", callback_data="parts_save"),
        InlineKeyboardButton("❌ Скасувати", callback_data="parts_cancel"),
    ]])


async def _show_card(msg, ctx, item: dict, header: str = "Перевірте запис:") -> None:
    _set_pending(ctx, msg.from_user.id, item)
    await msg.reply_text(_card_text(item, header), reply_markup=_confirm_keyboard())


# ── Запис у таблицю ───────────────────────────────────────────────────────────

_WS = None
_WS_LOCK = threading.Lock()
_APPEND_LOCK = threading.Lock()   # один запис за раз: інакше два одночасні збереження отримають однаковий ID


def _reset_ws() -> None:
    global _WS
    with _WS_LOCK:
        _WS = None


def _ensure_parts_ws():
    """Перевірка вкладки — лише перед ПЕРШИМ записом у цьому запуску бота:
    якщо вкладки немає — створюємо, якщо бракує заголовків — дописуємо. Далі беремо збережений об'єкт.
    Повертає (ws, чи_створено_цей_раз)."""
    global _WS
    with _WS_LOCK:
        if _WS is not None:
            return _WS, False
        creds = Credentials.from_service_account_file(GOOGLE_CREDENTIALS_FILE, scopes=SCOPES)
        book = gspread.authorize(creds).open_by_key(GOOGLE_SHEETS_ID)
        created = False
        try:
            ws = book.worksheet(PARTS_SHEET)
        except gspread.WorksheetNotFound:
            ws = book.add_worksheet(title=PARTS_SHEET, rows=1000, cols=len(HEADERS))
            created = True
        header = ws.row_values(1)
        if not header:
            ws.append_row(HEADERS, value_input_option="RAW")
        elif len(header) < len(HEADERS):
            for col in range(len(header) + 1, len(HEADERS) + 1):
                ws.update_cell(1, col, HEADERS[col - 1])
        _WS = ws
        return ws, created


def _upload_photos_sync(part_id: str, photos: list) -> list[str]:
    """Оригінали фото → Cloudinary tools/<ID>/. Ім'я з міткою часу і overwrite=False:
    попередні докази ніколи не перезаписуються, навіть якщо ID використано знову."""
    import cloudinary.uploader
    import cloudinary_handler  # noqa: F401  (налаштовує cloudinary.config)
    stamp = int(time.time())
    urls: list[str] = []
    for i, raw in enumerate(photos, 1):
        try:
            res = cloudinary.uploader.upload(
                raw,
                public_id=f"{part_id}_{i}_{stamp}",
                folder=f"{PHOTO_FOLDER}/{part_id}",
                overwrite=False,
                resource_type="image",
                use_filename=False,
            )
            urls.append(res["secure_url"])
        except Exception:
            logger.exception("Cloudinary upload failed for %s photo %s", part_id, i)
    return urls


def _append_part(ws, item: dict, created: bool) -> dict:
    ids = ws.col_values(2)
    nums = [int(v[1:]) for v in ids if re.fullmatch(r"P\d{4,}", v)]
    part_id = f"P{(max(nums) if nums else 0) + 1:04d}"

    photos = item.get("photos") or []
    if photos and item.get("_urls_for") != part_id:   # не завантажуємо двічі при повторі запису
        item["_urls"] = _upload_photos_sync(part_id, photos)
        item["_urls_for"] = part_id
    urls = item.get("_urls", []) if photos else []
    photo_cell = "" if not photos else ("\n".join(urls) if urls else "не завантажено")

    if not item["fitment"]:
        src, status = "", "очікує перевірки"
    elif item["fitment_src"] == "ai":
        src, status = "ШІ (без доступу до каталогу)", "ШІ, не верифіковано"
    else:
        src, status = "вручну (з вводу)", "з вводу, не верифіковано"

    ws.append_row([
        date.today().strftime("%d.%m.%Y"), part_id, item["name"], item["oe"],
        item["price"], item["condition"], item["qty"], item["fitment"],
        src, status, "в наявності", item.get("note", ""), photo_cell,
    ], value_input_option="RAW")  # RAW: не губить провідні нулі в номерах і не виконує «=...»
    return {"id": part_id, "created": created, "photos_total": len(photos), "photos_ok": len(urls)}


def _save_part_unlocked(item: dict) -> dict:
    last_err: Exception | None = None
    for _ in range(2):  # якщо вкладку видалили вручну — перевіряємо знову і повторюємо один раз
        ws, created = _ensure_parts_ws()
        try:
            return _append_part(ws, item, created)
        except (gspread.exceptions.APIError, gspread.WorksheetNotFound) as e:
            logger.warning("Other_Parts append failed, re-checking sheet: %s", e)
            last_err = e
            _reset_ws()
    raise last_err  # type: ignore[misc]


def _save_part_sync(item: dict) -> dict:
    with _APPEND_LOCK:
        return _save_part_unlocked(item)


# ── Обробка вхідних повідомлень (група -1, раніше за решту обробників) ───────

_TASKS: set = set()


def _spawn(coro) -> None:
    """Фонова задача з посиланням (щоб не зібрав GC) і логом помилок."""
    task = asyncio.create_task(coro)
    _TASKS.add(task)

    def _done(t: asyncio.Task) -> None:
        _TASKS.discard(t)
        if not t.cancelled() and t.exception():
            logger.error("parts task failed", exc_info=t.exception())

    task.add_done_callback(_done)

async def _process_text(msg, ctx, text: str, header: str = "Перевірте запис:") -> None:
    item = parse_part_line(text) if "|" in text else None
    if item is None:
        status = await msg.reply_text("🤖 Аналізую…")
        try:
            data = await asyncio.to_thread(_ai_text_sync, text)
        except Exception:
            logger.exception("AI parse text")
            await status.edit_text("❌ ШІ недоступний. Надішліть рядком: назва | номер | ціна | стан | кількість")
            return
        if not data:
            await status.edit_text("❓ Не зрозумів. Спробуйте ще раз або рядком через «|».")
            return
        item = _normalize_item(data)
        await status.delete()
    if not item["name"]:
        await msg.reply_text("❓ Не зрозумів, що це за деталь. Повторіть із назвою.")
        return
    prev = _get_pending(ctx, msg.from_user.id)
    if prev and prev.get("photos") and not item.get("photos"):
        item["photos"] = prev["photos"]   # фото з попередньої картки переходять на уточнену
    await _show_card(msg, ctx, item, header)


async def _voice_task(msg, ctx) -> None:
    from voice_handler import _ensure_dir, build_filename, transcribe_file
    status = await msg.reply_text("🎙 Слухаю…")
    media = msg.voice or msg.video_note
    _ensure_dir()
    src = build_filename(msg.message_id, "ogg" if msg.voice else "mp4")
    try:
        tg_file = await media.get_file()
        await tg_file.download_to_drive(src)
        text = await asyncio.to_thread(transcribe_file, src, PARTS_WHISPER_PROMPT)
    except FileNotFoundError:
        await status.edit_text("❌ Немає ffmpeg (на Mac: brew install ffmpeg).")
        return
    except ImportError:
        await status.edit_text("❌ Немає openai-whisper (див. MAC_README.md).")
        return
    except Exception as e:
        logger.exception("parts voice")
        await status.edit_text(f"❌ Голос не розпізнано: {e}")
        return
    finally:
        try:
            os.remove(src)
        except OSError:
            pass
    if not text:
        await status.edit_text("❓ Нічого не розчув. Скажіть ближче до мікрофона.")
        return
    await status.delete()
    await _process_text(msg, ctx, text, header=f"🎙 «{text}»\n\nПеревірте запис:")


async def _photo_task(msg, ctx) -> None:
    status = await msg.reply_text("📷 Дивлюсь на фото…")
    try:
        if msg.photo:
            tg_file = await msg.photo[-1].get_file()
        else:
            tg_file = await msg.document.get_file()
        raw = bytes(await tg_file.download_as_bytearray())
        data = await asyncio.to_thread(_ai_photo_sync, raw, msg.caption or "")
    except Exception:
        logger.exception("parts photo")
        await status.edit_text("❌ Не вдалося проаналізувати фото. Спробуйте ще раз або опишіть текстом.")
        return
    if not data:
        await status.edit_text("❓ ШІ не повернув даних. Опишіть деталь текстом.")
        return
    item = _normalize_item(data)
    if not item["name"]:
        await status.edit_text("❓ Не зрозумів, що на фото. Додайте підпис до фото або опишіть текстом.")
        return
    await status.delete()
    item["photos"] = [raw]
    await _show_card(msg, ctx, item, "📷 З фото. Перевірте запис:")


async def parts_intercept(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not _allowed(update):
        return
    if get_mode(ctx.application, update.effective_user.id) != "parts":
        return
    msg = update.message
    if msg is None:
        return

    if msg.voice or msg.video_note:
        _spawn(_voice_task(msg, ctx))
        raise ApplicationHandlerStop

    if msg.photo or (msg.document and (msg.document.mime_type or "").startswith("image/")):
        _spawn(_photo_task(msg, ctx))
        raise ApplicationHandlerStop

    if msg.text:
        pending = _get_pending(ctx, update.effective_user.id)
        # Чернетка без ціни + просте число → це ціна
        if pending and not pending["price"] and _to_float(msg.text) is not None:
            pending["price"] = _to_float(msg.text)
            await _show_card(msg, ctx, pending)
            raise ApplicationHandlerStop
        _spawn(_process_text(msg, ctx, msg.text.strip()))
        raise ApplicationHandlerStop


async def parts_save_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _allowed(update):
        await query.answer()
        return
    item = _get_pending(ctx, update.effective_user.id)
    if not item:
        await query.answer()
        await query.edit_message_text("Немає чернетки. Надішліть дані ще раз.")
        return
    if not item["price"] or not item["name"]:
        await query.answer("Потрібні назва й ціна. Надішліть ціну числом.", show_alert=True)
        return
    await query.answer()
    try:
        result = await asyncio.to_thread(_save_part_sync, item)
    except Exception:
        logger.exception("Не вдалося записати запчастину")
        await query.edit_message_text(
            "❌ Не вдалося записати в таблицю. Чернетку збережено, натисніть ще раз.\n\n" + _card_text(item),
            reply_markup=_confirm_keyboard(),
        )
        return
    _clear_pending(ctx, update.effective_user.id)
    text = f"✅ Збережено: {result['id']} — {item['name']}"
    if result["created"]:
        text += f"\n📄 Створено вкладку {PARTS_SHEET} (перший запис)."
    if result["photos_total"]:
        if result["photos_ok"] == result["photos_total"]:
            text += f"\n📷 Фото в Cloudinary: {PHOTO_FOLDER}/{result['id']}"
        else:
            text += (f"\n⚠️ Фото завантажено {result['photos_ok']}/{result['photos_total']}. "
                     "Перевірте Cloudinary, у таблиці позначено.")
    await query.edit_message_text(text)


async def parts_cancel_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not _allowed(update):
        return
    _clear_pending(ctx, update.effective_user.id)
    await query.edit_message_text("Скасовано.")


# ── Реєстрація ────────────────────────────────────────────────────────────────

def register_parts_mode(app: Application) -> None:
    app.add_handler(
        MessageHandler(filters.ALL & ~filters.COMMAND, parts_intercept),
        group=-1,
    )
    app.add_handler(CommandHandler("parts", cmd_parts))
    app.add_handler(CommandHandler("tires", cmd_tires))
    app.add_handler(CommandHandler("mode", cmd_mode))
    app.add_handler(CallbackQueryHandler(mode_callback, pattern=r"^mode_(tires|parts)$"))
    app.add_handler(CallbackQueryHandler(parts_save_callback, pattern=r"^parts_save$"))
    app.add_handler(CallbackQueryHandler(parts_cancel_callback, pattern=r"^parts_cancel$"))
