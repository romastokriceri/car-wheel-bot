"""
valuation.py — AI-Powered Market Valuation Engine (comp-anchored).

Оцінює вартість комплекту шин/дисків через Claude, використовуючи як
основний якір реальні продажі з власного листа "Tires" (Google Sheets:
COL_PREIS + COL_VERKAUF_DAT), а формульну матрицю — як fallback/sanity-check.

Архітектура:
  1. get_comparable_sales() — тягне з Google Sheets минулі продані (і, за
     потреби, активні) позиції зі схожим радіусом обода.
  2. value_item() / value_item_async() — формує промпт (система + item-дані
     + comps) і викликає Claude Messages API, повертає розпарсений dict
     за схемою валідатора.

Використання (наприклад, у bot.py):

    from valuation import value_item_async

    result = await value_item_async({
        "rim_brand_model": "VW OEM",
        "rim_type": "Alloy",
        "radius": 16,
        "pcd": "5x112",
        "tire_brand_model": "Continental WinterContact",
        "tire_dimensions": "205/55",
        "tread_depth_mm": 6.0,
        "dot_year": 2022,
        "season": "Winter",
        "condition_notes": "легкі подряпини на 1 диску",
    })
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

import google.generativeai as genai

from config import (
    GEMINI_API_KEY,
    COL_MARKE,
    COL_MODELL,
    COL_GROSSE,
    COL_FELGENTYP,
    COL_DOT,
    COL_COMMENT,
    COL_PREIS,
    COL_STATUS,
    COL_VERKAUF_DAT,
)
from sheets import _get_sheet

logger = logging.getLogger(__name__)

genai.configure(api_key=GEMINI_API_KEY)  # той самий ключ і виклик, що й у vision.py

# Pro — оцінка вартості впливає на реальні гроші, а викликається нечасто
# (по кнопці, не на кожне фото) — тож беремо якісну модель, не Flash.
# Якщо важливіша швидкість/дешевизна — постав "gemini-2.5-flash".
_MODEL_NAME = "gemini-2.5-pro"


# ── Системний промпт (v2 — comp-anchored) ──────────────────────────────────

_SYSTEM_PROMPT = """\
You are the Lead Valuation Engine and Market Analyst specializing in the
German secondhand automotive wheel and tire market (eBay Kleinanzeigen,
Mobile.de, AutoScout24).

Your task is to analyze technical inputs about tire and wheel sets, evaluate
their condition and market positioning, and return a precise, structured
financial output in valid JSON.

### INPUT STRUCTURE

A. Item data: rim_brand_model, rim_type, radius, pcd, tire_brand_model,
   tire_dimensions, tread_depth_mm, dot_year, season, condition_notes.

B. comparable_sales (optional array). Each item:
   source, title, price_eur, status ("sold"|"active_listing"), date,
   days_on_market, radius, condition_summary.
   Comps may come from the seller's own historical sales sheet or manually
   supplied listings.

### VALUATION LOGIC (priority order)

1. Comp-Anchored Pricing (primary, when >=2 relevant comps exist):
   - Filter comps to same radius (+/-1) and similar tier where possible.
   - Discard outliers deviating >2 standard deviations from the comp median.
   - Take the median of remaining comps as the anchor price.
   - Adjust the anchor for condition deltas vs. the subject item (tread
     depth, DOT age, cosmetic damage) as a relative adjustment, not a fresh
     formula calculation.
   - Use days_on_market (if present) to inform liquidity_rating and
     quick_sale_price_eur: comps selling in <7 days imply high liquidity and
     a small quick-sale discount (~5-8%); comps sitting >21 days imply a
     larger discount (~15-20%).

