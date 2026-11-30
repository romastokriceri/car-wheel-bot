"""
vision.py — Аналізатор коліс/шин через Gemini-моделі в OmniRouter.

Архітектура (3 етапи):
  Етап 1 — Gemini Flash читає контактні колажі всіх отриманих фото
            (без response_schema — модель не перестраховується і не ставить null)
  Етап 2 — Gemini Flash парсить текст у JSON за схемою
            (без зображення — швидко, точно, без таймаутів)
  Етап 3 — Python-валідатор + wheel_database lookup:
            • виправляє ET/IS regex
            • узгоджує locher vs pcd
            • якщо pcd=null але є locher+zoll → шукає кандидатів у wheel_database

  Обидва запити до OmniRouter виконуються через asyncio.to_thread (щоб HTTP
  виклик не блокував event loop бота) і мають повторні спроби при
  тимчасових помилках API (504/503/500/429). Якщо Етап 2 остаточно провалюється
  після повторів — результат Етапу 1 НЕ викидається: спрацьовує regex-фолбек,
  який витягує ET/PCD/locher/zoll прямо з вільного тексту.

  analyze_tire_photo_pro() — те саме через модель вищої якості (повільніше, зате точніше).
  Викликається вручну через кнопку "🧠 Передумати Pro" в боті.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import io
from typing import Any

from openai import OpenAI, APIConnectionError, APITimeoutError, InternalServerError, RateLimitError
from PIL import Image, ImageOps

from config import (AI_API_KEY, AI_BASE_URL, MAX_VISION_PHOTOS, VISION_COLLAGE,
                    VISION_MODEL, VISION_PRO_MODEL, VISION_PARSE_MODEL)

logger = logging.getLogger(__name__)

_client = OpenAI(api_key=AI_API_KEY or "missing", base_url=AI_BASE_URL, timeout=300)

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
                "3) PCD і DIA визначай ТІЛЬКИ якщо вони вибиті/надруковані на фото як цифри. "
                "НЕ виводь PCD/DIA з KBA-номера або OEM-номера за пам'яттю чи здогадкою — "
                "ти не маєш доступу до бази відповідності KBA→specs, і будь-яка така відповідь "
                "буде вигадкою. KBA/OEM-номер просто зафіксуй як сирий текст (Крок 2), "
                "PCD/DIA лишаються null, якщо не вибиті буквально на металі. "
                "Якщо нічого не вибито — пиши 'PCD/DIA не вибиті на фото, ставлю null'."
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
            "description": "Попередня підказка сезону. null, якщо фото не дає достатньо даних для розрізнення.",
        },
        "saison_confidence": {
            "type": "string", "nullable": True,
            "enum": ["high", "medium", "low"],
            "description": "Якість видимих доказів, не ймовірність: high=чіткий прямий напис сезону; medium=читабельна модель/маркування без однозначного прямого напису; low=лише малюнок протектора або нечітке фото.",
        },
        "saison_evidence": {
            **_NULLABLE_STR,
            "description": "Коротко назви тільки видимі ознаки, що підтримують підказку або не дозволяють визначити сезон (напр. 'чітко видно ALL SEASON', 'видно 3PMSF, але це не розрізняє зимову та всесезонну').",
        },
        "profil_mm": {**_NULLABLE_STR, "description": "Залишок протектора: одне ціле натуральне число в мм (наприклад '6'), без десяткових значень і діапазонів. Якщо точно не видно — null."},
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
                "Позитивна ціла кількість окремих шин/дисків: спершу бери явно написану "
                "кількість на картці (зокрема цифру біля стрілки), не плутай з ID, розміром "
                "чи DOT. Якщо її немає, порахуй лише коли весь комплект одночасно чітко "
                "видно на одному фото. Не додавай предмети з різних ракурсів. Інакше null."
            ),
        },
        "quantity_source": {
            "type": "string", "nullable": True,
            "enum": ["card", "visual"],
            "description": "card — число на картці/біля стрілки; visual — окремі предмети пораховані на одному фото; null якщо кількість невідома.",
        },
        "label_photo_indices": {
            **_NULLABLE_STR,
            "description": "Номери фото (від 1, у початковому порядку), на яких головним об'єктом є етикетка/картка/стікер і які не слід завантажувати в галерею товару. Формат '2,4'; null якщо таких фото немає.",
        },

        # ── Поля для ДИСКА (type=felge) ───────────────────────────────────────
        "pcd": {
            **_NULLABLE_STR,
            "description": (
                "Розболтовка. ТІЛЬКИ якщо вибита на фото буквально (не з KBA/OEM за пам'яттю). "
                "ОБОВ'ЯЗКОВО: число перед 'x' = кількість отворів з Кроку 1. "
                "Не вибито на металі → null."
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
            "description": "DIA центрального отвору. ТІЛЬКИ якщо вибито на фото буквально (не з KBA/OEM за пам'яттю) → інакше null",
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
                "saison_confidence": {
                    "type": "string", "nullable": True,
                    "enum": ["high", "medium", "low"],
                },
                "saison_evidence": _NULLABLE_STR,
                "profil_mm": {
                    **_NULLABLE_STR,
                    "description": "Одне ціле натуральне число міліметрів; якщо точно не видно — null.",
                },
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

_SCHEMA_PROMPT = "Return only a JSON object matching this JSON Schema exactly:\n" + json.dumps(_RESPONSE_SCHEMA, ensure_ascii=False)

# Крок 1: вільний аналіз без схеми — модель нічого не боїться
# Підтримує набір будь-якого розміру; великі набори розбиваються на колажі по 4
_PROMPT_VISION = """\
Ти — технічний експерт з автомобільних дисків та шин.
Тобі надано {n} фото одного і того ж колеса/шини з різних ракурсів{collage_note}.
Зістав усі кадри разом і розкажи ВСЕ що бачиш.
Нумеруй вихідні фото від 1 у порядку отримання. Якщо це колаж-сітка, індекси йдуть
зліва направо, згори вниз. Окремо вкажи номери кадрів, де головний об'єкт —
картка/етикетка/стікер, а не фото самого товару: такі кадри потрібні для OCR,
але їх не треба завантажувати в галерею товару. Якщо етикетка лише невелика
частина повноцінного фото товару — не позначай цей кадр.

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
- Кількість: спершу шукай явне позначення на картці/бирці ("4 шт", "2x",
  "к-сть: 4"), особливо цифру біля намальованої стрілки. Не сплутай її з ID,
  розміром шини, DOT чи технічними числами. Якщо позначення немає, порахуй
  окремі шини/диски, уважно переглянувши весь кадр від краю до краю. Якщо кадр
  горизонтальний/панорамний, перевір усю ширину й порахуй кожне колесо окремо;
  не вважай кілька коліс поруч одним колесом.
  Кілька ракурсів одного предмета — це одна шина, не складай кількість між фото.
  Одне видиме колесо на фото означає кількість 2. Якщо точну кількість встановити
  не можеш — поверни null.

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
- Сезон як ПОПЕРЕДНЮ ПІДКАЗКУ за сукупністю доказів, окремо зазнач якість доказів і коротку видиму підставу
- Індекси навантаження та швидкості
- Залишок протектора profil_mm: тільки одне ціле число міліметрів (наприклад 6), ніколи не повертай діапазон чи десяткове число; якщо значення не видно — null

