"""
search_router.py
────────────────
Єдиний розумний пошук для бота та голосу. Замість окремих «Пошук» і
«Диски / авто / ID» — одна точка входу smart_search(query):

  1. ID лота (`0123`)                      → картка лота
  2. параметри диска (`5x112 ET40 R18`)    → які авто підходять + диски зі складу
  3. авто (`Golf 7`, `Fiat Panda`)         → довідкові дані з бази, потім ДИСКИ зі складу,
                                             потім ШИНИ зі складу (за типовими розмірами авто)
  4. усе інше (розмір, марка, сезон…)      → суворий пошук по складу (макс. 10 лотів)

Повертає список Markdown-повідомлень (кожне < ліміту Telegram).
"""
from __future__ import annotations

import logging
import re

from sheets import (
    _FELGEN_QUERY_WORDS,
    _SAISON_ALIASES,
    _STATUS_ALIASES,
    _is_unavailable,
    _md_escape,
    _normalize_felgen_row,
    canon_status,
    find_tires_for_sizes,
    format_find_results,
    format_lot_line,
    get_felgen_stock,
    search_tires,
)
from wheel_database import (
    WheelSpec,
    format_fitment_report,
    parse_wheel_string,
    search_by_car,
)

logger = logging.getLogger(__name__)

TG_LIMIT = 3800          # запас до 4096 символів Telegram
MAX_CARS = 4             # скільки авто показуємо детально
MAX_SECTION = 8          # скільки лотів у секції (диски / шини)

# Слова, що самі по собі не є назвою авто
_GENERIC_WORDS = frozenset({
    "шини", "шина", "reifen", "tires", "tyres", "tire", "tyre", "авто", "машина", "машини",
    "car", "cars", "для", "for", "під", "на", "auf", "und",
})

_NOT_FOUND = (
    "❌ *Нічого не знайдено:* `{q}`\n\n"
    "Спробуй: розмір `205/55 R16`, марку, ID `0123`, авто `Golf 7` "
    "або параметри диска `5x112 ET40 R18`.\n"
    "_Якщо авто нема в базі — напиши модель, додамо._"
)


# ── Допоміжне ────────────────────────────────────────────────────────────────

def _chunks(text: str, limit: int = TG_LIMIT) -> list[str]:
    """Ріже довгий текст на повідомлення по межах абзаців (потім рядків)."""
    if len(text) <= limit:
        return [text]
    out: list[str] = []
    cur = ""
    for para in text.split("\n\n"):
        pieces = [para]
        if len(para) > limit:                      # дуже довгий абзац — ріжемо по рядках
            pieces = para.split("\n")
        for piece in pieces:
            sep = "\n\n" if piece is para else "\n"
            if cur and len(cur) + len(sep) + len(piece) > limit:
                out.append(cur)
                cur = piece
            else:
                cur = f"{cur}{sep}{piece}" if cur else piece
    if cur:
        out.append(cur)
    return out


def _is_car_query(raw: str) -> bool:
    """Чи схоже на назву авто: є слова з літер (≥3), що не є розміром/сезоном/статусом."""
    if re.search(r"\d{3}\s*/\s*\d{2}", raw):       # розмір шини
        return False
    words = re.findall(r"[^\W\d_]{3,}", raw.lower())
    stop = set(_SAISON_ALIASES) | set(_STATUS_ALIASES) | set(_FELGEN_QUERY_WORDS) | _GENERIC_WORDS
    return any(w not in stop for w in words)


def _to_float(value) -> float | None:
    try:
        return float(str(value).replace(",", ".").strip())
    except (TypeError, ValueError):
        return None


def _section(title: str, items: list[dict], empty: str) -> str:
    if not items:
        return f"{title}\n_{empty}_"
    parts = [f"{title} — {len(items)}"] + [format_lot_line(i) for i in items[:MAX_SECTION]]
    if len(items) > MAX_SECTION:
        parts.append(f"_…ще {len(items) - MAX_SECTION}. Уточни запит._")
    return "\n\n".join(parts)


def _car_block(spec: WheelSpec) -> str:
    zolls = ", ".join(f"R{z}" for z in spec.zoll)
    lines = [
        f"🚗 *{_md_escape(spec.model)}*",
        f"PCD `{spec.pcd}` · DIA `{spec.dia}` · ET `{spec.et_min}–{spec.et_max}` · {zolls}",
        "🛞 Шини: " + (", ".join(spec.tires) if spec.tires else "_розміри ще не внесені_"),
    ]
    if spec.notes:
        lines.append(f"_{_md_escape(spec.notes)}_")
    return "\n".join(lines)


# ── Що зі складу підходить під авто ──────────────────────────────────────────