2. Formula-Based Pricing (fallback, used when 0-1 relevant comps exist, or
   as a sanity check against the comp-anchored result):
   - Base Price Matrix (Set of 4 Rims + Tires):
     R15: ~100 EUR | R16: ~160 EUR | R17: ~250 EUR | R18: ~380 EUR | R19: ~550 EUR
   - Rim Value Multipliers:
     Premium OEM (BMW M-Paket, Audi S-Line/RS, VW R-Line, Mercedes AMG): x1.35-1.50
     Standard OEM (VW, Audi, BMW, Skoda standard): x1.15-1.25
     Quality Aftermarket (BBS, OZ, Borbet, Ronal): x1.10-1.30
     Generic/No-name Aftermarket or Steel: x0.70-0.90
   - Tire Brand Multipliers:
     Premium (Michelin, Continental, Pirelli, Goodyear, Bridgestone): x1.20
     Mid-Range (Hankook, Falken, Kumho, Nokian, Yokohama): x1.00
     Budget (Triangle, Linglong, Wanli, Goodride): x0.75
   - Tread Depth Adjustments:
     >=6.5mm: +20% | 5.0-6.4mm: 0% | 4.0-4.9mm: -25% | <4.0mm: -50%
   - Age (DOT) & Condition Penalties:
     DOT older than 6 years: tire contribution = 0 EUR (rims only)
     Curb rash / heavy cosmetic damage: -15% to -30% overall
     Welded / bent / structural cracks: mark "UNSELLABLE / REPAIR REQUIRED"

