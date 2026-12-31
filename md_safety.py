"""
md_safety.py — глобальний захист від "Can't parse entities".

Підключається один раз на старті (install_markdown_fallback()). Обгортає
Bot.send_message / edit_message_text / edit_message_caption: якщо Telegram
відхиляє текст із parse_mode=Markdown через помилку розмітки, запит
автоматично повторюється той самий, але без розмітки. Це покриває ВСІ
виклики reply_text / edit_message_text / query.edit_message_text у bot.py
без правки кожного місця.

Також у лог пишеться фрагмент тексту навколо проблемного байта —
щоб було видно, яке саме повідомлення ламало розмітку.
"""
from __future__ import annotations

import functools
import logging
import re

from telegram import Bot
from telegram.error import BadRequest

logger = logging.getLogger(__name__)

_OFFSET_RE = re.compile(r"byte offset (\d+)")
_MD_MODES = ("Markdown", "MarkdownV2")


def unescape_md(text: str) -> str:
    """Знімає Markdown-розмітку (* _ `), зберігаючи екрановані символи як звичайний текст."""
    saved: dict[str, str] = {}

    def _keep(m: "re.Match[str]") -> str:
        key = f"\x00{len(saved)}\x00"
        saved[key] = m.group(1)
        return key

    t = re.sub(r"\\([\\*_`\[\]])", _keep, text or "")
    t = re.sub(r"[*_`]", "", t)
    for key, val in saved.items():
        t = t.replace(key, val)
    return t


def _is_parse_error(exc: Exception) -> bool:
    s = str(exc).lower()
    return "can't parse entities" in s or "parse entities" in s


def _log_bad_text(exc: Exception, text: str) -> None:
    snippet = text
    m = _OFFSET_RE.search(str(exc))
    if m:
        off = int(m.group(1))
        raw = text.encode("utf-8", errors="ignore")
        snippet = raw[max(0, off - 60): off + 60].decode("utf-8", errors="ignore")
        snippet = f"…{snippet}…"
    else:
        snippet = text[:160]
    logger.warning("Markdown parse error (%s) — повтор без розмітки. Фрагмент: %r", exc, snippet)


def _wrap(name: str, field: str, pos: int) -> None:
    orig = getattr(Bot, name, None)
    if orig is None or getattr(orig, "_md_fallback", False):
        return

    @functools.wraps(orig)
    async def inner(self, *args, **kwargs):
        try:
            return await orig(self, *args, **kwargs)
        except BadRequest as exc:
            # Повторне натискання кнопки: текст і клавіатура вже такі самі — це не помилка.
            if name.startswith("edit_") and "message is not modified" in str(exc).lower():
                return True
            if not _is_parse_error(exc) or kwargs.get("parse_mode") not in _MD_MODES:
                raise
            if field in kwargs and kwargs[field] is not None:
                text = kwargs[field]
                new_args = args
                new_kwargs = dict(kwargs)
                new_kwargs.pop("parse_mode", None)
                new_kwargs[field] = unescape_md(text)
            elif len(args) > pos:
                text = args[pos]
                new_list = list(args)
                new_list[pos] = unescape_md(text)
                new_args = tuple(new_list)
                new_kwargs = dict(kwargs)
                new_kwargs.pop("parse_mode", None)
            else:
                raise
            _log_bad_text(exc, str(text))
            return await orig(self, *new_args, **new_kwargs)

    inner._md_fallback = True  # type: ignore[attr-defined]
    setattr(Bot, name, inner)


def install_markdown_fallback() -> None:
    _wrap("send_message", "text", 1)
    _wrap("edit_message_text", "text", 0)
    _wrap("edit_message_caption", "caption", 3)
