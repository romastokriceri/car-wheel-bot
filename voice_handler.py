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
