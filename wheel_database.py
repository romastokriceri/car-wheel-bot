"""
wheel_database.py
База даних VAG (VW / Audi / Škoda / SEAT / Cupra) + BMW + Mercedes
для перевірки підходить чи ні конкретний диск.

Структура запису:
{
  "model":   "VW Golf VII (5G) 2012–2020",
  "pcd":     "5x112",
  "et_min":  35,
  "et_max":  50,
  "dia":     57.1,           # мм, центральний отвір кузова
  "zoll":    [16, 17, 18, 19],
  "width_j": (6.5, 8.5),    # мін/макс ширина обода в J
  "notes":   "ET45 stock; aftermarket ET35–50 OK з проставками або без",
}

Перевірка:
  ✅  pcd збігається + ET у діапазоні + DIA <= dia кузова + Zoll у списку
  ⚠️  pcd збігається, але ET або Zoll поза діапазоном (можливо з проставками)
  ❌  pcd не збігається або DIA завеликий
"""

from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class WheelSpec:
    model:   str
    pcd:     str
    et_min:  int
    et_max:  int
    dia:     float          # макс. допустимий DIA (центральний отвір кузова)
    zoll:    list[int]
    width_j: tuple[float, float] = (6.0, 9.0)
    notes:   str = ""


# ── VAG GROUP ─────────────────────────────────────────────────────────────────

