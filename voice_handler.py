from __future__ import annotations

import asyncio
import datetime
import logging
import os
import re
import subprocess
import threading
from dataclasses import dataclass, asdict
from typing import Any, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)

VOICE_DIR = "voice_raw"

_whisper_lock = threading.Lock()
_whisper_model = None


def _ensure_dir() -> None:
    os.makedirs(VOICE_DIR, exist_ok=True)


def build_filename(message_id: int, ext: str = "ogg") -> str:
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return os.path.join(VOICE_DIR, f"{ts}_{message_id}.{ext}")


# ── Числівники UK / RU / DE / EN (ID до 99) ───────────────────────────────────

_ONES = {
    # uk
    "нуль": 0, "один": 1, "одна": 1, "одне": 1, "два": 2, "дві": 2, "три": 3,
    "чотири": 4, "п'ять": 5, "п’ять": 5, "шість": 6, "сім": 7, "вісім": 8,
    "дев'ять": 9, "дев’ять": 9,
    # ru
    "ноль": 0, "одна": 1, "одно": 1, "две": 2, "четыре": 4, "пять": 5,
    "шесть": 6, "семь": 7, "восемь": 8, "девять": 9,
    # de
    "null": 0, "eins": 1, "ein": 1, "eine": 1, "zwei": 2, "drei": 3, "vier": 4,
    "funf": 5, "fünf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9,
    # en
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9,
}
_TEENS = {
    "десять": 10, "одинадцять": 11, "дванадцять": 12, "тринадцять": 13,
    "чотирнадцять": 14, "п'ятнадцять": 15, "п’ятнадцять": 15,
    "шістнадцять": 16, "сімнадцять": 17, "вісімнадцять": 18,
    "дев'ятнадцять": 19, "дев’ятнадцять": 19,
    "десять": 10, "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13,
    "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17,
    "восемнадцать": 18, "девятнадцать": 19,
    "zehn": 10, "elf": 11, "zwolf": 12, "zwölf": 12, "dreizehn": 13,
    "vierzehn": 14, "funfzehn": 15, "fünfzehn": 15, "sechzehn": 16,
    "siebzehn": 17, "achtzehn": 18, "neunzehn": 19,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS = {
    "двадцять": 20, "тридцять": 30, "сорок": 40, "п'ятдесят": 50, "п’ятдесят": 50,
    "шістдесят": 60, "сімдесят": 70, "вісімдесят": 80, "дев'яносто": 90,
    "дев’яносто": 90,
    "двадцать": 20, "тридцать": 30, "пятьдесят": 50, "шестьдесят": 60,
    "семьдесят": 70, "восемьдесят": 80, "девяносто": 90,
    "zwanzig": 20, "dreissig": 30, "dreißig": 30, "vierzig": 40, "funfzig": 50,
    "fünfzig": 50, "sechzig": 60, "siebzig": 70, "achtzig": 80, "neunzig": 90,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}

_STOP = {
    "продано", "продав", "продала", "продали", "продаж", "продан", "продали",
    "verkauft", "verkaufen", "verkauf", "sold", "sell", "sale",
    "сірий", "сіре", "сірі", "серый", "серое", "серые",
    "grau", "gray", "grey", "резерв", "reserve",
    "доступно", "склад", "lager", "stock", "available", "verfuegbar", "verfügbar",
    "на", "за", "євро", "евро", "euro", "eur", "euros",
    "ціна", "цена", "preis", "price", "kosten", "cost",
    "лот", "номер", "айді", "id", "artikel", "number", "nummer",
    "шина", "диск", "товар", "reifen", "felge", "tire", "tyre", "wheel",
    "клієнт", "клиент", "покупець", "покупатель", "kunde", "customer", "client",
    "для", "це", "было", "було", "the", "a", "an", "der", "die", "das", "den",
    "und", "and", "и", "і", "fuer", "für", "for", "to", "lot",
    # search trigger words (не йдуть у query / клієнт)
    "пошук", "пошукай", "шукай", "шукати", "пошукати",
    "поиск", "поискать", "найди", "найти", "найти",
    "suchen", "suche", "search", "find", "finde", "lookup",
}

_SEARCH_RE = re.compile(
    r"\b("
    r"пошук|пошукай|шукай|шукати|пошукати|"
    r"поиск|поискать|найди|найти|"
    r"suchen|suche|"
    r"search|find|finde|lookup"
    r")\b",
    re.IGNORECASE,
)

_SOLD_RE = re.compile(
    r"\b(продано|продав|продала|продали|продаж|продан|"
    r"verkauft|verkaufen|verkauf|"
    r"sold|sell|sale)\b",
    re.IGNORECASE,
)

_FELGEN_RE = re.compile(
    r"\b("
    r"диск|диски|дисках|дисками|с\s*дисками|з\s*дисками|"
    r"felge|felgen|alufelgen|alu|"
    r"räder|rader|raeder|komplet|komplett|"
    r"wheels?|rims?"
    r")\b",
    re.IGNORECASE,
)

# Розмір у суржику: «195 на 60 на ер17», «225 auf 45 R17», «195/60R16»
# «195 на 60 на ер17» / «195 60 r17» / «195/60R17»
_SIZE_SPOKEN_RE = re.compile(
    r"\b(\d{3})\s*(?:на|auf|slash|/)?\s*(\d{2})\s*"
    r"(?:(?:на|auf|slash|/)\s*)?"
    r"(?:r|ер|эр|er)?\s*(\d{2})([cс]?)\b",
    re.IGNORECASE,
)
_SIZE_COMPACT_RE = re.compile(
    r"\b(\d{3})\s*/\s*(\d{2})\s*(?:r|ер|эр|er)?\s*(\d{2})([cс]?)\b",
    re.IGNORECASE,
)

_SAISON_VOICE = {
    "зима": "Winter", "зимові": "Winter", "зимовые": "Winter", "зимние": "Winter",
    "зимовий": "Winter", "зимний": "Winter",
    "winter": "Winter", "winterreifen": "Winter",
    "літо": "Sommer", "літні": "Sommer", "літня": "Sommer",
    "лето": "Sommer", "летние": "Sommer", "летняя": "Sommer", "летний": "Sommer",
    "sommer": "Sommer", "sommerreifen": "Sommer", "summer": "Sommer",
    "всесезон": "Ganzjahres", "всесезонні": "Ganzjahres", "всесезонные": "Ganzjahres",
    "ganzjahres": "Ganzjahres", "ganzjahresreifen": "Ganzjahres",
    "allseason": "Ganzjahres", "allwetter": "Ganzjahres",
}


@dataclass
class VoiceIntent:
    transcript: str
    kind: str = "update"  # "search" | "update"
    search_query: Optional[str] = None
    tire_id: Optional[str] = None
    status: Optional[str] = None
    price: Optional[str] = None
    client: Optional[str] = None
    seller: str = ""
    ok: bool = False
    reason: str = ""


def _normalize(text: str) -> str:
    t = (text or "").lower().replace("ё", "е")
    t = t.replace("ß", "ss")
    t = t.replace("євро", "євро").replace("евро", "євро").replace("euros", "euro")
    t = re.sub(r"[#№]", " ", t)
    # лишаємо "/" для розміру 225/45; решту пунктуації — пробіл
    t = re.sub(r"[^\wа-яіїєґäöüß/\- ]+", " ", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _de_compound(word: str) -> Optional[int]:
    """einundachtzig → 81 (німецькі складні числівники)."""
    w = word.replace("ß", "ss").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    if "und" not in w or w in _TENS or w in _TEENS:
        return None
    left, _, right = w.partition("und")
    if left in _ONES and right in _TENS:
        return _TENS[right] + _ONES[left]
    if word.replace("und", "|").count("|"):
        a, _, b = word.partition("und")
        if a in _ONES and b in _TENS:
            return _TENS[b] + _ONES[a]
    return None


def _spoken_numbers(tokens: list[str]) -> list[int]:
    found: list[int] = []
    i = 0
    while i < len(tokens):
        w = tokens[i]
        compound = _de_compound(w)
        if compound is not None:
            found.append(compound)
            i += 1
            continue
        if w in _TEENS:
            found.append(_TEENS[w])
            i += 1
            continue
        if w in _TENS:
            n = _TENS[w]
            if i + 1 < len(tokens) and tokens[i + 1] in _ONES:
                n += _ONES[tokens[i + 1]]
                i += 2
            else:
                i += 1
            found.append(n)
            continue
        if w in _ONES and (i + 1 >= len(tokens) or tokens[i + 1] not in _TENS):
            if _ONES[w] != 0:
                found.append(_ONES[w])
            i += 1
            continue
        i += 1
    return found


def build_search_query(transcript: str) -> str:
    """
    З ГС-фразу будує текстовий запит для search_tires / format_find_results.
    Приклад: «пошук 195 на 60 на ер17 з дисками зима»
      → «195/60 R17 felgen Winter»
    """
    raw = _normalize(transcript)
    raw = _SEARCH_RE.sub(" ", raw)

    parts: list[str] = []
    used_spans: list[tuple[int, int]] = []

    def _overlaps(span: tuple[int, int]) -> bool:
        a, b = span
        return any(a < ub and b > ua for ua, ub in used_spans)

    def _add_size(m: re.Match) -> None:
        if _overlaps(m.span()):
            return
        c = (m.group(4) or "").lower().replace("с", "c")
        parts.append(f"{m.group(1)}/{m.group(2)}")
        parts.append(f"R{m.group(3)}{c.upper() if c else ''}".rstrip())
        used_spans.append(m.span())

    for m in _SIZE_COMPACT_RE.finditer(raw):
        _add_size(m)
    for m in _SIZE_SPOKEN_RE.finditer(raw):
        _add_size(m)

    # диски: зʼїдаємо весь матч (і «з дисками»), щоб не лишалось «з»
    for m in _FELGEN_RE.finditer(raw):
        used_spans.append(m.span())
    if _FELGEN_RE.search(raw):
        parts.append("felgen")

    for word, canon in _SAISON_VOICE.items():
        for m in re.finditer(rf"\b{re.escape(word)}\b", raw):
            used_spans.append(m.span())
            if canon not in parts:
                parts.append(canon)

    # решта токенів (бренд тощо), крім уже «зʼїдених» розміром
    def _covered(i: int) -> bool:
        return any(a <= i < b for a, b in used_spans)

    leftover_tokens: list[str] = []
    for m in re.finditer(r"\S+", raw):
        if _covered(m.start()):
            continue
        t = m.group(0)
        if t in _STOP or t in _SAISON_VOICE:
            continue
        if _FELGEN_RE.fullmatch(t):
            continue
        if re.fullmatch(r"(на|auf|slash|/|r|ер|эр|er|з|с|mit|with|und|и|і)", t):
            continue
        leftover_tokens.append(t)

    # бренди / модель після розміру
    parts.extend(leftover_tokens)

    q = " ".join(p for p in parts if p).strip()
    q = re.sub(r"\s+", " ", q)
    return q


def parse_voice_command(transcript: str) -> VoiceIntent:
    """Витягує пошук АБО ID / статус / ціну / клієнта з тексту Whisper (uk/ru/de/en)."""
    intent = VoiceIntent(transcript=(transcript or "").strip())
    raw = _normalize(transcript)
    if not raw:
        intent.reason = "порожній транскрипт"
        return intent

    # ── 1) Пошук має пріоритет, якщо є тригер-слово ──────────────────────────
    if _SEARCH_RE.search(raw) and not _SOLD_RE.search(raw):
        intent.kind = "search"
        q = build_search_query(transcript)
        if not q:
            intent.reason = "пошук без розміру / фільтрів"
            return intent
        intent.search_query = q
        intent.ok = True
        return intent

    tokens = raw.split()

    if _SOLD_RE.search(raw):
        intent.status = "verkauft"
    elif re.search(
        r"\b(сір(ий|е|і)|сер(ый|ое|ые)|grau|gray|grey|резерв|reserve)\b",
        raw,
    ):
        intent.status = "grau"
    elif re.search(
        r"\b(доступно|склад|lager|stock|available|verfuegbar|verfügbar|"
        r"повернув|вернуть|back)\b",
        raw,
    ):
        intent.status = "lager"

    price_m = re.search(
        r"(?:ціна|цена|preis|price|kosten|cost|за|for)\s+(\d{1,5})"
        r"|(?:(\d{1,5})\s*(?:євро|euro|eur|euros|€))",
        raw,
    )
    if price_m:
        intent.price = price_m.group(1) or price_m.group(2)

    id_m = re.search(
        r"\b(?:id|айді|лот|номер|number|nummer|artikel|lot)\s*(\d{1,4})\b",
        raw,
    )
    digit_ids = [m.group(0) for m in re.finditer(r"\b\d{1,4}\b", raw)]
    spoken = _spoken_numbers(tokens)
    if not intent.price and spoken:
        priced = bool(re.search(r"євро|euro|eur|preis|price|цена|ціна|kosten", raw))
        if priced and len(spoken) >= 2:
            intent.price = str(spoken[-1])
        elif priced and len(spoken) == 1 and re.search(
            r"preis|price|цена|ціна|kosten", raw
        ):
            intent.price = str(spoken[0])

    candidates: list[str] = []
    if id_m:
        candidates.append(id_m.group(1).zfill(4))
    for d in digit_ids:
        if intent.price and d == str(intent.price):
            continue
        if len(d) >= 2:
            candidates.append(d.zfill(4))
    for n in spoken:
        if intent.price and n == int(intent.price):
            continue
        if 1 <= n <= 9999:
            candidates.append(str(n).zfill(4))

    seen = []
    for c in candidates:
        if c not in seen:
            seen.append(c)
    if seen:
        intent.tire_id = seen[0]

    client_m = re.search(
        r"(?:клієнт|клиент|покупець|покупатель|kunde|customer|client|для|for)\s+"
        r"([a-zа-яіїєґäöüß\-]{2,40})",
        raw,
    )
    if client_m:
        intent.client = client_m.group(1).strip().title()
    else:
        leftover = [
            t for t in tokens
            if t not in _STOP
            and t not in _ONES and t not in _TEENS and t not in _TENS
            and not t.isdigit()
            and t not in {"нуль", "ноль", "zero", "null"}
            and _de_compound(t) is None
        ]
        if leftover and intent.status == "verkauft":
            intent.client = " ".join(leftover[:3]).title()

    if not intent.tire_id and not intent.status and not intent.price:
        intent.reason = "немає ID / статусу / ціни (або скажи «пошук …»)"
        return intent
    if not intent.tire_id:
        intent.reason = "не розпізнав ID лота"
        return intent
    intent.ok = True
    return intent


def _ffmpeg_to_wav(src: str, dst: str) -> None:
    cmd = [
        "ffmpeg", "-y", "-i", src,
        "-ar", "16000", "-ac", "1", "-vn", dst,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-800:] if proc.stderr else "ffmpeg failed")


def _load_whisper():
    """openai-whisper (не faster-whisper) — працює на macOS 12 + Python 3.9."""
    global _whisper_model
    with _whisper_lock:
        if _whisper_model is not None:
            return _whisper_model
        import whisper
        from config import WHISPER_DEVICE, WHISPER_MODEL
        device = WHISPER_DEVICE or "cpu"
        if device not in ("cpu", "cuda"):
            device = "cpu"
        logger.info("Whisper (openai) load model=%s device=%s", WHISPER_MODEL, device)
        _whisper_model = whisper.load_model(WHISPER_MODEL, device=device)
        return _whisper_model


def transcribe_file(path: str, prompt: str | None = None) -> str:
    wav = path.rsplit(".", 1)[0] + ".wav"
    _ffmpeg_to_wav(path, wav)
    from config import WHISPER_LANGUAGE
    model = _load_whisper()
    prompt = prompt or (
        "пошук поиск suchen search. 195 на 60 на ер17. 225/45 R17. "
        "Felgen Alufelgen диски. Winter Sommer. "
        "Lot ID Reifen. verkauft sold продано. "
        "grau grey сірий. Preis Euro. "
        "achtzig eighty вісімдесят восемьдесят."
    )
    kwargs = {
        "fp16": False,  # CPU / старі Mac
        "initial_prompt": prompt,
        "verbose": False,
    }
    if WHISPER_LANGUAGE:
        kwargs["language"] = WHISPER_LANGUAGE
    result = model.transcribe(wav, **kwargs)
    text = (result.get("text") or "").strip()
    logger.info("Whisper lang=%s text=%s", result.get("language", "?"), text)
    try:
        os.remove(wav)
    except OSError:
        pass
    return text


def format_intent(intent: VoiceIntent, tire: Optional[dict]) -> str:
    from sheets import status_label_uk

    tr = intent.transcript
    for ch in ("*", "_", "`", "["):
        tr = tr.replace(ch, "\\" + ch)
    lines = [f"🎙 {tr}", ""]
    if intent.seller:
        lines.append(f"Хто сказав: *{intent.seller}*")

    if intent.kind == "search":
        lines.append(f"Пошук → `{intent.search_query or '—'}`")
        if not intent.ok:
            lines.append("")
            lines.append(f"❓ {intent.reason}")
            lines.append(
                "Приклад: «пошук 195 на 60 на ер17» / «suchen 225/45 R17 Felgen»"
            )
        return "\n".join(lines)

    if intent.tire_id:
        lines.append(f"Лот: *#{intent.tire_id}*")
        if tire:
            marke = tire.get("marke") or tire.get("felgen_marke") or ""
            cur_preis = str(tire.get("preis") or "—")
            lines.append(
                f"Зараз: {marke} {tire.get('grosse') or ''} · "
                f"{tire.get('status') or '—'} · {cur_preis}"
            )
            if intent.price and str(intent.price) != str(tire.get("preis") or "").strip():
                lines.append(f"Ціна в таблиці *{cur_preis}* → буде *{intent.price}€*")
        else:
            lines.append("⚠️ Цього ID немає в таблиці.")
    if intent.status:
        lines.append(f"Статус → *{status_label_uk(intent.status)}*")
    if intent.price:
        lines.append(f"Ціна → *{intent.price}€*")
    if intent.client:
        lines.append(f"Клієнт → *{intent.client}*")
    if not intent.ok:
        lines.append("")
        lines.append(f"❓ {intent.reason}")
        lines.append(
            "Приклад: «вісімдесят продано сімдесят євро Маркусу» / "
            "«пошук 195 на 60 на ер17»"
        )
    return "\n".join(lines)


def apply_voice_intent(intent: VoiceIntent) -> str:
    from sheets import format_sheet_date, get_tire_by_id, set_status, status_label_uk, update_tire_fields

    if not intent.tire_id:
        return "Немає ID"
    tire = get_tire_by_id(intent.tire_id)
    if not tire:
        return f"#{intent.tire_id} не знайдено"

    updates: dict[str, Any] = {}
    old_preis = str(tire.get("preis") or "").strip()
    if intent.price and str(intent.price) != old_preis:
        updates["preis"] = intent.price
    if intent.client:
        updates["client"] = intent.client
    # Коментар з ГС НЕ пишемо — лише якщо колись буде окремий інтент «коментар …»
    if intent.status == "verkauft":
        updates["verkaufsdatum"] = format_sheet_date()

    ok_fields = update_tire_fields(intent.tire_id, updates) if updates else True
    ok_status = True
    if intent.status:
        ok_status = set_status(intent.tire_id, intent.status)

    bits = [f"✅ #{intent.tire_id} записано"]
    if intent.status:
        bits.append(f"статус *{status_label_uk(intent.status)}*")
    if intent.price and str(intent.price) != old_preis:
        bits.append(f"ціна {old_preis or '—'}→{intent.price}€")
    elif intent.price:
        bits.append(f"ціна без змін ({intent.price}€)")
    if ok_fields and ok_status:
        return " · ".join(bits)
    return f"⚠️ Частково: поля={ok_fields} статус={ok_status}"


def voice_allowed(update: Update) -> bool:
    from config import ALLOWED_USER_IDS, VOICE_CHAT_IDS
    user = update.effective_user
    chat = update.effective_chat
    if user and user.id in ALLOWED_USER_IDS:
        return True
    if chat and VOICE_CHAT_IDS and chat.id in VOICE_CHAT_IDS:
        return True
    return False


def _voice_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("◀️ Меню", callback_data="menu_back"),
    ]])


