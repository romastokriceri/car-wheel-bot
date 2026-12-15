"""ka_agent.py — Етап 1: агент Kleinanzeigen (ТІЛЬКИ ЧИТАННЯ).

Раз на KA_INTERVAL_MIN хвилин (за замовчуванням 30) відкриває Chromium із постійним профілем,
дивиться цифру непрочитаних, відкриває чати, читає нові вхідні повідомлення і шле картку
в Telegram. НІЧОГО не вводить і не відправляє на Kleinanzeigen: лише goto/читання.

Запобіжники: не вмикається, поки не заповнені селектори; зупиняється і пише в Telegram,
якщо бачить форму входу або капчу (їх не обходить); /agent_off вимикає.
Увага: відкриття чату позначає його прочитаним і на Kleinanzeigen.

Змінні середовища: KA_AGENT_ENABLED=1 (автозапуск), KA_INTERVAL_MIN, KA_HEADLESS=0|1,
KA_TRANSLATE=0|1.
"""
from __future__ import annotations

import asyncio
import logging
import os
import random
from pathlib import Path
from urllib.parse import urljoin

from openai import OpenAI
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

import ka_core as core
from config import ALLOWED_USER_IDS, OMNIROUTER_API_KEY, OMNIROUTER_BASE_URL, VISION_PARSE_MODEL

logger = logging.getLogger(__name__)

BASE = Path(__file__).parent
PROFILE_DIR = BASE / ".ka_profile"
STATE_PATH = BASE / "ka_state.json"
SELECTORS_PATH = BASE / "ka_selectors.json"

INTERVAL_MIN = int(os.environ.get("KA_INTERVAL_MIN", "30"))
HEADLESS = os.environ.get("KA_HEADLESS", "1").strip().lower() not in ("0", "false", "no")
ENABLED_AT_START = os.environ.get("KA_AGENT_ENABLED", "0").strip() == "1"
TRANSLATE = os.environ.get("KA_TRANSLATE", "1").strip().lower() not in ("0", "false", "no")
MAX_CHATS_PER_RUN = 20
MAX_FAILURES = 3
KEY = "ka_agent"

_client = OpenAI(api_key=OMNIROUTER_API_KEY or "missing", base_url=OMNIROUTER_BASE_URL, timeout=60)


# ── Допоміжне ─────────────────────────────────────────────────────────────────

def _ctx(app: Application) -> dict:
    return app.bot_data.setdefault(KEY, {
        "enabled": ENABLED_AT_START, "failures": 0, "lock": asyncio.Lock(),
        "task": None, "last": "ще не запускався",
    })


def _allowed(update: Update) -> bool:
    user = update.effective_user
    return bool(user and user.id in ALLOWED_USER_IDS)


async def _notify(app: Application, text: str, markup=None) -> list[tuple[int, int]]:
    sent = []
    for chat_id in ALLOWED_USER_IDS:
        try:
            m = await app.bot.send_message(chat_id, text, reply_markup=markup, disable_web_page_preview=True)
            sent.append((chat_id, m.message_id))
        except Exception:
            logger.exception("KA notify failed")
    return sent


def _translate_sync(text: str) -> str:
    resp = _client.chat.completions.create(
        model=VISION_PARSE_MODEL,
        messages=[{"role": "user", "content":
                   "Переклади українською повідомлення покупця. Відповідай лише перекладом.\n\n" + text}],
        temperature=0,
    )
    return (resp.choices[0].message.content or "").strip()


async def _lookup_lot(lot_id: str) -> dict | None:
    try:
        from sheets import get_tire_by_id
        return await asyncio.to_thread(get_tire_by_id, lot_id.zfill(4))
    except Exception:
        logger.exception("KA lot lookup failed")
        return None


async def _blocked(page, sel: dict) -> bool:
    if core.looks_like_login(page.url):
        return True
    return await page.locator(sel["login_or_captcha"]).count() > 0


# ── Один цикл (лише читання) ──────────────────────────────────────────────────

