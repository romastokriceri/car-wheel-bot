"""ka_core.py — чиста логіка агента Kleinanzeigen (без браузера й Telegram).

Нічого не відправляє на Kleinanzeigen. Локальний стан: хеші вже показаних повідомлень
і відповідність «повідомлення в Telegram → чат». Імена й адреси клієнтів не зберігаються.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

SELECTOR_KEYS = (
    "unread_badge",       # цифра непрочитаних на головній
    "chat_link",          # <a> рядка НЕПРОЧИТАНОГО чату у списку повідомлень
    "chat_title",         # назва оголошення у відкритому чаті
    "ad_link",            # <a> на оголошення у відкритому чаті
    "incoming_message",   # тільки вхідні повідомлення клієнта
    "login_or_captcha",   # форма входу / капча
)
DEFAULT_MESSAGES_URL = "https://www.kleinanzeigen.de/m-nachrichten.html"
LOGIN_URL_HINTS = ("login", "einlogg", "anmeld")
MAX_SEEN = 5000
MAX_CARDS = 500

# Число в кінці заголовка — лише окремий токен (не «R16», «4x108», «94W», «8mm»).
_LOT_RE = re.compile(r"(?<![\w/.\-])(\d{1,5})\s*$")


def extract_lot_id(title: str) -> str | None:
    m = _LOT_RE.search((title or "").strip())
    return m.group(1) if m else None


def load_selectors(path: Path) -> tuple[dict, list[str]]:
    """Повертає (селектори, список порожніх/відсутніх ключів)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"messages_url": DEFAULT_MESSAGES_URL}, list(SELECTOR_KEYS)
    sel = {k: str(data.get(k, "")).strip() for k in SELECTOR_KEYS}
    sel["messages_url"] = str(data.get("messages_url") or DEFAULT_MESSAGES_URL).strip()
    missing = [k for k in SELECTOR_KEYS if not sel[k] or sel[k].upper().startswith("TODO")]
    return sel, missing


def looks_like_login(url: str) -> bool:
    low = (url or "").lower()
    return any(h in low for h in LOGIN_URL_HINTS)


def message_hash(chat_key: str, text: str) -> str:
    return hashlib.sha256(f"{chat_key}::{(text or '').strip()}".encode("utf-8")).hexdigest()


class State:
    """Локальний JSON-стан: хеші показаних повідомлень + карти карток Telegram."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.seen: list[str] = []
        self.cards: dict[str, dict] = {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.seen = list(data.get("seen", []))
            self.cards = dict(data.get("cards", {}))
        except (OSError, json.JSONDecodeError):
            pass
        self._seen_set = set(self.seen)

    def has(self, h: str) -> bool:
        return h in self._seen_set

    def add(self, h: str) -> None:
        if h not in self._seen_set:
            self.seen.append(h)
            self._seen_set.add(h)

    def add_card(self, message_id: int, chat_key: str, ad_url: str, lot_id: str | None) -> None:
        self.cards[str(message_id)] = {"chat_key": chat_key, "ad_url": ad_url, "lot_id": lot_id}

    def save(self) -> None:
        if len(self.seen) > MAX_SEEN:
            self.seen = self.seen[-MAX_SEEN:]
            self._seen_set = set(self.seen)
        if len(self.cards) > MAX_CARDS:
            for k in list(self.cards)[: len(self.cards) - MAX_CARDS]:
                del self.cards[k]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"seen": self.seen, "cards": self.cards}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)


def new_messages(state: State, chat_key: str, texts: list[str], limit: int = 5) -> list[tuple[str, str]]:
    """З останніх `limit` вхідних повідомлень повертає ще не показані як (hash, text)."""
    out = []
    for t in [x.strip() for x in texts if x and x.strip()][-limit:]:
        h = message_hash(chat_key, t)
        if not state.has(h):
            out.append((h, t))
    return out


def _fmt(v, default="?") -> str:
    s = str(v).strip() if v is not None else ""
    return s if s else default


def format_card(ad_title: str, ad_url: str, lot_id: str | None, lot: dict | None,
                messages: list[str], translation: str = "") -> str:
    if lot:
        size = " ".join(x for x in (_fmt(lot.get("marke"), ""), _fmt(lot.get("grosse"), ""),
                                    _fmt(lot.get("felgentyp"), "")) if x)
        header = (
            f"🟢 Лот {int(lot_id) if lot_id and lot_id.isdigit() else lot_id} · {size} · "
            f"{_fmt(lot.get('preis'))} · DOT {_fmt(lot.get('dot'))} · "
            f"{_fmt(lot.get('profil_mm'))} мм · {_fmt(lot.get('set'))} шт · {_fmt(lot.get('status'))}"
        )
    elif lot_id:
        header = f"🟡 Лот {lot_id}: у таблиці не знайдено · {ad_title}"
    else:
        header = f"🟡 ID лота в заголовку не знайдено · {ad_title}"
    lines = [header]
    if ad_url:
        lines.append(ad_url)
    lines.append("💬 " + "\n💬 ".join(f"«{m}»" for m in messages))
    if translation:
        lines.append(f"🇺🇦 {translation}")
    return "\n".join(lines)