async def _voice_pipeline(
    ctx: ContextTypes.DEFAULT_TYPE,
    status_msg,
    media,
    seller: str,
    ext: str,
    message_id: int,
) -> None:
    """Транскрипт + розбір у фоні — основний хендлер уже відпустив чат."""
    _ensure_dir()
    src = build_filename(message_id, ext)
    try:
        tg_file = await media.get_file()
        await tg_file.download_to_drive(src)
    except Exception as e:
        logger.error("voice download: %s", e, exc_info=True)
        await status_msg.edit_text(
            f"❌ Не вдалось завантажити ГС: {e}",
            reply_markup=_voice_menu_kb(),
        )
        return

    try:
        text = await asyncio.to_thread(transcribe_file, src)
    except FileNotFoundError:
        await status_msg.edit_text(
            "❌ Немає `ffmpeg`. На Mac: `brew install ffmpeg`, потім перезапусти бота.",
            reply_markup=_voice_menu_kb(),
        )
        return
    except ImportError:
        await status_msg.edit_text(
            "❌ Немає openai-whisper.\n"
            "На Mac:\n"
            "`pip install \"setuptools>=65,<71\" wheel`\n"
            "`pip install --no-build-isolation \"openai-whisper==20240930\"`",
            reply_markup=_voice_menu_kb(),
        )
        return
    except Exception as e:
        logger.error("transcribe: %s", e, exc_info=True)
        await status_msg.edit_text(
            f"❌ Транскрипт не вийшов: {e}",
            reply_markup=_voice_menu_kb(),
        )
        return

    if not text:
        await status_msg.edit_text(
            "❓ Whisper нічого не розібрав. Скажи ближче до мікрофона.",
            reply_markup=_voice_menu_kb(),
        )
        return

    intent = parse_voice_command(text)
    intent.seller = seller

    if intent.kind == "search" and intent.ok and intent.search_query:
        from search_router import smart_search
        header = format_intent(intent, None)
        chunks = await asyncio.to_thread(smart_search, intent.search_query)
        body = chunks[0]
        await status_msg.edit_text(
            f"{header}\n\n{body}",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🔍 Шукати ще", callback_data="menu_find"),
                InlineKeyboardButton("◀️ Меню", callback_data="menu_back"),
            ]]),
        )
        for extra in chunks[1:]:   # довга відповідь (авто + диски + шини) — решту окремими повідомленнями
            try:
                await status_msg.reply_text(extra, parse_mode="Markdown", disable_web_page_preview=True)
            except Exception:
                await status_msg.reply_text(extra.replace("*", "").replace("`", ""))
        return

    tire = None
    if intent.tire_id:
        from sheets import get_tire_by_id
        tire = await asyncio.to_thread(get_tire_by_id, intent.tire_id)

    body = format_intent(intent, tire)
    pending = ctx.application.bot_data.setdefault("voice_pending", {})

    if intent.ok and tire:
        pending[str(status_msg.message_id)] = asdict(intent)
        kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✅ Записати в таблицю", callback_data=f"voice_ok_{status_msg.message_id}"),
                InlineKeyboardButton("❌ Ні", callback_data=f"voice_no_{status_msg.message_id}"),
            ],
            [InlineKeyboardButton("◀️ Меню", callback_data="menu_back")],
        ])
        await status_msg.edit_text(body, parse_mode="Markdown", reply_markup=kb)
        return

    await status_msg.edit_text(body, parse_mode="Markdown", reply_markup=_voice_menu_kb())


