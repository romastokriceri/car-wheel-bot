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
