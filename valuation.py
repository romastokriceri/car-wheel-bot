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
from datetime import date
from typing import Any, Optional
from urllib.parse import quote_plus

from openai import OpenAI, APIConnectionError, APIStatusError, APITimeoutError

from config import (
    AI_API_KEY, AI_BASE_URL, VALUATION_MODEL,
    VALUATION_TIMEOUT_SECONDS,
    COL_MARKE,
    COL_MODELL,
    COL_GROSSE,
    COL_FELGENTYP,
    COL_DOT,
    COL_SAISON,
    COL_SET,
    COL_DURCHSCHNITT,
    COL_COMMENT,
    COL_PREIS,
    COL_STATUS,
    COL_VERKAUF_DAT,
)
from sheets import _get_sheet

logger = logging.getLogger(__name__)


def _md(value) -> str:
    """Екранує символи, що ламають legacy Markdown (дані від AI / з таблиці)."""
    s = str(value if value is not None else "—")
    for ch in ("*", "_", "`", "["):
        s = s.replace(ch, "\\" + ch)
    return s

# One short request; failed estimates are retained by the bot for manual retry.
_client = OpenAI(
    api_key=AI_API_KEY or "missing",
    base_url=AI_BASE_URL,
    timeout=VALUATION_TIMEOUT_SECONDS,
    max_retries=0,
)

# Pro — оцінка вартості впливає на реальні гроші, а викликається нечасто
# (по кнопці, не на кожне фото) — тож беремо якісну модель, не Flash.
# Якщо важливіша швидкість/дешевизна — постав "gemini/gemini-3.8-flash".
_MODEL_NAME = VALUATION_MODEL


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
   tire_dimensions, tread_depth_mm, dot_year, season, condition_notes,
   quantity (number of tires/wheels in the lot).

B. comparable_sales (optional array). Each item:
   source, title, price_eur, set (number of items in that comparable lot), dot_year,
   status ("sold"|"active_listing"), date, days_on_market, radius,
   condition_summary.
   Comps may come from the seller's own historical sales sheet or manually
   supplied listings.

### VALUATION LOGIC (priority order)

1. Comp-Anchored Pricing (primary, when >=2 relevant comps exist):
   - All returned prices must be TOTALS for item.quantity. Normalize comp
     lot totals by their "set" count to compare unit value, then multiply by
     item.quantity. If quantity is missing, assume 4 and state that assumption.
     For a 4-item target: one item is ×4, two items are ×2, and eight items
     are ÷2. Never compare raw totals with different item counts.
   - Prefer comparable lots of 4 when item.quantity is 4; otherwise prefer the
     exact requested count. Prefer the same DOT manufacturing year; use other
     years only when same-year examples are scarce and adjust for age.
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
     These base prices are for 4 items. Scale the lot total to item.quantity
     (unit-value estimate × quantity); return prices for the full lot, never
     silently assume four when quantity is supplied.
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

_VALUATION_JSON_INSTRUCTION = "Return only JSON matching this schema:\n" + json.dumps(_VALUATION_SCHEMA)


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

_RADIUS_BASE_EUR = {15: 100, 16: 160, 17: 250, 18: 380, 19: 550, 20: 650, 21: 750}

_PREMIUM_BRANDS = {
    "michelin", "continental", "pirelli", "goodyear", "bridgestone",
}
_MID_BRANDS = {
    "hankook", "falken", "kumho", "nokian", "yokohama", "dunlop", "uniroyal",
}


def _norm_size(grosse: str, felgentyp: str = "") -> str:
    g = re.sub(r"\s+", "", (grosse or "").upper())
    f = re.sub(r"\s+", "", (felgentyp or "").upper())
    if f and f not in g:
        return f"{g}{f}"
    return g


def _norm_season(raw: str) -> str:
    s = (raw or "").strip().lower()
    if any(x in s for x in ("winter", "зима", "winterreifen")):
        return "winter"
    if any(x in s for x in ("sommer", "літо", "summer")):
        return "summer"
    if any(x in s for x in ("ganz", "всесез", "all", "4s")):
        return "all"
    return s


def _brand_tier_mult(marke: str) -> float:
    m = (marke or "").strip().lower()
    if any(b in m for b in _PREMIUM_BRANDS):
        return 1.2
    if any(b in m for b in _MID_BRANDS):
        return 1.0
    return 0.8