async def run_once(app: Application) -> str:
    st = _ctx(app)
    async with st["lock"]:
        sel, missing = core.load_selectors(SELECTORS_PATH)
        if missing:
            st["enabled"] = False
            return "selectors: заповніть у ka_selectors.json: " + ", ".join(missing)
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            st["enabled"] = False
            return "playwright не встановлено: pip3 install playwright && playwright install chromium"

        state = core.State(STATE_PATH)
        cards_sent = 0
        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(str(PROFILE_DIR), headless=HEADLESS)
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto("https://www.kleinanzeigen.de/", wait_until="domcontentloaded")
                if await _blocked(page, sel):
                    st["enabled"] = False
                    await _notify(app, "⚠️ Kleinanzeigen: вхід або перевірка. Агент зупинено. "
                                       "Увійдіть вручну (python3 ka_login.py), потім /agent_on.")
                    return "потрібен вхід/перевірка"

                if await page.locator(sel["unread_badge"]).count() == 0:
                    return "непрочитаних немає"
                digits = "".join(ch for ch in await page.locator(sel["unread_badge"]).first.inner_text() if ch.isdigit())
                if not digits or int(digits) == 0:
                    return "непрочитаних немає"

                await page.goto(sel["messages_url"], wait_until="domcontentloaded")
                if await _blocked(page, sel):
                    st["enabled"] = False
                    await _notify(app, "⚠️ Kleinanzeigen: на сторінці повідомлень вхід або перевірка. Агент зупинено.")
                    return "потрібен вхід/перевірка"
                try:
                    await page.wait_for_selector(sel["chat_link"], timeout=10000)
                except Exception:
                    return "список чатів не знайдено (перевірте селектор chat_link)"

                hrefs = await page.locator(sel["chat_link"]).evaluate_all("els => els.map(e => e.href)")
                hrefs = [h for h in dict.fromkeys(hrefs) if h][:MAX_CHATS_PER_RUN]

                for href in hrefs:
                    await asyncio.sleep(random.uniform(2, 5))
                    await page.goto(href, wait_until="domcontentloaded")
                    if await _blocked(page, sel):
                        st["enabled"] = False
                        await _notify(app, "⚠️ Kleinanzeigen: перевірка під час читання чату. Агент зупинено.")
                        return "потрібен вхід/перевірка"
                    try:
                        await page.wait_for_selector(sel["incoming_message"], timeout=10000)
                    except Exception:
                        continue
                    title = ""
                    if await page.locator(sel["chat_title"]).count():
                        title = (await page.locator(sel["chat_title"]).first.inner_text()).strip()
                    ad_url = ""
                    if await page.locator(sel["ad_link"]).count():
                        raw = await page.locator(sel["ad_link"]).first.get_attribute("href") or ""
                        ad_url = urljoin(page.url, raw)
                    texts = await page.locator(sel["incoming_message"]).all_inner_texts()

                    chat_key = ad_url or href
                    fresh = core.new_messages(state, chat_key, texts)
                    if not fresh:
                        continue

                    lot_id = core.extract_lot_id(title)
                    lot = await _lookup_lot(lot_id) if lot_id else None
                    joined = "\n".join(t for _, t in fresh)
                    translation = ""
                    if TRANSLATE:
                        try:
                            translation = await asyncio.to_thread(_translate_sync, joined)
                        except Exception:
                            logger.exception("KA translate failed")

                    card = core.format_card(title, ad_url, lot_id, lot, [t for _, t in fresh], translation)
                    markup = InlineKeyboardMarkup([[
                        InlineKeyboardButton("Відповів сам ✅", callback_data="ka_done"),
                        InlineKeyboardButton("Пропустити", callback_data="ka_skip"),
                    ]])
                    sent = await _notify(app, card, markup)
                    if sent:
                        for h, _ in fresh:
                            state.add(h)
                        for _, mid in sent:
                            state.add_card(mid, chat_key, ad_url, lot_id)
                        state.save()
                        cards_sent += 1
            finally:
                await context.close()
        return f"карток надіслано: {cards_sent}"


# ── Цикл і команди ────────────────────────────────────────────────────────────

async def _loop(app: Application) -> None:
    st = _ctx(app)
    await asyncio.sleep(20)
    while True:
        if st["enabled"]:
            try:
                st["last"] = await run_once(app)
                st["failures"] = 0
            except Exception as exc:
                st["failures"] += 1
                st["last"] = f"помилка: {exc}"
                logger.exception("KA agent error")
                if st["failures"] >= MAX_FAILURES:
                    st["enabled"] = False
                    await _notify(app, f"🛑 Агент Kleinanzeigen зупинено після {MAX_FAILURES} помилок поспіль: {exc}\n"
                                       "Після виправлення: /agent_on")
        await asyncio.sleep(max(60, INTERVAL_MIN * 60 + random.randint(-120, 120)))


async def cmd_agent_on(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not _allowed(update):
        return
    st = _ctx(ctx.application)
    st["enabled"], st["failures"] = True, 0
    await update.message.reply_text("▶️ Агент Kleinanzeigen увімкнено (перший запуск через ≤ 30 хв, або /agent_now).")


async def cmd_agent_off(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not _allowed(update):
        return
    _ctx(ctx.application)["enabled"] = False
    await update.message.reply_text("⏸ Агент Kleinanzeigen вимкнено.")


async def cmd_agent_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not _allowed(update):
        return
    st = _ctx(ctx.application)
    _, missing = core.load_selectors(SELECTORS_PATH)
    sel_text = "селектори заповнені" if not missing else "порожні селектори: " + ", ".join(missing)
    await update.message.reply_text(
        f"Агент: {'увімкнено' if st['enabled'] else 'вимкнено'}\n"
        f"Інтервал: {INTERVAL_MIN} хв · headless: {HEADLESS}\n{sel_text}\nОстанній запуск: {st['last']}"
    )


async def cmd_agent_now(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not _allowed(update):
        return
    st = _ctx(ctx.application)
    msg = await update.message.reply_text("🔎 Перевіряю Kleinanzeigen…")
    try:
        st["last"] = await run_once(ctx.application)
        await msg.edit_text(f"Готово: {st['last']}")
    except Exception as exc:
        logger.exception("KA agent_now")
        await msg.edit_text(f"❌ Помилка: {exc}")


async def card_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not _allowed(update):
        return
    suffix = "\n\n✅ Відповів сам" if query.data == "ka_done" else "\n\n⏭ Пропущено"
    await query.edit_message_text((query.message.text or "") + suffix, disable_web_page_preview=True)


def register_ka_agent(app: Application) -> None:
    app.add_handler(CommandHandler("agent_on", cmd_agent_on))
    app.add_handler(CommandHandler("agent_off", cmd_agent_off))
    app.add_handler(CommandHandler("agent_status", cmd_agent_status))
    app.add_handler(CommandHandler("agent_now", cmd_agent_now))
    app.add_handler(CallbackQueryHandler(card_callback, pattern=r"^ka_(done|skip)$"))

    previous = app.post_init

    async def _post_init(application: Application) -> None:
        if previous:
            await previous(application)
        st = _ctx(application)
        st["task"] = asyncio.create_task(_loop(application))

    app.post_init = _post_init