VAG_DB: list[WheelSpec] = [

    # ── VW ────────────────────────────────────────────────────────────────────

    WheelSpec("VW Polo VI (AW) 2017–2023",
              pcd="5x100", et_min=38, et_max=46, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET46 R16; aftermarket ET38–46 OK"),

    WheelSpec("VW Golf IV (1J) 1997–2006",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET43 R15; Sport R17/18 ET35–38"),

    WheelSpec("VW Golf V (1K) 2003–2008",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET50 R16; aftermarket ET35–45 поширено"),

    WheelSpec("VW Golf VI (5K) 2008–2013",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET50 R16; R18 ET40–45 OK"),

    WheelSpec("VW Golf VII (5G) 2012–2020",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19, 20],
              notes="GTI stock ET49 R18; R19 ET40–51 OK"),

    WheelSpec("VW Golf VIII (CD1) 2020+",
              pcd="5x112", et_min=38, et_max=51, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="R18 ET38–51 stock; R20 ET40–51 OK"),

    WheelSpec("VW Passat B6/B7 (3C) 2005–2014",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET42 R16; R18 ET33–50 OK"),

    WheelSpec("VW Passat B8 (3G) 2014–2023",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19, 20],
              notes="R18 ET40–44 stock; R20 ET33–50 OK"),

    WheelSpec("VW Arteon (3H) 2017+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[18, 19, 20],
              notes="Stock R18 ET33; R20 ET40–50 OK"),

    WheelSpec("VW Tiguan I (5N) 2007–2016",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="Stock ET33 R17; R19 ET40–50 OK"),

    WheelSpec("VW Tiguan II (AD) 2016+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="R18 ET40–43 stock; R20 ET33–50 OK"),

    WheelSpec("VW Touareg I/II (7L/7P) 2002–2018",
              pcd="5x130", et_min=50, et_max=60, dia=71.6,
              zoll=[17, 18, 19, 20, 21],
              notes="5x130 специфічний для Porsche/Touareg"),

    WheelSpec("VW Touareg III (CR7) 2018+",
              pcd="5x112", et_min=33, et_max=50, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="Перейшов на 5x112; DIA 66.6 — потрібні кільця для 57.1"),

    WheelSpec("VW T-Roc (A1) 2017+",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[17, 18, 19],
              notes="R17 ET38–50 stock; R19 ET40–50 OK"),

    WheelSpec("VW ID.3 (E11) 2019+",
              pcd="5x112", et_min=38, et_max=54, dia=57.1,
              zoll=[18, 19, 20, 21],
              notes="R20 ET38–54 stock; ET40–54 aftermarket"),

    WheelSpec("VW ID.4 / ID.5 2020+",
              pcd="5x112", et_min=38, et_max=54, dia=57.1,
              zoll=[19, 20, 21],
              notes="R21 ET38–54 stock"),

    # ── AUDI ──────────────────────────────────────────────────────────────────

    WheelSpec("Audi A3 (8L) 1996–2003",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="5x100; aftermarket ET35–43 OK"),

    WheelSpec("Audi A3 (8P) 2003–2012",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET47 R16; S3 ET40 R18 OK"),

    WheelSpec("Audi A3 (8V) 2012–2020",
              pcd="5x112", et_min=35, et_max=51, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET47 R17; R18 ET35–51 OK"),

    WheelSpec("Audi A3 (8Y) 2020+",
              pcd="5x112", et_min=38, et_max=52, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="R18 ET38–52 stock; R20 ET40–52 OK"),

    WheelSpec("Audi A4 B6/B7 (8E) 2000–2008",
              pcd="5x112", et_min=35, et_max=45, dia=57.1,
              zoll=[16, 17, 18],
              notes="Stock ET45 R16; RS4 R18 ET35 OK"),

    WheelSpec("Audi A4 B8 (8K) 2007–2015",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[16, 17, 18, 19],
              notes="DIA 66.6 — потрібні центрувальні кільця для 57.1; ET28–45"),

    WheelSpec("Audi A4 B9 (8W) 2015+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; R19 ET28–45 stock; R20 ET33–45 OK"),

    WheelSpec("Audi A5 (8T/8F) 2007–2016",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; ET28–45 OK з кільцями"),

    WheelSpec("Audi A5 (F5) 2016+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[18, 19, 20],
              notes="DIA 66.6; R19 stock ET33; R20 ET28–45 OK"),

    WheelSpec("Audi A6 C7 (4G) 2011–2018",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; R18 ET28–45 stock"),

    WheelSpec("Audi A6 C8 (4K) 2018+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="DIA 66.6; R20 ET28–45 stock"),

    WheelSpec("Audi Q3 (8U) 2011–2018",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[17, 18, 19],
              notes="Stock ET43 R17; R19 ET35–50 OK"),

    WheelSpec("Audi Q3 (F3) 2018+",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="Stock ET43 R18; R20 ET35–50 OK"),

    WheelSpec("Audi Q5 (8R) 2008–2017",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; R18 ET28–45 stock"),

    WheelSpec("Audi Q5 (FY) 2017+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="DIA 66.6; R20 ET28–45 stock; кільця для 57.1"),

    WheelSpec("Audi TT (8J/8S) 2006+",
              pcd="5x112", et_min=38, et_max=52, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="Stock ET52 R17; TTS/TTRS R19 ET38–52 OK"),

    # ── ŠKODA ─────────────────────────────────────────────────────────────────

    WheelSpec("Škoda Octavia I (1U) 1996–2010",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[15, 16, 17],
              notes="5x100; ET38–43 stock"),

    WheelSpec("Škoda Octavia II (1Z) 2004–2013",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET50 R15; vRS R18 ET38–50 OK"),

    WheelSpec("Škoda Octavia III (5E) 2012–2020",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET50 R16; RS R18 ET38–50 OK"),

    WheelSpec("Škoda Octavia IV (NX) 2020+",
              pcd="5x112", et_min=38, et_max=51, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="R17 ET38–51 stock; R19 ET40–51 OK"),

    WheelSpec("Škoda Superb II (3T) 2008–2015",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET42 R16; R18 ET33–50 OK"),

    WheelSpec("Škoda Superb III (3V) 2015+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="Stock ET42 R17; R19 ET33–50 OK"),

    WheelSpec("Škoda Kodiaq (NS) 2016+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="Stock ET33 R17; R20 ET40–50 OK"),

    WheelSpec("Škoda Karoq (NU) 2017+",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[17, 18, 19],
              notes="Stock ET38 R17; R19 ET40–50 OK"),

    # ── SEAT / CUPRA ──────────────────────────────────────────────────────────

    WheelSpec("SEAT Leon I (1M) 1999–2006",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="5x100; Cupra R18 ET38 OK"),

    WheelSpec("SEAT Leon II (1P) 2005–2012",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET50 R16; Cupra R18 ET38–50 OK"),

    WheelSpec("SEAT Leon III (5F) 2012–2020",
              pcd="5x112", et_min=38, et_max=51, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET50 R16; Cupra R19 ET38–51 OK"),

    WheelSpec("SEAT Leon IV / Cupra Leon (KL) 2020+",
              pcd="5x112", et_min=38, et_max=51, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="R18 ET38–51 stock; Cupra R19 ET40–51 OK"),

    WheelSpec("SEAT Ateca / Cupra Ateca 2016+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[17, 18, 19],
              notes="Stock ET33 R17; R19 ET40–50 OK"),

    # ── BMW ───────────────────────────────────────────────────────────────────

    WheelSpec("BMW 3er E46 1998–2006",
              pcd="5x120", et_min=20, et_max=47, dia=72.6,
              zoll=[16, 17, 18, 19],
              notes="Stock ET47 R16; M3 R18 ET20–40 OK"),

    WheelSpec("BMW 3er E90/E91/E92 2005–2012",
              pcd="5x120", et_min=20, et_max=47, dia=72.6,
              zoll=[16, 17, 18, 19],
              notes="Stock ET34 R17; M3 R18 ET20–40 OK"),

    WheelSpec("BMW 3er F30/F31 2011–2018",
              pcd="5x120", et_min=25, et_max=47, dia=72.6,
              zoll=[16, 17, 18, 19, 20],
              notes="Stock ET34 R17; M-Sport R19 ET25–47 OK"),

    WheelSpec("BMW 3er G20 2018+",
              pcd="5x112", et_min=26, et_max=40, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="Перейшов на 5x112! DIA 66.6; R19 ET26–40 stock"),

    WheelSpec("BMW 5er E60/E61 2003–2010",
              pcd="5x120", et_min=20, et_max=43, dia=72.6,
              zoll=[16, 17, 18, 19, 20],
              notes="Stock ET43 R17; M5 R19 ET20–33 OK"),

    WheelSpec("BMW 5er F10/F11 2010–2016",
              pcd="5x120", et_min=20, et_max=43, dia=72.6,
              zoll=[17, 18, 19, 20],
              notes="Stock ET43 R17; M5 R20 ET20–33 OK"),

    WheelSpec("BMW X3 F25 2010–2017",
              pcd="5x120", et_min=25, et_max=43, dia=72.6,
              zoll=[17, 18, 19, 20],
              notes="Stock ET43 R17; M-Sport R20 ET25–43 OK"),

    WheelSpec("BMW X5 F15 2013–2018",
              pcd="5x120", et_min=25, et_max=48, dia=74.1,
              zoll=[18, 19, 20, 21],
              notes="DIA 74.1; Stock ET48 R18; M-Sport R20 ET25–48 OK"),

    # ── MERCEDES ──────────────────────────────────────────────────────────────

    WheelSpec("Mercedes C-Klasse W204 2007–2014",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[16, 17, 18, 19],
              notes="DIA 66.6! ET35–50 OK; потрібні кільця для 57.1"),

    WheelSpec("Mercedes C-Klasse W205 2014–2021",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6! ET35–50 OK; кільця для 57.1 обов'язкові"),

    WheelSpec("Mercedes E-Klasse W212 2009–2016",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; ET35–50 OK"),

    WheelSpec("Mercedes GLC X253 2015+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="DIA 66.6; ET35–50 OK; кільця для 57.1"),
]


# ── Пошук ─────────────────────────────────────────────────────────────────────

@dataclass
class FitResult:
    spec:    WheelSpec
    status:  str        # "✅" / "⚠️" / "❌"
    reasons: list[str] = field(default_factory=list)


def check_fitment(
    pcd:   str,
    et:    int,
    zoll:  int,
    dia:   float | None = None,
) -> list[FitResult]:
    """
    Перевіряє диск по всій базі.
    Повертає список FitResult відсортований: ✅ → ⚠️ → ❌
    """
    results: list[FitResult] = []

    for spec in VAG_DB:
        issues:   list[str] = []
        warnings: list[str] = []

        # PCD
        if spec.pcd != pcd:
            results.append(FitResult(spec, "❌", [f"PCD {pcd} ≠ {spec.pcd}"]))
            continue

        # ET
        if et < spec.et_min or et > spec.et_max:
            if et < spec.et_min - 10 or et > spec.et_max + 10:
                issues.append(f"ET{et} далеко поза діапазоном ET{spec.et_min}–{spec.et_max}")
            else:
                warnings.append(f"ET{et} поза діапазоном ET{spec.et_min}–{spec.et_max} (можливо з проставками)")

        # Zoll
        if zoll not in spec.zoll:
            warnings.append(f"R{zoll} не в стандартному списку {spec.zoll}")

        # DIA
        dia_warn = ""
        if dia and dia > spec.dia + 0.5:
            issues.append(f"DIA {dia} > {spec.dia} — диск не сяде без переточки")
        elif dia and abs(dia - spec.dia) > 0.5:
            dia_warn = f"DIA {dia} ≠ {spec.dia} — потрібні центрувальні кільця"
            warnings.append(dia_warn)

        if issues:
            status = "❌"
            reasons = issues + warnings
        elif warnings:
            status = "⚠️"
            reasons = warnings
        else:
            if dia_warn:
                status = "⚠️"
                reasons = [dia_warn]
            else:
                status = "✅"
                reasons = []

        results.append(FitResult(spec, status, reasons))

    # Сортуємо: ✅ → ⚠️ → ❌
    order = {"✅": 0, "⚠️": 1, "❌": 2}
    results.sort(key=lambda r: order[r.status])
    return results


def format_fitment_report(
    pcd: str,
    et: int,
    zoll: int,
    dia: float | None = None,
    show_no_fit: bool = False,
) -> str:
    """
    Форматує звіт для Telegram (Markdown).
    show_no_fit=False → не показує ❌ записи.
    """
    results = check_fitment(pcd, et, zoll, dia)

    dia_str = f" DIA {dia}" if dia else ""
    header = f"🔍 *Перевірка: {pcd} ET{et} R{zoll}{dia_str}*\n\n"

    lines_ok   = []
    lines_warn = []
    lines_bad  = []

    for r in results:
        name = r.spec.model
        if r.status == "✅":
            line = f"✅ {name}"
            if r.spec.notes:
                line += f"\n    _{r.spec.notes}_"
            lines_ok.append(line)
        elif r.status == "⚠️":
            reasons = "; ".join(r.reasons)
            lines_warn.append(f"⚠️ {name}\n    _{reasons}_")
        else:
            if show_no_fit:
                reasons = "; ".join(r.reasons)
                lines_bad.append(f"❌ {name}: {reasons}")

    parts = [header]
    if lines_ok:
        parts.append("*Підходить:*")
        parts.extend(lines_ok)
        parts.append("")
    if lines_warn:
        parts.append("*Можливо (перевір):*")
        parts.extend(lines_warn)
        parts.append("")
    if lines_bad and show_no_fit:
        parts.append("*Не підходить:*")
        parts.extend(lines_bad)

    if not lines_ok and not lines_warn:
        parts.append("😔 Жодного збігу в базі. Перевір PCD.")

    parts.append("\n_Завжди перевіряй на reifendirekt.de або felgencenter.de_")
    return "\n".join(parts)


# ── Швидка перевірка з рядка ──────────────────────────────────────────────────

import re as _re

def parse_wheel_string(s: str) -> dict | None:
    """
    Парсить рядок типу:
      "5x112 ET40 R18 57.1"
      "8.5J x 18 | 5x112 | ET40"
      "/fitment 5x112 ET35 18"
    Повертає dict або None.
    """
    s = s.upper()
    result: dict = {}

    # PCD: 4x100, 5x112, 6x139.7 ...
    m = _re.search(r"(\d)X(\d{2,5}\.?\d*)", s)
    if m:
        result["pcd"] = f"{m.group(1)}x{m.group(2).rstrip('.')}"

    # ET
    m = _re.search(r"ET\s*(-?\d+)", s)
    if m:
        result["et"] = int(m.group(1))

    # Zoll: R18, 18 ZOLL, x18, J18
    m = _re.search(r"(?:R|X\s*|J\s*|ZOLL\s*)(\d{2})", s)
    if not m:
        m = _re.search(r"\b(1[4-9]|2[0-4])\b", s)
    if m:
        result["zoll"] = int(m.group(1))

    # DIA
    m = _re.search(r"(?:DIA|NAB|CB)[^\d]*(\d{2,3}\.?\d*)", s)
    if m:
        result["dia"] = float(m.group(1))

    return result if "pcd" in result and "et" in result else None