ВАЖЛИВО ДЛЯ СЕЗОНУ — НЕ ВГАДУЙ:
- Найсильніші фото-докази: чіткий напис на самій шині або її оригінальній етикетці
  WINTER / WINTER TYRE, SUMMER / SUMMER TYRE, ALL SEASON / ALL WEATHER / 4SEASON.
  Збережи дослівний напис у saison_evidence; прямий чіткий напис дає high.
- Розбірливо видимі бренд і повна модель можуть бути корисними для перевірки в
  каталозі виробника, але не класифікуй модель за пам'яттю чи здогадом. Якщо прямої
  сезонної позначки немає, така підказка максимум medium і назви точну модель як доказ.
- 3PMSF (гора зі сніжинкою) підтверджує проходження вимог для снігових умов, але
  сам по собі НЕ відрізняє спеціальну зимову шину від всесезонної/всепогодної.
- M+S / M&S саме по собі НЕ розрізняє зиму та всесезонну шину й не є достатнім
  для вибору сезону. Якщо це єдина ознака — saison=null, впевненість low, поясни це.
- Малюнок протектора — слабка ознака. Можна дати лише low-підказку, якщо малюнок
  видно чітко; не роби висновок тільки за симетрією, ламелями чи глибиною протектора.
- Відсутність видимої сніжинки чи M+S НЕ означає літо. Якщо фото темне, брудне,
  обрізане або боковина нечітка — saison=null, впевненість low, попроси фото боковини.