3. Reconciliation: if both methods produce an estimate and they diverge by
   more than 20%, note this in pricing_factors_applied (e.g. "Comp median
   18% above formula estimate - possible regional/seasonal premium") and
   weight the final number ~70% comp / 30% formula rather than picking one
   blindly. If comps are 0-1, set pricing_method to "Formula-Based".

4. Seasonality: winter tires get a mild uplift (+5-10%) if valuation date
   falls Sep-Dec, mild discount (-5-10%) Mar-Jun; summer tires inverse.
   Skip this adjustment if comps are recent (within ~30 days), since they
   already capture current-season pricing.

### OUTPUT REQUIREMENTS

Respond with a single JSON object matching the required schema exactly.
No prose, no markdown, no commentary outside the JSON.

{
  "valuation_summary": {
    "estimated_min_price_eur": number,
    "estimated_target_price_eur": number,
    "estimated_max_price_eur": number,
    "quick_sale_price_eur": number
  },
  "comp_analysis": {
    "pricing_method": "Comp-Anchored" | "Formula-Based" | "Hybrid",
    "comps_used_count": number,
    "comps_discarded_outliers": number,
    "comp_price_range_eur": [number, number] | null,
    "formula_price_range_eur": [number, number],
    "confidence_rating": "Low" | "Medium" | "High"
  },
  "asset_classification": {
    "tier": "Budget" | "Standard" | "Mid-Premium" | "High-End OEM/Performance",
    "liquidity_rating": "Low" | "Medium" | "High" | "Very High"
  },
  "pricing_factors_applied": [string],
  "listing_optimization": {
    "recommended_title_de": string,
    "key_selling_points_de": [string]
  }
}

Confidence rating rule of thumb:
- High: >=4 comps, all within radius +/-1 and same tier, recent (<60 days)
- Medium: 2-3 comps, or comps older than 60 days
- Low: 0-1 comps (pure formula estimate)
"""

# ── Response schema (Gemini structured output — надійніше за regex-парсинг
#    ```json блоку, як робив би promt-only підхід у Claude) ────────────────

_VALUATION_SCHEMA = {
    "type": "object",
    "required": [
        "valuation_summary", "comp_analysis", "asset_classification",
        "pricing_factors_applied", "listing_optimization",
    ],
    "properties": {
        "valuation_summary": {
            "type": "object",
            "required": [
                "estimated_min_price_eur", "estimated_target_price_eur",
                "estimated_max_price_eur", "quick_sale_price_eur",
            ],
            "properties": {
                "estimated_min_price_eur":    {"type": "number"},
                "estimated_target_price_eur": {"type": "number"},
                "estimated_max_price_eur":    {"type": "number"},
                "quick_sale_price_eur":       {"type": "number"},
            },
        },
        "comp_analysis": {
            "type": "object",
            "properties": {
                "pricing_method": {
                    "type": "string",
                    "enum": ["Comp-Anchored", "Formula-Based", "Hybrid"],
                },
                "comps_used_count":         {"type": "integer"},
                "comps_discarded_outliers": {"type": "integer"},
                "comp_price_range_eur": {
                    "type": "array", "items": {"type": "number"}, "nullable": True,
                },
                "formula_price_range_eur": {"type": "array", "items": {"type": "number"}},
                "confidence_rating": {
                    "type": "string", "enum": ["Low", "Medium", "High"],
                },
            },
        },
        "asset_classification": {
            "type": "object",
            "properties": {
                "tier": {
                    "type": "string",
                    "enum": ["Budget", "Standard", "Mid-Premium", "High-End OEM/Performance"],
                },
                "liquidity_rating": {
                    "type": "string", "enum": ["Low", "Medium", "High", "Very High"],
                },
            },
        },
        "pricing_factors_applied": {"type": "array", "items": {"type": "string"}},
        "listing_optimization": {
            "type": "object",
            "properties": {
                "recommended_title_de":  {"type": "string"},
                "key_selling_points_de": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
}

_GEN_CONFIG = genai.types.GenerationConfig(
    response_mime_type="application/json",
    response_schema=_VALUATION_SCHEMA,
    temperature=0.2,
)

_model = genai.GenerativeModel(_MODEL_NAME, system_instruction=_SYSTEM_PROMPT)


# ── Парсинг допоміжних значень з таблиці ───────────────────────────────────

def _parse_price_eur(raw: str) -> Optional[float]:
    """'89,90 €' → 89.9 ; '1.200,00€' → 1200.0 ; '' → None."""
    if not raw:
        return None
    s = re.sub(r"[€\s]", "", str(raw))
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def _parse_radius(raw: str) -> Optional[int]:
    """'R16C' → 16 ; '17' → 17 ; '' → None."""
    if not raw:
        return None
    m = re.search(r"R\s*(\d{2,3})", str(raw).upper())
    if m:
        return int(m.group(1))
    m = re.search(r"\b(\d{2})\b", str(raw))
    if m:
        return int(m.group(1))
    return None


# ── Comps з внутрішньої таблиці ─────────────────────────────────────────────

def get_comparable_sales(
    radius: int,
    radius_tolerance: int = 1,
    marke_filter: Optional[str] = None,
    include_active_listings: bool = True,
    limit: int = 10,
) -> list[dict]:
    """
    Витягує порівнянні позиції (продані в пріоритеті) з листа "Tires" за
    радіусом обода (+/- radius_tolerance), опційно фільтруючи за маркою.

    Повертає список dict у форматі поля `comparable_sales` для промпту.
    Продані позиції йдуть першими, відсортовані за датою продажу (новіші
    вище); активні лістинги (якщо include_active_listings=True) додаються
    в кінець як слабший сигнал.
    """
    try:
        sheet = _get_sheet()
        all_values = sheet.get_all_values()
    except Exception as e:
        logger.error("get_comparable_sales: не вдалося прочитати лист: %s", e)
        return []

    if len(all_values) < 2:
        return []

    def cell(row: list[str], col: int) -> str:
        idx = col - 1
        return row[idx].strip() if idx < len(row) else ""

    sold: list[dict] = []
    active: list[dict] = []

    for row in all_values[1:]:
        felgentyp = cell(row, COL_FELGENTYP)
        row_radius = _parse_radius(felgentyp) or _parse_radius(cell(row, COL_GROSSE))
        if row_radius is None or abs(row_radius - radius) > radius_tolerance:
            continue

        marke = cell(row, COL_MARKE)
        if marke_filter and marke_filter.strip().lower() not in marke.lower():
            continue

        price = _parse_price_eur(cell(row, COL_PREIS))
        if price is None:
            continue

        verkauf_dat = cell(row, COL_VERKAUF_DAT)
        status_cell = cell(row, COL_STATUS).lower()
        is_sold = bool(verkauf_dat) or any(
            kw in status_cell for kw in ("продано", "sold", "verkauft")
        )

        comp = {
            "source": "internal_sheet",
            "title": " ".join(
                p for p in (marke, cell(row, COL_MODELL), cell(row, COL_GROSSE), felgentyp) if p
            ),
            "price_eur": price,
            "status": "sold" if is_sold else "active_listing",
            "date": verkauf_dat or None,
            "days_on_market": None,
            "radius": row_radius,
            "condition_summary": cell(row, COL_COMMENT) or f"DOT {cell(row, COL_DOT)}",
        }
        (sold if is_sold else active).append(comp)

    sold.sort(key=lambda c: c["date"] or "", reverse=True)

    result = sold if include_active_listings else sold
    if include_active_listings:
        result = sold + active

    return result[:limit]


# ── Виклик Gemini ────────────────────────────────────────────────────────

def _build_user_message(item: dict, comparable_sales: list[dict]) -> str:
    return json.dumps(
        {"item": item, "comparable_sales": comparable_sales},
        ensure_ascii=False,
    )


def value_item(
    item: dict,
    comparable_sales: Optional[list[dict]] = None,
    auto_fetch_comps: bool = True,
) -> dict:
    """
    Синхронна оцінка. Якщо comparable_sales не передано і auto_fetch_comps=True,
    сам підтягує comps з таблиці по item["radius"].

    Повертає розпарсений dict за схемою з _SYSTEM_PROMPT, або {} при помилці.
    """
    if comparable_sales is None and auto_fetch_comps:
        radius = item.get("radius")
        try:
            radius_int = int(radius) if radius is not None else None
        except (TypeError, ValueError):
            radius_int = None
        comparable_sales = get_comparable_sales(radius_int) if radius_int else []
    comparable_sales = comparable_sales or []

    try:
        resp = _model.generate_content(
            _build_user_message(item, comparable_sales),
            generation_config=_GEN_CONFIG,
            request_options={"timeout": 60},
        )
        return json.loads(resp.text)
    except json.JSONDecodeError as e:
        logger.error("value_item: не вдалося розпарсити JSON відповіді: %s | raw=%s", e, getattr(resp, "text", "")[:500])
        return {}
    except Exception as e:
        logger.error("value_item: помилка запиту до Gemini: %s", e, exc_info=True)
        return {}


async def value_item_async(
    item: dict,
    comparable_sales: Optional[list[dict]] = None,
    auto_fetch_comps: bool = True,
) -> dict:
    """Async-обгортка для використання у telegram-хендлерах bot.py."""
    import asyncio
    return await asyncio.to_thread(value_item, item, comparable_sales, auto_fetch_comps)


# ── Форматер для Telegram (у стилі vision.py format_*_summary) ─────────────

def format_valuation_summary(data: dict) -> str:
    if not data:
        return "❌ Не вдалося виконати оцінку."

    vs = data.get("valuation_summary", {})
    ca = data.get("comp_analysis", {})
    ac = data.get("asset_classification", {})
    factors = data.get("pricing_factors_applied", [])

    lines = [
        "💰 *Оцінка вартості*",
        "",
        f"🔹 Мін: *{vs.get('estimated_min_price_eur', '—')} €*",
        f"🔹 Ціль: *{vs.get('estimated_target_price_eur', '—')} €*",
        f"🔹 Макс: *{vs.get('estimated_max_price_eur', '—')} €*",
        f"🔹 Швидкий продаж: *{vs.get('quick_sale_price_eur', '—')} €*",
        "",
        f"📊 Метод: *{ca.get('pricing_method', '—')}* "
        f"({ca.get('comps_used_count', 0)} comps, довіра: {ca.get('confidence_rating', '—')})",
        f"🏷 Клас: *{ac.get('tier', '—')}* · Ліквідність: *{ac.get('liquidity_rating', '—')}*",
    ]
    if factors:
        lines.append("")
        lines.append("📌 Фактори:")
        lines += [f"  • {f}" for f in factors]
    return "\n".join(lines)


# ╔══════════════════════════════════════════════════════════╗
# ║                         ТЕСТ                              ║
# ╚══════════════════════════════════════════════════════════╝

if __name__ == "__main__":
    sample_item = {
        "rim_brand_model": "VW OEM",
        "rim_type": "Alloy",
        "radius": 16,
        "pcd": "5x112",
        "tire_brand_model": "Continental WinterContact",
        "tire_dimensions": "205/55",
        "tread_depth_mm": 6.0,
        "dot_year": 2022,
        "season": "Winter",
        "condition_notes": "легкі подряпини на 1 диску, без структурних пошкоджень",
    }
    result = value_item(sample_item)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print()
    print(format_valuation_summary(result))