def _tread_mult(mm: Optional[float]) -> float:
    if mm is None:
        return 1.0
    if mm >= 6.5:
        return 1.2
    if mm >= 5.0:
        return 1.0
    if mm >= 4.0:
        return 0.75
    return 0.5


def _score_comp(item: dict, row_meta: dict) -> int:
    """Скільки характеристик збігається — вищий бал = кращий comp для промпту."""
    score = 0
    item_r = item.get("radius")
    if item_r is not None and row_meta.get("radius") is not None:
        diff = abs(int(item_r) - int(row_meta["radius"]))
        if diff == 0:
            score += 40
        elif diff == 1:
            score += 15
        else:
            return -1

    item_size = _norm_size(str(item.get("tire_dimensions") or ""), "")
    row_size = row_meta.get("size_norm") or ""
    if item_size and row_size:
        if item_size == row_size:
            score += 35
        elif item_size[:5] == row_size[:5]:  # 205/55 ≈ той самий профайл
            score += 15

    item_brand = (item.get("tire_brand_model") or "").strip().lower()
    row_brand = (row_meta.get("marke") or "").strip().lower()
    if item_brand and row_brand:
        if item_brand in row_brand or row_brand in item_brand:
            score += 20
        elif item_brand.split()[0] == row_brand.split()[0]:
            score += 10

    is_s = _norm_season(str(item.get("season") or ""))
    rs = _norm_season(row_meta.get("saison") or "")
    if is_s and rs and is_s == rs:
        score += 15

    item_qty = _item_quantity(item.get("quantity"))
    comp_qty = _item_quantity(row_meta.get("set"))
    if item_qty and comp_qty and item_qty == comp_qty:
        score += 25

    item_year = _dot_year(item.get("dot_year"))
    comp_year = _dot_year(row_meta.get("dot"))
    if item_year and comp_year and item_year == comp_year:
        score += 25

    if row_meta.get("is_sold"):
        score += 10
    return score


def _item_quantity(value: Any) -> Optional[int]:
    m = re.search(r"\d+", str(value or ""))
    if not m:
        return None
    quantity = int(m.group(0))
    return quantity if quantity > 0 else None


def _dot_year(value: Any) -> Optional[int]:
    """Повертає рік з DOT виду WWYY (2318) або звичайного року (2018)."""
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) == 4:
        first, last = int(digits[:2]), int(digits[2:])
        if 1 <= first <= 53:
            return 2000 + last
        if digits.startswith("20"):
            return int(digits)
    if len(digits) == 2:
        return 2000 + int(digits)
    return None