- Розмір, DOT, індекси швидкості/навантаження та пора року з контексту не визначають сезон.
- confidence описує якість доказів, а не статистичну ймовірність правильності.
- saison_evidence — одне коротке речення про те, що реально видно. Не показуй покрокові
  міркування. Якщо saison=null, поясни, яких даних бракує або чому ознаки неоднозначні.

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
- dia: null, якщо в тексті немає буквально вибитого числа діаметра ЦО (не виводь з KBA/OEM-номера)
- type: "felge" якщо тільки диск, "reifen" якщо тільки шина, "komplett" якщо обидва разом
- saison: лише попередня підказка за правилами сезонної класифікації з фотоопису; null при неоднозначності
- saison_confidence: "high" / "medium" / "low" за якістю доказів, не відсоток; null якщо нема доказів
- saison_evidence: коротка видима підстава або пояснення неоднозначності; не вигадуй маркування
- id: ID з картки/бирки в кадрі, тільки цифри, null якщо картки не було
- quantity: явна кількість на картці (включно з цифрою біля стрілки) або точний підрахунок повного набору в одному кадрі; одна позитивна ціла цифра, інакше null
- quantity_source: "card" для позначки на картці/біля стрілки, "visual" для підрахунку на одному кадрі, null якщо quantity=null
- label_photo_indices: індекси фото, де основний кадр — етикетка/картка/стікер, через кому (наприклад "2,4"); нумерація від 1 у початковому порядку, null якщо немає
- profil_mm: тільки одне натуральне ціле число міліметрів; діапазони (наприклад 6-7) і десяткові значення не повертай, якщо точного цілого значення немає — null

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

    # У картці та таблиці профіль зберігаємо одним натуральним числом у мм.
    # Діапазон/десяткове значення не округлюємо навмання — просимо уточнити.
    for tire_data in (data, data.get("reifen")):
        if not isinstance(tire_data, dict) or tire_data.get("profil_mm") is None:
            continue
        match = re.fullmatch(r"\s*(\d+)\s*(?:mm|мм)?\s*", str(tire_data["profil_mm"]), re.IGNORECASE)
        depth = int(match.group(1)) if match else 0
        tire_data["profil_mm"] = str(depth) if depth > 0 else None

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
    image = ImageOps.exif_transpose(image)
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

_RETRYABLE_EXC = (APIConnectionError, APITimeoutError, InternalServerError, RateLimitError)


async def _call_model_with_retry(
    model: str,
    contents: str | list,
    *,
    generation_config,
    timeout: int,
    retries: int = 1,
    backoff: float = 2.0,
):
    """
    Викликає OmniRouter через asyncio.to_thread, щоб синхронний HTTP-запит
    не блокував event loop бота.

    При тимчасових помилках API повторює виклик до `retries` разів з
    лінійним backoff (2с, 4с, 6с...).
    """
    last_exc: Exception | None = None
    for attempt in range(1, retries + 2):
        try:
            kwargs = {"model": model, "messages": [{"role": "user", "content": contents}],
                      "temperature": generation_config.get("temperature", 0.1)}
            if generation_config.get("json"):
                kwargs["response_format"] = {"type": "json_object"}
            return await asyncio.to_thread(_client.chat.completions.create, **kwargs, timeout=timeout)
        except _RETRYABLE_EXC as e:
            last_exc = e
            if attempt <= retries:
                wait = backoff * attempt
                logger.warning(
                    "%s: спроба %d/%d не вдалась (%s) — повтор через %.1fс",
                    model, attempt, retries + 1, type(e).__name__, wait,
                )
                await asyncio.sleep(wait)
            else:
                logger.error(
                    "%s: усі %d спроб(и) провалились (%s)",
                    model, retries + 1, type(e).__name__,
                )
    raise last_exc