def _felgen_for_specs(specs: list[WheelSpec]) -> list[dict]:
    """
    Диски зі складу, що підходять хоча б під одну з моделей: PCD точно, ET ±5 від діапазону,
    Zoll зі списку, DIA диска не менший за ступицю (інакше не сяде). Продані — ні.
    Один читаний лист на всі моделі (щоб не впиратись у ліміти Google API).
    """
    stock = get_felgen_stock()
    seen: set[str] = set()
    out: list[dict] = []
    for f in stock:
        norm = _normalize_felgen_row(f)
        fid = norm.get("id", "")
        if not fid or fid in seen or _is_unavailable(norm):
            continue
        f_pcd = str(f.get("PCD", "")).strip().lower()
        f_et = _to_float(f.get("ET"))
        f_zoll = _to_float(f.get("Zoll"))
        f_dia = _to_float(f.get("DIA") or f.get("Dia"))
        for spec in specs:
            if f_pcd != spec.pcd.lower():
                continue
            if f_et is None or not (spec.et_min - 5 <= f_et <= spec.et_max + 5):
                continue
            if f_zoll is None or int(f_zoll) not in spec.zoll:
                continue
            if f_dia is not None and f_dia < spec.dia - 0.3:
                continue
            seen.add(fid)
            out.append(norm)
            break
    rank = {"lager": 0, "": 1, "pending": 1, "grau": 2}
    out.sort(key=lambda t: rank.get(canon_status(t.get("status", "")), 3))
    return out


def _car_answer(raw: str, specs: list[WheelSpec], exact: bool, stock_hits: list[dict]) -> list[str]:
    safe = _md_escape(raw)
    if exact:
        parts = [f"🚗 *Авто:* `{safe}`"]
    else:
        parts = [f"🤔 *Точного збігу для* `{safe}` *нема. Можливо, ти мав на увазі:*"]

    if len(specs) > MAX_CARS:
        names = "\n".join(f"• {_md_escape(s.model)}" for s in specs[:15])
        more = f"\n_…ще {len(specs) - 15}_" if len(specs) > 15 else ""
        parts.append(f"Знайшов {len(specs)} моделей — уточни, яку саме:\n{names}{more}")
        fit_ids: set[str] = set()
    else:
        # 1) спочатку табличні (довідкові) дані
        parts.extend(_car_block(s) for s in specs)
        # 2) потім те, що підходить зі складу: спочатку диски, потім шини
        disks = _felgen_for_specs(specs)
        sizes = [t for s in specs for t in s.tires]
        tires = find_tires_for_sizes(sizes) if sizes else []
        parts.append(_section("🔩 *Диски зі складу, що підходять*", disks, "підходящих дисків на складі нема"))
        if sizes:
            parts.append(_section("🛞 *Шини зі складу (за розмірами авто)*", tires, "підходящих шин на складі нема"))
        else:
            parts.append("🛞 *Шини зі складу*\n_Для цього авто ще не внесені розміри шин._")
        fit_ids = {str(t.get("id", "")) for t in disks + tires}

    extra = [t for t in stock_hits if str(t.get("id", "")) not in fit_ids]
    if extra:
        parts.append(_section("📦 *Також збіги по складу за запитом*", extra, ""))

    parts.append("_Розміри шин — типові; звір з наліпкою на стійці/техпаспортом._")
    return _chunks("\n\n".join(parts))


def _wheel_params_answer(raw: str, parsed: dict) -> list[str]:
    pcd, et = parsed["pcd"], parsed["et"]
    zoll = parsed.get("zoll", 17)
    report = format_fitment_report(pcd, et, zoll, parsed.get("dia"))
    stock = get_felgen_stock()
    zlist = {int(parsed["zoll"])} if "zoll" in parsed else set(range(13, 24))
    hits: list[dict] = []
    for f in stock:
        norm = _normalize_felgen_row(f)
        if not norm.get("id") or _is_unavailable(norm):
            continue
        f_et, f_zoll = _to_float(f.get("ET")), _to_float(f.get("Zoll"))
        if str(f.get("PCD", "")).strip().lower() != pcd.lower():
            continue
        if f_et is None or abs(f_et - et) > 5:
            continue
        if f_zoll is None or int(f_zoll) not in zlist:
            continue
        hits.append(norm)
    # Спочатку диски зі складу (це найцінніше), потім довгий список авто, до яких підходить
    parts = [_section("🔩 *Диски зі складу з такими параметрами*", hits, "таких дисків на складі нема"), report]
    return _chunks("\n\n".join(parts))


# ── Головна функція ──────────────────────────────────────────────────────────

def smart_search(query: str) -> list[str]:
    raw = (query or "").strip()
    if not raw:
        return [
            "🔍 Введи запит: розмір `205/55 R16`, ID `0123`, марку, авто `Golf 7` "
            "або параметри диска `5x112 ET40 R18`."
        ]

    # 1) ID
    id_q = raw.lstrip("#").strip()
    if id_q.isdigit() and len(id_q) <= 4:
        return _chunks(format_find_results(raw))

    # 2) параметри диска (PCD + ET обов'язкові)
    parsed = parse_wheel_string(raw)
    if parsed:
        return _wheel_params_answer(raw, parsed)

    # 3) авто та/або склад
    stock_hits = search_tires(raw)
    specs: list[WheelSpec] = []
    exact = False
    if _is_car_query(raw):
        try:
            specs, exact = search_by_car(raw)
        except Exception as e:
            logger.error("search_by_car('%s'): %s", raw, e, exc_info=True)

    if specs and exact:
        return _car_answer(raw, specs, True, stock_hits)
    if stock_hits:
        return _chunks(format_find_results(raw, stock_hits))
    if specs:                                    # лише нечіткий збіг по авто
        return _car_answer(raw, specs[:3], False, [])
    return [_NOT_FOUND.format(q=_md_escape(raw))]