def get_comparable_sales(
    radius: int,
    radius_tolerance: int = 1,
    marke_filter: Optional[str] = None,
    include_active_listings: bool = True,
    limit: int = 10,
    item: Optional[dict] = None,
) -> list[dict]:
    """
    Порівнянні позиції з листа Tires.

    Якщо передано item — ранжуємо за розміром / маркою / сезоном / sold,
    а не лише за радіусом. Продані йдуть вище при рівному балі.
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

    scored: list[tuple[int, dict]] = []
    item = item or {"radius": radius}

    for row in all_values[1:]:
        felgentyp = cell(row, COL_FELGENTYP)
        grosse = cell(row, COL_GROSSE)
        row_radius = _parse_radius(felgentyp) or _parse_radius(grosse)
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
        if not include_active_listings and not is_sold:
            continue

        meta = {
            "radius": row_radius,
            "marke": marke,
            "saison": cell(row, COL_SAISON),
            "size_norm": _norm_size(grosse, felgentyp),
            "is_sold": is_sold,
            "set": cell(row, COL_SET),
            "dot": cell(row, COL_DOT),
        }
        score = _score_comp(item, meta)
        if score < 0:
            continue

        comp = {
            "source": "internal_sheet",
            "title": " ".join(
                p for p in (marke, cell(row, COL_MODELL), grosse, felgentyp) if p
            ),
            "price_eur": price,
            "status": "sold" if is_sold else "active_listing",
            "date": verkauf_dat or None,
            "days_on_market": None,
            "radius": row_radius,
            "season": meta["saison"],
            "size": meta["size_norm"],
            "set": cell(row, COL_SET),
            "dot_year": _dot_year(cell(row, COL_DOT)),
            "tread_mm": cell(row, COL_DURCHSCHNITT),
            "condition_summary": cell(row, COL_COMMENT) or f"DOT {cell(row, COL_DOT)}",
            "_score": score,
        }
        scored.append((score, comp))

    scored.sort(key=lambda x: (x[0], x[1].get("date") or ""), reverse=True)
    result = [c for _, c in scored[:limit]]
    for c in result:
        c.pop("_score", None)
    return result


def formula_anchor_eur(item: dict) -> float:
    """Базовий якір без AI (матриця радіуса × бренд × протектор)."""
    try:
        radius = int(item.get("radius") or 0)
    except (TypeError, ValueError):
        radius = 0
    base = _RADIUS_BASE_EUR.get(radius)
    if base is None and radius:
        # інтерполяція між сусідніми
        keys = sorted(_RADIUS_BASE_EUR)
        lo = max((k for k in keys if k <= radius), default=keys[0])
        hi = min((k for k in keys if k >= radius), default=keys[-1])
        if lo == hi:
            base = _RADIUS_BASE_EUR[lo]
        else:
            t = (radius - lo) / (hi - lo)
            base = _RADIUS_BASE_EUR[lo] * (1 - t) + _RADIUS_BASE_EUR[hi] * t
    if not base:
        base = 200.0

    brand = str(item.get("tire_brand_model") or item.get("rim_brand_model") or "")
    mult = _brand_tier_mult(brand)
    try:
        tread = float(str(item.get("tread_depth_mm") or "").replace(",", "."))
    except ValueError:
        tread = None
    mult *= _tread_mult(tread)

    season = _norm_season(str(item.get("season") or ""))
    # зимою в сезон + трохи, влітку на зиму −
    month = date.today().month
    if season == "winter" and month in (10, 11, 12, 1, 2, 3):
        mult *= 1.08
    elif season == "summer" and month in (4, 5, 6, 7, 8, 9):
        mult *= 1.05
    elif season == "winter" and month in (5, 6, 7, 8):
        mult *= 0.9

    try:
        quantity = max(1, int(item.get("quantity") or 4))
    except (TypeError, ValueError):
        quantity = 4
    return round(base * mult * quantity / 4, 0)


def suggest_price_band(
    item: dict,
    comparable_sales: Optional[list[dict]] = None,
    auto_fetch_comps: bool = True,
) -> dict:
    """
    Легкий парсер без Gemini: медіана близьких comps + формула як sanity.

    Для швидкого орієнтира в боті (паралельно з AI) і для підсвітки в Sheets.
    Повертає: min, target, max, method, comps_used, comps.
    """
    radius = item.get("radius")
    try:
        radius_int = int(radius) if radius is not None else None
    except (TypeError, ValueError):
        radius_int = None

    if comparable_sales is None and auto_fetch_comps and radius_int:
        comparable_sales = get_comparable_sales(radius_int, item=item, limit=12)
    comps = comparable_sales or []

    try:
        quantity = max(1, int(item.get("quantity") or 4))
    except (TypeError, ValueError):
        quantity = 4
    # Sheet prices are lot totals. Normalize each comparable to a per-item
    # value, then scale it to the requested lot size before comparing.
    prices = []
    for comp in comps:
        if comp.get("price_eur") is None:
            continue
        try:
            comp_quantity = max(1, int(re.search(r"\d+", str(comp.get("set") or "4")).group()))
            prices.append(float(comp["price_eur"]) * quantity / comp_quantity)
        except (AttributeError, TypeError, ValueError):
            prices.append(float(comp["price_eur"]) * quantity / 4)
    formula = formula_anchor_eur(item)

    if len(prices) >= 2:
        prices_sorted = sorted(prices)
        mid = len(prices_sorted) // 2
        if len(prices_sorted) % 2:
            median = prices_sorted[mid]
        else:
            median = (prices_sorted[mid - 1] + prices_sorted[mid]) / 2
        # відкидаємо грубі викиди >2× від медіани
        tight = [p for p in prices_sorted if abs(p - median) <= max(40, median * 0.45)]
        if len(tight) >= 2:
            prices_sorted = tight
            mid = len(prices_sorted) // 2
            median = (
                prices_sorted[mid]
                if len(prices_sorted) % 2
                else (prices_sorted[mid - 1] + prices_sorted[mid]) / 2
            )
        # гібрид: трохи тягнемо до формули, якщо медіана далеко
        if formula and abs(median - formula) > formula * 0.5:
            target = round(0.7 * median + 0.3 * formula, 0)
            method = "hybrid"
        else:
            target = round(median, 0)
            method = "comps"
        lo = round(min(prices_sorted) * 0.95, 0)
        hi = round(max(prices_sorted) * 1.05, 0)
    elif len(prices) == 1:
        target = round(0.6 * prices[0] + 0.4 * formula, 0)
        lo = round(min(prices[0], formula) * 0.9, 0)
        hi = round(max(prices[0], formula) * 1.1, 0)
        method = "hybrid"
    else:
        target = formula
        lo = round(formula * 0.85, 0)
        hi = round(formula * 1.15, 0)
        method = "formula"

    if lo > target:
        lo = round(target * 0.9, 0)
    if hi < target:
        hi = round(target * 1.1, 0)

    return {
        "estimated_min_price_eur": int(lo),
        "estimated_target_price_eur": int(target),
        "estimated_max_price_eur": int(hi),
        "pricing_method": method,
        "comps_used_count": len(prices),
        "comps": comps[:8],
        "formula_anchor_eur": int(formula),
    }


def market_search_urls(item: dict) -> dict[str, str]:
    """Посилання на пошук KA / eBay за розміром — людина або розширення може звірити."""
    size = _norm_size(str(item.get("tire_dimensions") or ""), "")
    brand = (item.get("tire_brand_model") or "").strip()
    season = str(item.get("season") or "").strip()
    q_parts = [p for p in (brand.split()[0] if brand else "", size, season) if p]
    q = " ".join(q_parts) or size or "Reifen"
    return {
        "kleinanzeigen": (
            "https://www.kleinanzeigen.de/s-suchen.html"
            f"?keywords={quote_plus(q)}&categoryId=223&sortingField=SORTING_DATE"
        ),
        "ebay": (
            "https://www.ebay.de/sch/i.html"
            f"?_nkw={quote_plus(q + ' Reifen')}&_sacat=179679&LH_Sold=1&LH_Complete=1"
        ),
    }


def format_quick_band(band: dict, item: Optional[dict] = None) -> str:
    if not band:
        return ""
    urls = market_search_urls(item or {})
    lines = [
        "⚡ *Швидкий орієнтир* _(без AI)_",
        f"📦 Лот: *{_md((item or {}).get('quantity') or 4)} шт.* · ціна за весь лот",
        f"🔹 Орієнтир: *{_md(band.get('estimated_target_price_eur'))} €*",
        f"📊 {_md(band.get('pricing_method'))} · {_md(band.get('comps_used_count', 0))} comps",
        f"[KA пошук]({urls['kleinanzeigen']}) · [eBay sold]({urls['ebay']})",
    ]
    return "\n".join(lines)


# ── Виклик Gemini ────────────────────────────────────────────────────────

def _build_user_message(item: dict, comparable_sales: list[dict]) -> str:
    urls = market_search_urls(item)
    return json.dumps(
        {
            "item": item,
            "comparable_sales": comparable_sales,
            "market_search_urls": urls,
            "instruction": (
                "Primary comps are from the seller's own sheet. "
                "Also apply German KA / eBay Kleinanzeigen market knowledge "
                "for the same size, brand tier, season, tread and DOT year. "
                "Prefer lots of 4 for a 4-item target. If only single-item listings "
                "from the same DOT year are available, multiply their unit price by 4; "
                "for two-item lots multiply by 2, and for eight-item lots divide by 2. "
                "Scale all comparable lot totals to item.quantity before estimating. "
                "Use market_search_urls only as context of what a human would check."
            ),
        },
        ensure_ascii=False,
    )


def value_item(
    item: dict,
    comparable_sales: Optional[list[dict]] = None,
    auto_fetch_comps: bool = True,
) -> dict:
    """
    Синхронна оцінка. Якщо comparable_sales не передано і auto_fetch_comps=True,
    сам підтягує comps з таблиці по item["radius"] з ранжуванням за характеристиками.

    Повертає розпарсений dict за схемою з _SYSTEM_PROMPT, або {} при помилці.
    """
    if comparable_sales is None and auto_fetch_comps:
        radius = item.get("radius")
        try:
            radius_int = int(radius) if radius is not None else None
        except (TypeError, ValueError):
            radius_int = None
        comparable_sales = (
            get_comparable_sales(radius_int, item=item) if radius_int else []
        )
    comparable_sales = comparable_sales or []

    try:
        resp = _client.chat.completions.create(
            model=_MODEL_NAME,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT + "\n\n" + _VALUATION_JSON_INSTRUCTION},
                {"role": "user", "content": _build_user_message(item, comparable_sales)},
            ],
            response_format={"type": "json_object"}, temperature=0.2,
            timeout=VALUATION_TIMEOUT_SECONDS,
        )
        return json.loads(resp.choices[0].message.content or "{}")
    except json.JSONDecodeError as e:
        logger.error("value_item: не вдалося розпарсити JSON відповіді: %s | raw=%s", e, (resp.choices[0].message.content or "")[:500])
        return {}
    except APITimeoutError:
        logger.warning(
            "value_item: OmniRouter read timeout after %ss (model=%s); keeping quick-price fallback, no automatic retry",
            VALUATION_TIMEOUT_SECONDS, _MODEL_NAME,
        )
        return {}
    except APIConnectionError as e:
        logger.warning("value_item: OmniRouter connection failed (model=%s): %s", _MODEL_NAME, e)
        return {}
    except APIStatusError as e:
        request_id = getattr(e, "request_id", None)
        logger.warning(
            "value_item: OmniRouter HTTP %s (model=%s, request_id=%s): %s",
            e.status_code, _MODEL_NAME, request_id or "—", e,
        )
        return {}
    except Exception as e:
        logger.exception("value_item: unexpected valuation error (model=%s): %s", _MODEL_NAME, e)
        return {}


async def value_item_async(
    item: dict,
    comparable_sales: Optional[list[dict]] = None,
    auto_fetch_comps: bool = True,
) -> dict:
    """Async-обгортка для використання у telegram-хендлерах bot.py."""
    import asyncio
    return await asyncio.to_thread(value_item, item, comparable_sales, auto_fetch_comps)


async def suggest_price_band_async(item: dict, **kw) -> dict:
    import asyncio
    return await asyncio.to_thread(suggest_price_band, item, **kw)


# ── Форматер для Telegram (у стилі vision.py format_*_summary) ─────────────

def format_valuation_summary(data: dict) -> str:
    if not data:
        return "❌ Не вдалося виконати оцінку."

    vs = data.get("valuation_summary", {})
    ca = data.get("comp_analysis", {})
    ac = data.get("asset_classification", {})
    factors = data.get("pricing_factors_applied", [])

    lines = [
        "💰 *Оцінка вартості* _(Gemini · ринок KA/eBay + ваші comps)_",
        "",
        f"🔹 Орієнтир: *{_md(vs.get('estimated_target_price_eur', '—'))} €*",
        "",
        f"📊 Метод: *{_md(ca.get('pricing_method', '—'))}* "
        f"({_md(ca.get('comps_used_count', 0))} comps, довіра: {_md(ca.get('confidence_rating', '—'))})",
        f"🏷 Клас: *{_md(ac.get('tier', '—'))}* · Ліквідність: *{_md(ac.get('liquidity_rating', '—'))}*",
    ]
    if factors:
        lines.append("")
        lines.append("📌 Фактори:")
        lines += [f"  • {_md(f)}" for f in factors]
    return "\n".join(lines)


def band_from_valuation(data: dict, source: str = "gemini") -> dict:
    """Нормалізує результат Gemini у той самий формат, що suggest_price_band."""
    vs = (data or {}).get("valuation_summary") or {}
    if not vs:
        return {}
    return {
        "estimated_min_price_eur": vs.get("estimated_min_price_eur"),
        "estimated_target_price_eur": vs.get("estimated_target_price_eur"),
        "estimated_max_price_eur": vs.get("estimated_max_price_eur"),
        "pricing_method": source,
        "comps_used_count": (data.get("comp_analysis") or {}).get("comps_used_count", 0),
    }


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
    print("quick band:", json.dumps(suggest_price_band(sample_item, auto_fetch_comps=False), ensure_ascii=False, indent=2))
    result = value_item(sample_item)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print()
    print(format_valuation_summary(result))