# ── Внутрішній pipeline ───────────────────────────────────────────────────────

async def _run_pipeline(photos_raw: list[bytes], vision_model: str) -> dict:
    """
    Спільний двоетапний pipeline для Flash і Pro.
    Етап 1 — vision_model аналізує зображення → вільний текст
    Етап 2 — _model_parse парсить текст → JSON

    Якщо Етап 2 остаточно провалюється після повторів — спрацьовує
    regex-фолбек (_fallback_parse_from_text), щоб не втрачати вже отриманий
    результат Етапу 1.
    """
    n_src = len(photos_raw)
    can_collage = VISION_COLLAGE and n_src > 1 and "pro" not in vision_model.lower()
    use_grouped_collages = can_collage and n_src > 6   # 7+ кадрів → кілька колажів по 4, щоб маркування лишалися читабельними
    use_collage = can_collage and not use_grouped_collages   # 2–6 кадрів → один адаптивний колаж
    if use_grouped_collages:
        from image_processor import compose_vision_contact_sheet
        groups = [photos_raw[i:i + 4] for i in range(0, n_src, 4)]
        sheets = await asyncio.gather(*[
            asyncio.to_thread(compose_vision_contact_sheet, group)
            for group in groups
        ])
        images = await asyncio.gather(*[
            asyncio.to_thread(_enhance_for_ocr, Image.open(io.BytesIO(sheet)))
            for sheet in sheets
        ])
        ranges = []
        for i, group in enumerate(groups):
            first = i * 4 + 1
            last = first + len(group) - 1
            ranges.append(f"колаж {i + 1}: фото {first}–{last}")
        collage_note = (
            f" ({len(groups)} окремих колажів по максимум 4 фото: "
            f"{'; '.join(ranges)}. У кожному колажі нумерація клітинок зліва направо, згори вниз.)"
        )
        logger.info("Vision: %d фото у %d колажах по 4 (%s)", n_src, len(groups), vision_model)
    elif use_collage:
        from image_processor import collage_grid, compose_vision_contact_sheet
        sheet = await asyncio.to_thread(compose_vision_contact_sheet, photos_raw)
        images = [await asyncio.to_thread(_enhance_for_ocr, Image.open(io.BytesIO(sheet)))]
        _cols, _rows = collage_grid(n_src)
        collage_note = (
            f" (усі {n_src} кадри зведені в ОДИН колаж-сітку {_cols}×{_rows}; читай кожну клітинку окремо)"
        )
        logger.info("Vision: колаж з %d фото → 1 зображення (%s)", n_src, vision_model)
    else:
        enhanced = await asyncio.gather(*[
            asyncio.to_thread(_enhance_for_ocr, Image.open(io.BytesIO(b)))
            for b in photos_raw
        ])
        images = list(enhanced)
        collage_note = ""
        logger.info("Vision: аналіз %d фото (модель: %s)", n_src, vision_model)

    n = n_src
    prompt_vision = _PROMPT_VISION.format(n=n, collage_note=collage_note)
    timeout = 300 if "pro" in vision_model.lower() else 90
    image_content = [{"type": "text", "text": prompt_vision}]
    for image in images:
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=92)
        import base64
        image_content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")}})
    resp1 = await _call_model_with_retry(
        vision_model,
        image_content,
        generation_config={"temperature": 0.2},
        timeout=timeout,
        retries=1,
    )
    raw_text = resp1.choices[0].message.content or ""
    logger.info("=== VISION RAW TEXT ===\n%s\n======================", raw_text)

    # Етап 2: парсинг тексту в JSON (дешевий виклик — без картинок, 2 повтори)
    parse_prompt = _PROMPT_PARSE.format(raw_text=raw_text)
    try:
        resp2 = await _call_model_with_retry(
            VISION_PARSE_MODEL,
            _SCHEMA_PROMPT + "\n\n" + parse_prompt,
            generation_config={"temperature": 0.1, "json": True},
            timeout=45,
            retries=2,
        )
        data = json.loads(resp2.choices[0].message.content or "{}")
    except Exception as e:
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

    raw_label_indices = data.get("label_photo_indices")
    if isinstance(raw_label_indices, list):
        label_tokens = [str(value) for value in raw_label_indices]
    else:
        label_tokens = re.findall(r"\d+", str(raw_label_indices or ""))
    data["label_photo_indices"] = sorted({
        int(token) for token in label_tokens
        if token.isdigit() and 1 <= int(token) <= n_src
    })

    # ── ID картки та кількість — нормалізуємо тут, до розгалуження за типом,
    #    бо стосуються всього фото-сету, а не конкретно шини чи диска ─────────
    raw_id = data.get("id")
    if raw_id is not None and str(raw_id).strip().lstrip("#").isdigit():
        data["id"] = str(raw_id).strip().lstrip("#").zfill(4)
    else:
        data["id"] = None

    raw_qty = data.get("quantity")
    qty_match = re.fullmatch(r"\s*(\d+)\s*(?:шт(?:ук[аи]?)?|pcs?|x)?\s*", str(raw_qty or ""), re.IGNORECASE)
    if qty_match and int(qty_match.group(1)) > 0:
        data["quantity"] = str(int(qty_match.group(1)))
        if data.get("quantity_source") not in ("card", "visual"):
            data["quantity_source"] = None
    else:
        data["quantity"] = None
        data["quantity_source"] = None

    # Одне видиме колесо означає пару; невідома кількість — комплект із 4.
    quantity = int(data["quantity"]) if data["quantity"] else None
    source = data.get("quantity_source")
    if quantity == 1 and source != "card":
        data["quantity"] = "2"
        data["quantity_source"] = "visual"
    elif quantity in (1, 2) or (quantity and source == "card"):
        data["quantity"] = str(quantity)
    else:
        data["quantity"] = "4"
        data["quantity_source"] = None

    logger.info("Vision: id=%s normalized quantity=%s (source=%s)", data["id"], data["quantity"], data.get("quantity_source"))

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
    Швидкий аналіз через налаштовану Gemini Flash (за замовчуванням).
    Приймає будь-яку кількість фото. Великі набори аналізуються колажами по 4.
    Повертає dict з _type або {} при помилці.
    """
    photos_raw = [photo_bytes] if isinstance(photo_bytes, bytes) else list(photo_bytes[:MAX_VISION_PHOTOS])
    try:
        return await _run_pipeline(photos_raw, VISION_MODEL)
    except json.JSONDecodeError as e:
        logger.error("Vision JSON parse error: %s", e)
        return {}
    except Exception as e:
        logger.error("Vision global error: %s", e, exc_info=True)
        return {}


async def analyze_tire_photo_pro(photo_bytes: bytes | list[bytes]) -> dict:
    """
    Точний аналіз через налаштовану модель вищої якості (повільно, ~1–3 хв).
    Викликається вручну через кнопку '🧠 Передумати Pro'.
    """
    photos_raw = [photo_bytes] if isinstance(photo_bytes, bytes) else list(photo_bytes[:MAX_VISION_PHOTOS])
    try:
        return await _run_pipeline(photos_raw, VISION_PRO_MODEL)
    except json.JSONDecodeError as e:
        logger.error("Vision Pro JSON parse error: %s", e)
        return {}
    except Exception as e:
        logger.error("Vision Pro global error: %s", e, exc_info=True)
        return {}


# ── Форматери для Telegram ─────────────────────────────────────────────────────

def _v(data: dict, key: str, fallback: str = "—") -> str:
    val = data.get(key)
    text = str(val) if val not in (None, "", "null") else fallback
    for ch in ("*", "_", "`", "["):
        text = text.replace(ch, "\\" + ch)
    return text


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