async def handle_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not voice_allowed(update):
        return

    msg = update.effective_message
    if not msg:
        return

    media = msg.voice or msg.video_note
    if not media:
        return

    seller = ""
    if update.effective_user:
        seller = (
            update.effective_user.full_name
            or update.effective_user.username
            or str(update.effective_user.id)
        )

    status = await msg.reply_text("🎙 Слухаю у фоні… Можна користуватись меню.")
    ext = "ogg" if msg.voice else "mp4"
    # Не блокуємо інші апдейти — Whisper йде в create_task
    asyncio.create_task(
        _voice_pipeline(ctx, status, media, seller, ext, msg.message_id),
        name=f"voice_{msg.message_id}",
    )


async def voice_confirm_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not voice_allowed(update):
        return
    data = query.data or ""
    mid = data.rsplit("_", 1)[-1]
    pending: dict = ctx.application.bot_data.setdefault("voice_pending", {})
    payload = pending.pop(mid, None)
    if data.startswith("voice_no_"):
        await query.edit_message_text(
            "❌ Не записував.",
            reply_markup=_voice_menu_kb(),
        )
        return
    if not payload:
        await query.edit_message_text(
            "⏱ Ця дія вже не дійсна. Надішли ГС ще раз.",
            reply_markup=_voice_menu_kb(),
        )
        return
    intent = VoiceIntent(**payload)
    result = await asyncio.to_thread(apply_voice_intent, intent)
    await query.edit_message_text(
        format_intent(intent, None) + f"\n\n{result}",
        parse_mode="Markdown",
        reply_markup=_voice_menu_kb(),
    )
