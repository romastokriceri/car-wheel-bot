"""
wheel_database.py
─────────────────
Дані: wheel-size.com, wheelfitment.eu, sizemywheels.com + офіційні специфікації

Покриття:
  VAG    — VW, Audi, Škoda, SEAT/Cupra
  BMW    — 1er–7er, X1–X7
  Mercedes — A/B/C/E/S-Klasse, GLC/GLE/GLS
  Opel   — Astra, Insignia, Corsa, Zafira, Mokka
  Ford   — Focus, Fiesta, Mondeo, Kuga, Puma
  Toyota — Corolla, Camry, RAV4, C-HR, Yaris, Land Cruiser
  Honda  — Civic, Accord, CR-V, HR-V
  Mazda  — 3, 6, CX-5, CX-30
  Hyundai/Kia — i30, Tucson, Santa Fe, Sportage, Stinger
  Renault — Megane, Clio, Kadjar, Arkana
  Volvo  — V40/V60/XC60/XC90
  Porsche — 911, Cayenne, Macan, Panamera
  Nissan  — Qashqai, X-Trail, Juke
  Subaru  — Impreza, Forester, Outback
  Peugeot — 206, 207, 208, 307, 308 I, 2008 I, Partner
  Citroën — C3, C4 I/II, Berlingo, DS3, Xsara Picasso

Перевірка:
  ✅  pcd збігається + ET у діапазоні + DIA <= dia кузова + Zoll у списку
  ⚠️  pcd збігається, але ET або Zoll поза діапазоном
  ❌  pcd не збігається або DIA завеликий
"""

from __future__ import annotations
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process


@dataclass
class WheelSpec:
    model:   str
    pcd:     str
    et_min:  int
    et_max:  int
    dia:     float
    zoll:    list[int]
    width_j: tuple[float, float] = (6.0, 9.0)
    notes:   str = ""
    tires:   list[str] = field(default_factory=list)   # типові розміри шин, напр. "205/55 R16"


VAG_DB: list[WheelSpec] = [

    # ══ VW ═══════════════════════════════════════════════════════════════════

    WheelSpec("VW Polo V (6R/6C) 2009–2017",
              pcd="5x100", et_min=35, et_max=46, dia=57.1,
              zoll=[14, 15, 16, 17],
              notes="Stock ET46 R15; aftermarket ET35–46 OK"),

    WheelSpec("VW Polo VI (AW) 2017–2023",
              pcd="5x100", et_min=38, et_max=46, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET46 R16; aftermarket ET38–46 OK"),

    WheelSpec("VW Golf IV (1J) 1997–2006",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET43 R15; R4 R32 R18 ET35–38"),

    WheelSpec("VW Golf V (1K) 2003–2008",
              pcd="5x112", et_min=35, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET50 R16; aftermarket ET35–45"),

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

    WheelSpec("VW Passat B5/B5.5 (3B/3BG) 1996–2005",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET38 R15; R17 ET45 OK"),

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

    WheelSpec("VW T-Roc (A1) 2017+",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[17, 18, 19],
              notes="R17 ET38–50 stock; R19 ET40–50 OK"),

    WheelSpec("VW T-Cross (C11) 2018+",
              pcd="5x100", et_min=38, et_max=46, dia=57.1,
              zoll=[16, 17, 18],
              notes="Stock ET38 R16; R18 ET40–46 OK"),

    WheelSpec("VW Touareg I/II (7L/7P) 2002–2018",
              pcd="5x130", et_min=50, et_max=60, dia=71.6,
              zoll=[17, 18, 19, 20, 21],
              notes="5x130 — Porsche/Touareg специфічний"),

    WheelSpec("VW Touareg III (CR7) 2018+",
              pcd="5x112", et_min=33, et_max=50, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="Перейшов на 5x112; DIA 66.6 — кільця для 57.1"),

    WheelSpec("VW Sharan / SEAT Alhambra 2010+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET42 R16; R18 ET33–50 OK"),

    WheelSpec("VW Caddy III/IV 2004+",
              pcd="5x112", et_min=45, et_max=55, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET55 R15; ET45–55 OK"),

    WheelSpec("VW Transporter T5/T6 2003+",
              pcd="5x120", et_min=55, et_max=62, dia=65.1,
              zoll=[16, 17, 18, 19, 20],
              notes="DIA 65.1! Stock ET62 R16; aftermarket ET55–62"),

    WheelSpec("VW ID.3 (E11) 2019+",
              pcd="5x112", et_min=38, et_max=54, dia=57.1,
              zoll=[18, 19, 20, 21],
              notes="R20 ET38–54 stock"),

    WheelSpec("VW ID.4 / ID.5 2020+",
              pcd="5x112", et_min=38, et_max=54, dia=57.1,
              zoll=[19, 20, 21],
              notes="R21 ET38–54 stock"),

    WheelSpec("VW ID.7 2023+",
              pcd="5x112", et_min=38, et_max=54, dia=57.1,
              zoll=[19, 20, 21],
              notes="R20 ET38 stock"),

    # ══ AUDI ══════════════════════════════════════════════════════════════════

    WheelSpec("Audi A1 (8X) 2010–2018",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET43 R16; S1 R18 ET35–43 OK"),

    WheelSpec("Audi A1 (GB) 2018+",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET43 R16; R18 ET35–43 OK"),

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

    WheelSpec("Audi A4 B5 (8D) 1994–2001",
              pcd="5x112", et_min=35, et_max=45, dia=57.1,
              zoll=[15, 16, 17],
              notes="Stock ET45 R15; R17 ET35 OK"),

    WheelSpec("Audi A4 B6/B7 (8E) 2000–2008",
              pcd="5x112", et_min=35, et_max=45, dia=57.1,
              zoll=[16, 17, 18],
              notes="Stock ET45 R16; RS4 R18 ET35 OK"),

    WheelSpec("Audi A4 B8 (8K) 2007–2015",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[16, 17, 18, 19],
              notes="DIA 66.6 — кільця для 57.1; ET28–45"),

    WheelSpec("Audi A4 B9 (8W) 2015+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; R19 ET28–45 stock"),

    WheelSpec("Audi A5 (8T/8F) 2007–2016",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; ET28–45 OK з кільцями"),

    WheelSpec("Audi A5 (F5) 2016+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[18, 19, 20],
              notes="DIA 66.6; R19 ET33 stock"),

    WheelSpec("Audi A6 C5 (4B) 1997–2005",
              pcd="5x112", et_min=35, et_max=45, dia=57.1,
              zoll=[16, 17, 18],
              notes="Stock ET45 R16; RS6 R18 ET35 OK"),

    WheelSpec("Audi A6 C6 (4F) 2004–2011",
              pcd="5x112", et_min=35, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; ET35–45 OK"),

    WheelSpec("Audi A6 C7 (4G) 2011–2018",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; R18 ET28–45 stock"),

    WheelSpec("Audi A6 C8 (4K) 2018+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="DIA 66.6; R20 ET28–45 stock"),

    WheelSpec("Audi A7 (4G/4K) 2010+",
              pcd="5x112", et_min=28, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="DIA 66.6; R20 ET28–45 stock"),

    WheelSpec("Audi A8 D4/D5 2009+",
              pcd="5x112", et_min=25, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="DIA 66.6; R20 ET25–45 stock"),

    WheelSpec("Audi Q2 (GA) 2016+",
              pcd="5x112", et_min=38, et_max=50, dia=57.1,
              zoll=[16, 17, 18, 19],
              notes="Stock ET43 R17; R19 ET38–50 OK"),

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
              notes="DIA 66.6; R20 ET28–45 stock"),

    WheelSpec("Audi Q7 (4L) 2005–2015",
              pcd="5x130", et_min=50, et_max=60, dia=71.6,
              zoll=[18, 19, 20, 21],
              notes="5x130 — Porsche/Touareg PCD"),

    WheelSpec("Audi Q7 (4M) 2015+",
              pcd="5x112", et_min=25, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21, 22],
              notes="DIA 66.6; R20 ET25–45 stock"),

    WheelSpec("Audi Q8 (4M) 2018+",
              pcd="5x112", et_min=25, et_max=45, dia=66.6,
              zoll=[20, 21, 22],
              notes="DIA 66.6; R21 ET25–45 stock"),

    WheelSpec("Audi TT (8N) 1998–2006",
              pcd="5x100", et_min=35, et_max=43, dia=57.1,
              zoll=[17, 18],
              notes="5x100; TT 225 R17 ET35 OK"),

    WheelSpec("Audi TT (8J/8S) 2006+",
              pcd="5x112", et_min=38, et_max=52, dia=57.1,
              zoll=[17, 18, 19, 20],
              notes="Stock ET52 R17; TTS/TTRS R19 ET38–52 OK"),

    WheelSpec("Audi e-tron / Q8 e-tron 2018+",
              pcd="5x112", et_min=25, et_max=45, dia=66.6,
              zoll=[19, 20, 21, 22],
              notes="DIA 66.6; R20 ET25–45 stock"),

    # ══ ŠKODA ══════════════════════════════════════════════════════════════════

    WheelSpec("Škoda Fabia I/II (6Y/5J) 1999–2014",
              pcd="5x100", et_min=38, et_max=46, dia=57.1,
              zoll=[14, 15, 16, 17],
              notes="Stock ET46 R14; R16 ET38–46 OK"),

    WheelSpec("Škoda Fabia III/IV (NJ/PJ) 2014+",
              pcd="5x100", et_min=38, et_max=46, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET46 R15; R17 ET38–46 OK"),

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

    WheelSpec("Škoda Superb I/II (3U/3T) 2001–2015",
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

    WheelSpec("Škoda Enyaq (5AZ) 2020+",
              pcd="5x112", et_min=38, et_max=54, dia=57.1,
              zoll=[19, 20, 21],
              notes="R20 ET38–54 stock"),

    # ══ SEAT / CUPRA ══════════════════════════════════════════════════════════

    WheelSpec("SEAT Ibiza III/IV (6L/6J) 2002–2017",
              pcd="5x100", et_min=35, et_max=46, dia=57.1,
              zoll=[14, 15, 16, 17],
              notes="Stock ET46 R15; FR R17 ET35–46 OK"),

    WheelSpec("SEAT Ibiza V (KJ) 2017+",
              pcd="5x100", et_min=38, et_max=46, dia=57.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET46 R16; FR R18 ET38–46 OK"),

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
              notes="R18 ET38–51 stock; Cupra R20 ET40–51 OK"),

    WheelSpec("SEAT Ateca / Cupra Ateca 2016+",
              pcd="5x112", et_min=33, et_max=50, dia=57.1,
              zoll=[17, 18, 19],
              notes="Stock ET33 R17; Cupra R19 ET40–50 OK"),

    WheelSpec("Cupra Formentor 2020+",
              pcd="5x112", et_min=38, et_max=51, dia=57.1,
              zoll=[18, 19, 20],
              notes="Stock ET45 R18; R20 ET38–51 OK"),

    WheelSpec("Cupra Born 2021+",
              pcd="5x112", et_min=38, et_max=54, dia=57.1,
              zoll=[18, 19, 20],
              notes="Stock ET38 R18; R20 ET40–54 OK"),

    # ══ BMW ════════════════════════════════════════════════════════════════════

    WheelSpec("BMW 1er E81/E87 2004–2011",
              pcd="5x120", et_min=20, et_max=47, dia=72.6,
              zoll=[16, 17, 18],
              notes="Stock ET47 R16; M-Sport R18 ET20–47 OK"),

    WheelSpec("BMW 1er F20/F21 2011–2019",
              pcd="5x120", et_min=25, et_max=47, dia=72.6,
              zoll=[16, 17, 18, 19],
              notes="Stock ET47 R16; M135i R18 ET25–47 OK"),

    WheelSpec("BMW 1er F40 2019+",
              pcd="5x112", et_min=30, et_max=45, dia=66.6,
              zoll=[17, 18, 19],
              notes="Перейшов на 5x112! DIA 66.6"),

    WheelSpec("BMW 2er F22/F23/F45 2013–2021",
              pcd="5x120", et_min=25, et_max=47, dia=72.6,
              zoll=[17, 18, 19, 20],
              notes="Stock ET47 R17; M240i R18 ET25–47 OK"),

    WheelSpec("BMW 2er G42/U06 2021+",
              pcd="5x112", et_min=30, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="5x112! DIA 66.6; R18 ET30–45 stock"),

    WheelSpec("BMW 3er E46 1998–2006",
              pcd="5x120", et_min=20, et_max=47, dia=72.6,
              zoll=[16, 17, 18, 19],
              notes="Stock ET47 R16; M3 R18 ET20–40 OK"),

    WheelSpec("BMW 3er E90/E91/E92/E93 2005–2012",
              pcd="5x120", et_min=20, et_max=47, dia=72.6,
              zoll=[16, 17, 18, 19],
              notes="Stock ET34 R17; M3 R18 ET20–40 OK"),

    WheelSpec("BMW 3er F30/F31/F34 2011–2018",
              pcd="5x120", et_min=25, et_max=47, dia=72.6,
              zoll=[16, 17, 18, 19, 20],
              notes="Stock ET34 R17; M-Sport R19 ET25–47 OK"),

    WheelSpec("BMW 3er G20/G21 2018+",
              pcd="5x112", et_min=26, et_max=40, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="5x112! DIA 66.6; R19 ET26–40 stock"),

    WheelSpec("BMW 4er F32/F33/F36 2013–2020",
              pcd="5x120", et_min=25, et_max=47, dia=72.6,
              zoll=[17, 18, 19, 20],
              notes="Stock ET34 R18; M4 R19 ET25–47 OK"),

    WheelSpec("BMW 4er G22/G23/G26 2020+",
              pcd="5x112", et_min=26, et_max=40, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="5x112! DIA 66.6; R19 ET26 stock"),

    WheelSpec("BMW 5er E60/E61 2003–2010",
              pcd="5x120", et_min=20, et_max=43, dia=72.6,
              zoll=[16, 17, 18, 19, 20],
              notes="Stock ET43 R17; M5 R19 ET20–33 OK"),

    WheelSpec("BMW 5er F10/F11 2010–2016",
              pcd="5x120", et_min=20, et_max=43, dia=72.6,
              zoll=[17, 18, 19, 20],
              notes="Stock ET43 R17; M5 R20 ET20–33 OK"),

    WheelSpec("BMW 5er G30/G31 2016+",
              pcd="5x112", et_min=26, et_max=40, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="5x112! DIA 66.6; R18 ET26–40 stock"),

    WheelSpec("BMW 6er E63/E64 2003–2010",
              pcd="5x120", et_min=20, et_max=43, dia=72.6,
              zoll=[18, 19, 20],
              notes="Stock ET43 R18; M6 R19 ET20–33 OK"),

    WheelSpec("BMW 7er E65/E66 2001–2008",
              pcd="5x120", et_min=20, et_max=43, dia=72.6,
              zoll=[18, 19, 20],
              notes="Stock ET43 R18"),

    WheelSpec("BMW 7er F01/F02 2008–2015",
              pcd="5x120", et_min=20, et_max=43, dia=72.6,
              zoll=[18, 19, 20],
              notes="Stock ET43 R18; ET20–43 aftermarket"),

    WheelSpec("BMW X1 E84 2009–2015",
              pcd="5x120", et_min=30, et_max=47, dia=72.6,
              zoll=[17, 18, 19],
              notes="Stock ET47 R17; xDrive R18 ET30–47"),

    WheelSpec("BMW X1 F48 2015–2022",
              pcd="5x112", et_min=30, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="5x112! DIA 66.6; R18 ET30–45 stock"),

    WheelSpec("BMW X2 F39 2017+",
              pcd="5x112", et_min=30, et_max=45, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="5x112! DIA 66.6; R18 ET30–45 stock"),

    WheelSpec("BMW X3 E83 2003–2010",
              pcd="5x120", et_min=30, et_max=47, dia=72.6,
              zoll=[17, 18, 19, 20],
              notes="Stock ET47 R17; ET30–47 aftermarket"),

    WheelSpec("BMW X3 F25 2010–2017",
              pcd="5x120", et_min=25, et_max=43, dia=72.6,
              zoll=[17, 18, 19, 20],
              notes="Stock ET43 R17; M-Sport R20 ET25–43 OK"),

    WheelSpec("BMW X3 G01 / X4 G02 2017+",
              pcd="5x112", et_min=26, et_max=40, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="5x112! DIA 66.6; R19 ET26–40 stock"),

    WheelSpec("BMW X5 E53 1999–2006",
              pcd="5x120", et_min=30, et_max=48, dia=74.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 74.1; Stock ET48 R18"),

    WheelSpec("BMW X5 E70/F15 2006–2018",
              pcd="5x120", et_min=25, et_max=48, dia=74.1,
              zoll=[18, 19, 20, 21],
              notes="DIA 74.1; Stock ET48 R18; M-Sport R20"),

    WheelSpec("BMW X5 G05 / X6 G06 2018+",
              pcd="5x112", et_min=26, et_max=40, dia=66.6,
              zoll=[19, 20, 21, 22],
              notes="5x112! DIA 66.6; R21 ET26–40 stock"),

    # ══ MERCEDES ══════════════════════════════════════════════════════════════

    WheelSpec("Mercedes A-Klasse W168 1997–2004",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[15, 16, 17],
              notes="DIA 66.6; Stock ET50 R15"),

    WheelSpec("Mercedes A-Klasse W169 2004–2012",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[15, 16, 17, 18],
              notes="DIA 66.6; Stock ET50 R16; AMG R18 OK"),

    WheelSpec("Mercedes A-Klasse W176/W177 2012+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[16, 17, 18, 19, 20],
              notes="DIA 66.6; AMG R18/R19 ET35–50 OK"),

    WheelSpec("Mercedes B-Klasse W245/W246/W247 2005+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[16, 17, 18, 19],
              notes="DIA 66.6; Stock ET50 R16"),

    WheelSpec("Mercedes C-Klasse W202 1993–2000",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[15, 16, 17],
              notes="DIA 66.6; Stock ET45 R15"),

    WheelSpec("Mercedes C-Klasse W203 2000–2007",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[16, 17, 18],
              notes="DIA 66.6; AMG R18 ET35–50 OK"),

    WheelSpec("Mercedes C-Klasse W204 2007–2014",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[16, 17, 18, 19],
              notes="DIA 66.6! ET35–50 OK; кільця для 57.1"),

    WheelSpec("Mercedes C-Klasse W205 2014–2021",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6! ET35–50 OK; кільця для 57.1"),

    WheelSpec("Mercedes C-Klasse W206 2021+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[18, 19, 20],
              notes="DIA 66.6; R18 ET35 stock"),

    WheelSpec("Mercedes E-Klasse W210 1995–2002",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[15, 16, 17, 18],
              notes="DIA 66.6; Stock ET45 R15"),

    WheelSpec("Mercedes E-Klasse W211 2002–2009",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[16, 17, 18, 19],
              notes="DIA 66.6; AMG R19 ET35–50 OK"),

    WheelSpec("Mercedes E-Klasse W212 2009–2016",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; ET35–50 OK"),

    WheelSpec("Mercedes E-Klasse W213 2016+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; R18 ET35 stock"),

    WheelSpec("Mercedes GLA X156/H247 2013+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.6; AMG R19 ET35–50 OK"),

    WheelSpec("Mercedes GLB X247 2019+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[18, 19, 20],
              notes="DIA 66.6; R18 ET35 stock"),

    WheelSpec("Mercedes GLC X253/C253 2015+",
              pcd="5x112", et_min=35, et_max=50, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="DIA 66.6; ET35–50 OK; кільця для 57.1"),

    WheelSpec("Mercedes GLE W166/C292/W167 2015+",
              pcd="5x112", et_min=31, et_max=50, dia=66.6,
              zoll=[19, 20, 21, 22],
              notes="DIA 66.6; R20 ET31–50 stock"),

    # ══ OPEL ══════════════════════════════════════════════════════════════════

    WheelSpec("Opel Corsa C/D/E (X01/S07/E) 2000–2019",
              pcd="4x100", et_min=35, et_max=49, dia=56.6,
              zoll=[14, 15, 16, 17],
              notes="DIA 56.6; Stock ET49 R15; OPC R17 ET35–49"),

    WheelSpec("Opel Corsa F (X1.2) 2019+",
              pcd="4x100", et_min=35, et_max=49, dia=56.6,
              zoll=[16, 17, 18],
              notes="DIA 56.6; Stock ET49 R16"),

    WheelSpec("Opel Astra G (T98) 1998–2004",
              pcd="5x110", et_min=35, et_max=49, dia=65.1,
              zoll=[15, 16, 17],
              notes="DIA 65.1; Stock ET49 R15; OPC R17 ET35"),

    WheelSpec("Opel Astra H (A04) 2004–2009",
              pcd="5x110", et_min=35, et_max=49, dia=65.1,
              zoll=[16, 17, 18],
              notes="DIA 65.1; Stock ET49 R16; OPC R18 ET35"),

    WheelSpec("Opel Astra J (P10) 2009–2015",
              pcd="5x110", et_min=35, et_max=49, dia=65.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 65.1; Stock ET49 R16; OPC R19 ET35"),

    WheelSpec("Opel Astra K (B16) 2015–2021",
              pcd="5x105", et_min=38, et_max=45, dia=56.6,
              zoll=[16, 17, 18],
              notes="DIA 56.6; 5x105! Stock ET45 R16"),

    WheelSpec("Opel Astra L 2021+",
              pcd="5x108", et_min=27, et_max=41, dia=63.4,
              zoll=[16, 17, 18, 19],
              notes="DIA 63.4; 5x108! Stock ET41 R16"),

    WheelSpec("Opel Insignia A/B (G09/Z18) 2008+",
              pcd="5x110", et_min=35, et_max=50, dia=65.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 65.1; Stock ET50 R17; OPC R20 ET35"),

    WheelSpec("Opel Mokka A/B (J13) 2012+",
              pcd="5x105", et_min=38, et_max=45, dia=56.6,
              zoll=[17, 18, 19],
              notes="DIA 56.6; 5x105! Stock ET45 R17"),

    WheelSpec("Opel Zafira B/C (A05/P12) 2005+",
              pcd="5x110", et_min=35, et_max=49, dia=65.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 65.1; Stock ET49 R16; OPC R18 ET35"),

    # ══ FORD ══════════════════════════════════════════════════════════════════

    WheelSpec("Ford Fiesta VI/VII (JA8/AJ) 2008+",
              pcd="4x108", et_min=37, et_max=52.5, dia=63.4,
              zoll=[15, 16, 17, 18],
              notes="DIA 63.4; Stock ET52.5 R15; ST R18 ET37"),

    WheelSpec("Ford Focus II (DA3) 2004–2011",
              pcd="5x108", et_min=40, et_max=52.5, dia=63.4,
              zoll=[16, 17, 18],
              notes="DIA 63.4; Stock ET52.5 R16; ST R18 ET40"),

    WheelSpec("Ford Focus III (DYB) 2011–2018",
              pcd="5x108", et_min=40, et_max=52.5, dia=63.4,
              zoll=[16, 17, 18, 19],
              notes="DIA 63.4; Stock ET52.5 R16; ST R19 ET40"),

    WheelSpec("Ford Focus IV (DEH) 2018+",
              pcd="5x108", et_min=40, et_max=52.5, dia=63.4,
              zoll=[17, 18, 19, 20],
              notes="DIA 63.4; Stock ET52.5 R17; ST R19 ET40"),

    WheelSpec("Ford Mondeo IV/V (BA7/CD391) 2007+",
              pcd="5x108", et_min=40, et_max=52.5, dia=63.4,
              zoll=[17, 18, 19, 20],
              notes="DIA 63.4; Stock ET52.5 R17"),

    WheelSpec("Ford Kuga I/II/III (CBS/DM2/CX482) 2008+",
              pcd="5x108", et_min=40, et_max=52.5, dia=63.4,
              zoll=[17, 18, 19, 20],
              notes="DIA 63.4; Stock ET52.5 R17; ST-Line R19 ET40"),

    WheelSpec("Ford Puma (CX430) 2019+",
              pcd="5x108", et_min=40, et_max=52.5, dia=63.4,
              zoll=[17, 18, 19],
              notes="DIA 63.4; Stock ET52.5 R17; ST R19 ET40"),

    WheelSpec("Ford Mustang VI (S550) 2015+",
              pcd="5x114.3", et_min=35, et_max=55, dia=70.5,
              zoll=[18, 19, 20],
              notes="DIA 70.5; Stock ET55 R18; GT350 R19 ET35"),

    # ══ TOYOTA ════════════════════════════════════════════════════════════════

    WheelSpec("Toyota Yaris XP10/XP130/XP210 1999+",
              pcd="4x100", et_min=35, et_max=45, dia=54.1,
              zoll=[14, 15, 16, 17],
              notes="DIA 54.1; Stock ET45 R15; GR R17 ET35"),

    WheelSpec("Toyota Corolla E120/E150/E210 2001+",
              pcd="5x100", et_min=39, et_max=45, dia=54.1,
              zoll=[15, 16, 17, 18],
              notes="DIA 54.1; Stock ET45 R15; GR R18 ET39"),

    WheelSpec("Toyota Camry XV50/XV70 2011+",
              pcd="5x114.3", et_min=35, et_max=45, dia=60.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 60.1; Stock ET45 R16; TRD R19 ET35"),

    WheelSpec("Toyota RAV4 XA30/XA40/XA50 2005+",
              pcd="5x114.3", et_min=35, et_max=45, dia=60.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 60.1; Stock ET45 R17; TRD R20 ET35"),

    WheelSpec("Toyota C-HR (AX10) 2016+",
              pcd="5x114.3", et_min=35, et_max=45, dia=60.1,
              zoll=[17, 18, 19],
              notes="DIA 60.1; Stock ET45 R17; GR R19 ET35"),

    WheelSpec("Toyota Land Cruiser 200 (J200) 2007–2021",
              pcd="5x150", et_min=48, et_max=60, dia=110.1,
              zoll=[18, 19, 20],
              notes="DIA 110.1; 5x150! Stock ET60 R18"),

    WheelSpec("Toyota GR86 / Subaru BRZ 2021+",
              pcd="5x114.3", et_min=48, et_max=55, dia=56.1,
              zoll=[17, 18, 19],
              notes="DIA 56.1; Stock ET48 R17; TRD R18 ET48"),

    # ══ HONDA ══════════════════════════════════════════════════════════════════

    WheelSpec("Honda Civic VII/VIII/IX (EP/FD/FB) 2000–2015",
              pcd="5x114.3", et_min=45, et_max=55, dia=64.1,
              zoll=[15, 16, 17, 18],
              notes="DIA 64.1; Stock ET55 R15; Type R R18 ET45"),

    WheelSpec("Honda Civic X/XI (FC/FL) 2016+",
              pcd="5x114.3", et_min=45, et_max=55, dia=64.1,
              zoll=[16, 17, 18, 19, 20],
              notes="DIA 64.1; Type R R20 ET45 stock"),

    WheelSpec("Honda Accord VII/VIII/IX/X (CL/CM/CU/CV) 2002+",
              pcd="5x114.3", et_min=45, et_max=55, dia=64.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 64.1; Stock ET55 R16; Sport R18 ET45"),

    WheelSpec("Honda CR-V III/IV/V (RE/RM/RW) 2006+",
              pcd="5x114.3", et_min=45, et_max=55, dia=64.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 64.1; Stock ET55 R16"),

    WheelSpec("Honda HR-V (RU/RS) 2015+",
              pcd="5x114.3", et_min=45, et_max=55, dia=64.1,
              zoll=[16, 17, 18],
              notes="DIA 64.1; Stock ET55 R16"),

    # ══ MAZDA ══════════════════════════════════════════════════════════════════

    WheelSpec("Mazda 3 BK/BL/BM/BP 2003+",
              pcd="5x114.3", et_min=45, et_max=55, dia=67.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 67.1; Stock ET50 R16; MPS/Turbo R18 ET45"),

    WheelSpec("Mazda 6 GG/GH/GJ/GL 2002+",
              pcd="5x114.3", et_min=45, et_max=55, dia=67.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 67.1; Stock ET50 R16; MPS R18 ET45"),

    WheelSpec("Mazda CX-5 KE/KF 2012+",
              pcd="5x114.3", et_min=45, et_max=55, dia=67.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 67.1; Stock ET50 R17; Turbo R19 ET45"),

    WheelSpec("Mazda CX-30 (DM) 2019+",
              pcd="5x114.3", et_min=45, et_max=55, dia=67.1,
              zoll=[16, 17, 18],
              notes="DIA 67.1; Stock ET50 R16; R18 ET45"),

    WheelSpec("Mazda MX-5 ND 2015+",
              pcd="5x114.3", et_min=45, et_max=55, dia=67.1,
              zoll=[16, 17, 18],
              notes="DIA 67.1; Stock ET50 R16"),

    # ══ HYUNDAI / KIA ══════════════════════════════════════════════════════════

    WheelSpec("Hyundai i30 FD/GD/PD 2007+",
              pcd="5x114.3", et_min=45, et_max=52, dia=67.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 67.1; Stock ET52 R16; N R19 ET45"),

    WheelSpec("Hyundai Tucson TL/NX4 2015+",
              pcd="5x114.3", et_min=48, et_max=52, dia=67.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 67.1; Stock ET52 R17; N-Line R19 ET48"),

    WheelSpec("Hyundai Santa Fe TM/MX5 2018+",
              pcd="5x114.3", et_min=48, et_max=52, dia=67.1,
              zoll=[18, 19, 20],
              notes="DIA 67.1; Stock ET52 R18"),

    WheelSpec("Kia Ceed I/II/III (ED/JD/CD) 2006+",
              pcd="5x114.3", et_min=45, et_max=52, dia=67.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 67.1; Stock ET52 R16; GT R18 ET45"),

    WheelSpec("Kia Sportage III/IV/V (SL/QL/NQ5) 2010+",
              pcd="5x114.3", et_min=48, et_max=52, dia=67.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 67.1; Stock ET52 R17; GT-Line R19 ET48"),

    WheelSpec("Kia Stinger (CK) 2017+",
              pcd="5x114.3", et_min=40, et_max=52, dia=67.1,
              zoll=[18, 19, 20],
              notes="DIA 67.1; Stock ET52 R19 GT; ET40 aftermarket"),

    # ══ RENAULT ════════════════════════════════════════════════════════════════

    WheelSpec("Renault Clio III/IV (R0/BH) 2005–2019",
              pcd="4x100", et_min=36, et_max=49, dia=60.1,
              zoll=[15, 16, 17, 18],
              notes="DIA 60.1; Stock ET49 R15; RS R18 ET36"),

    WheelSpec("Renault Clio V (BJA) 2019+",
              pcd="4x100", et_min=36, et_max=49, dia=60.1,
              zoll=[16, 17, 18],
              notes="DIA 60.1; Stock ET49 R16; RS Line R18 ET36"),

    WheelSpec("Renault Megane II/III/IV (BM/DZ/B9) 2002+",
              pcd="5x108", et_min=40, et_max=50, dia=60.1,
              zoll=[16, 17, 18, 19, 20],
              notes="DIA 60.1; Stock ET50 R16; RS R18 ET40"),

    WheelSpec("Renault Kadjar (HFE) 2015+",
              pcd="5x114.3", et_min=40, et_max=50, dia=66.1,
              zoll=[17, 18, 19, 20],
              notes="DIA 66.1; Stock ET50 R17"),

    WheelSpec("Renault Arkana (XJA) 2019+",
              pcd="5x114.3", et_min=40, et_max=50, dia=66.1,
              zoll=[17, 18, 19],
              notes="DIA 66.1; Stock ET50 R17"),

    # ══ VOLVO ══════════════════════════════════════════════════════════════════

    WheelSpec("Volvo V40 (525/526) 2012–2019",
              pcd="5x108", et_min=40, et_max=50, dia=63.4,
              zoll=[16, 17, 18, 19],
              notes="DIA 63.4; Stock ET50 R16; R-Design R18 ET40"),

    WheelSpec("Volvo V60/S60 I/II (155/157/224/227) 2010+",
              pcd="5x108", et_min=40, et_max=50, dia=63.4,
              zoll=[17, 18, 19, 20],
              notes="DIA 63.4; Stock ET50 R17; Polestar R20 ET40"),

    WheelSpec("Volvo XC60 (156/246) 2008+",
              pcd="5x108", et_min=40, et_max=50, dia=63.4,
              zoll=[17, 18, 19, 20, 21],
              notes="DIA 63.4; Stock ET50 R17; R-Design R20 ET40"),

    WheelSpec("Volvo XC90 (256) 2014+",
              pcd="5x108", et_min=40, et_max=50, dia=63.4,
              zoll=[19, 20, 21, 22],
              notes="DIA 63.4; Stock ET50 R19; R-Design R21 ET40"),

    # ══ PORSCHE ════════════════════════════════════════════════════════════════

    WheelSpec("Porsche 911 (991/992) 2011+",
              pcd="5x130", et_min=45, et_max=65, dia=71.6,
              zoll=[19, 20, 21],
              notes="5x130; Front ET45/Rear ET65 stock"),

    WheelSpec("Porsche Cayenne I/II (9PA/92A) 2002–2017",
              pcd="5x130", et_min=50, et_max=63, dia=71.6,
              zoll=[18, 19, 20, 21],
              notes="5x130; Stock ET63 R18; Turbo R21 ET50"),

    WheelSpec("Porsche Cayenne III (9YA) 2018+",
              pcd="5x130", et_min=50, et_max=63, dia=71.6,
              zoll=[19, 20, 21, 22],
              notes="5x130; Stock ET63 R19; Turbo R22 ET50"),

    WheelSpec("Porsche Macan I (95B) 2013–2023",
              pcd="5x112", et_min=26, et_max=45, dia=66.6,
              zoll=[18, 19, 20, 21],
              notes="5x112! DIA 66.6; Turbo R21 ET26–45"),

    WheelSpec("Porsche Panamera I/II (970/971) 2009+",
              pcd="5x130", et_min=50, et_max=65, dia=71.6,
              zoll=[18, 19, 20, 21],
              notes="5x130; Stock ET63 R18; Sport Turismo R21"),

    # ══ NISSAN ══════════════════════════════════════════════════════════════════

    WheelSpec("Nissan Qashqai J10/J11/J12 2006+",
              pcd="5x114.3", et_min=40, et_max=50, dia=66.1,
              zoll=[16, 17, 18, 19, 20],
              notes="DIA 66.1; Stock ET50 R17; N-Sport R19 ET40"),

    WheelSpec("Nissan X-Trail T30/T31/T32 2001+",
              pcd="5x114.3", et_min=40, et_max=50, dia=66.1,
              zoll=[16, 17, 18, 19, 20],
              notes="DIA 66.1; Stock ET50 R17"),

    WheelSpec("Nissan Juke (F15/F16) 2010+",
              pcd="5x114.3", et_min=40, et_max=50, dia=66.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 66.1; Stock ET50 R17; Nismo R19 ET40"),

    # ══ SUBARU ══════════════════════════════════════════════════════════════════

    WheelSpec("Subaru Impreza GC/GD/GE/GP 1992–2016",
              pcd="5x100", et_min=48, et_max=55, dia=56.1,
              zoll=[15, 16, 17, 18],
              notes="DIA 56.1; Stock ET55 R15; WRX STI R17 ET48"),

    WheelSpec("Subaru Impreza GK/GT/G5 2016+",
              pcd="5x100", et_min=48, et_max=55, dia=56.1,
              zoll=[16, 17, 18],
              notes="DIA 56.1; Stock ET55 R16; Sport R18 ET48"),

    WheelSpec("Subaru Forester SG/SH/SJ/SK 2002+",
              pcd="5x100", et_min=48, et_max=55, dia=56.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 56.1; Stock ET55 R16; XT R18 ET48"),

    WheelSpec("Subaru Outback BP/BR/BS/BT 2003+",
              pcd="5x100", et_min=48, et_max=55, dia=56.1,
              zoll=[16, 17, 18, 19],
              notes="DIA 56.1; Stock ET55 R16; XT R18 ET48"),

    # ══ PEUGEOT ═══════════════════════════════════════════════════════════════

    WheelSpec("Peugeot 206 (2) 1998–2012",
              pcd="4x108", et_min=25, et_max=34, dia=65.1,
              zoll=[14, 15, 16, 17],
              notes="Stock ET34 R14, ET28 R15; GTi/RC R16/R17 ET28 OK"),

    WheelSpec("Peugeot 207 (W) 2006–2015",
              pcd="4x108", et_min=23, et_max=30, dia=65.1,
              zoll=[15, 16, 17],
              notes="Stock ET27 R15, ET26 R16; RC R17 ET26 OK"),

    WheelSpec("Peugeot 208 (CA/CC/UB) 2012+",
              pcd="4x108", et_min=23, et_max=32, dia=65.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET25 R15/R16; GTI R17 ET25; R18 ET32 OK"),

    WheelSpec("Peugeot 307 (3) 2001–2008",
              pcd="4x108", et_min=25, et_max=31, dia=65.1,
              zoll=[15, 16, 17],
              notes="Stock ET31 R15; ET27 R16; R17 ET25–31 OK"),

    WheelSpec("Peugeot 308 I (4) 2007–2013",
              pcd="4x108", et_min=25, et_max=32, dia=65.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET32 R15, ET27 R16; II/III покоління перейшли на 5x108!"),

    WheelSpec("Peugeot Partner I/II 1996–2018",
              pcd="4x108", et_min=23, et_max=30, dia=65.1,
              zoll=[14, 15, 16],
              notes="Stock ET30 R14; Partner Tepee II stock ET27 R15/R16"),

    WheelSpec("Peugeot 2008 I (CU) 2013–2019",
              pcd="4x108", et_min=20, et_max=30, dia=65.1,
              zoll=[15, 16, 17],
              notes="Stock ET25 R16, ET20 R17; II покоління перейшло на 4x108 DIA 65.1 ET32"),

    # ══ CITROËN ═══════════════════════════════════════════════════════════════

    WheelSpec("Citroën C3 I/II/III 2002+",
              pcd="4x108", et_min=20, et_max=30, dia=65.1,
              zoll=[15, 16, 17],
              notes="Stock ET27 R15, ET23 R16; Picasso ET23–25 OK"),

    WheelSpec("Citroën C4 I/II 2004–2018",
              pcd="4x108", et_min=25, et_max=32, dia=65.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET27 R15, ET32 R16; Loeb/VTS R17/R18 ET26 OK; III ген на 5x108"),

    WheelSpec("Citroën Berlingo I/II 1996–2018",
              pcd="4x108", et_min=23, et_max=30, dia=65.1,
              zoll=[14, 15, 16],
              notes="Параметри повністю ідентичні до Peugeot Partner; III ген на 5x108"),

    WheelSpec("Citroën DS3 (S) 2009–2019",
              pcd="4x108", et_min=23, et_max=30, dia=65.1,
              zoll=[15, 16, 17, 18],
              notes="Stock ET27 R16, ET25 R17"),

    WheelSpec("Citroën Xsara Picasso (C) 1999–2010",
              pcd="4x108", et_min=15, et_max=25, dia=65.1,
              zoll=[15, 16],
              notes="Stock ET18 R15 — виліт трохи менший, ET27 може сісти заглибоко"),

]


# ══ Зведена база (всі авто) ════════════════════════════════════════════════════

from wheel_database_extra import EXTRA_RAW, TIRE_SIZES

ALL_DB: list[WheelSpec] = VAG_DB + [
    WheelSpec(m, pcd=pcd, et_min=et_min, et_max=et_max, dia=dia, zoll=list(zoll),
              notes=notes, tires=list(tires))
    for (m, pcd, et_min, et_max, dia, zoll, tires, notes) in EXTRA_RAW
]

# Для моделей з основної бази, де розмірів шин немає, підставляємо типові (з TIRE_SIZES).
for _spec in ALL_DB:
    if not _spec.tires:
        for _key, _sizes in TIRE_SIZES.items():
            if _key in _spec.model:
                _spec.tires = list(_sizes)
                break


# ══ Пошук ═════════════════════════════════════════════════════════════════════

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

    # Нормалізуємо pcd — щоб "5X112" / "5x112" / "5×112" збігались
    pcd = pcd.strip().lower()

    for spec in ALL_DB:
        issues:   list[str] = []
        warnings: list[str] = []

        if spec.pcd.lower() != pcd:
            results.append(FitResult(spec, "❌", [f"PCD {pcd} ≠ {spec.pcd}"]))
            continue

        if et < spec.et_min or et > spec.et_max:
            if et < spec.et_min - 10 or et > spec.et_max + 10:
                issues.append(f"ET{et} далеко поза діапазоном ET{spec.et_min}–{spec.et_max}")
            else:
                warnings.append(f"ET{et} поза ET{spec.et_min}–{spec.et_max} (можливо з проставками)")

        if zoll not in spec.zoll:
            warnings.append(f"R{zoll} не в стандартному списку {spec.zoll}")

        if dia:
            if dia > spec.dia + 0.5:
                issues.append(f"DIA {dia} > {spec.dia} — не сяде без переточки")
            elif abs(dia - spec.dia) > 0.5:
                warnings.append(f"DIA {dia} ≠ {spec.dia} — потрібні центрувальні кільця")

        if issues:
            status, reasons = "❌", issues + warnings
        elif warnings:
            status, reasons = "⚠️", warnings
        else:
            status, reasons = "✅", []

        results.append(FitResult(spec, status, reasons))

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
    """Форматує звіт для Telegram (Markdown)."""
    results = check_fitment(pcd, et, zoll, dia)

    dia_str = f" DIA {dia}" if dia else ""
    header  = f"🔍 *Перевірка: {pcd} ET{et} R{zoll}{dia_str}*\n\n"

    lines_ok, lines_warn, lines_bad = [], [], []

    for r in results:
        name = r.spec.model
        if r.status == "✅":
            line = f"✅ {name}"
            if r.spec.notes:
                line += f"\n    _{r.spec.notes}_"
            lines_ok.append(line)
        elif r.status == "⚠️":
            lines_warn.append(f"⚠️ {name}\n    _{'; '.join(r.reasons)}_")
        elif show_no_fit:
            lines_bad.append(f"❌ {name}: {'; '.join(r.reasons)}")

    parts = [header]
    if lines_ok:
        parts += ["*Підходить:*"] + lines_ok + [""]
    if lines_warn:
        parts += ["*Можливо (перевір):*"] + lines_warn + [""]
    if lines_bad:
        parts += ["*Не підходить:*"] + lines_bad

    if not lines_ok and not lines_warn:
        parts.append("😔 Жодного збігу в базі. Перевір PCD.")

    parts.append("\n_Завжди перевіряй на wheel-size.com або reifendirekt.de_")
    return "\n".join(parts)


# ══ Реверсний пошук: авто → параметри диска ══════════════════════════════════

import re as _re2

def _word_in(word: str, name: str) -> bool:
    """
    Слово запиту в назві моделі. Римські цифри (vii, v, iv) — лише цілим словом, щоб «golf vii»
    не знаходив ще й «golf viii». Інші слова — як раніше, підрядок.
    """
    if _re2.fullmatch(r"[ivx]+", word):
        return bool(_re2.search(rf"(?<![a-z0-9]){word}(?![a-z0-9])", name))
    return word in name


def search_by_car(query: str) -> tuple[list[WheelSpec], bool]:
    """
    Шукає авто в ALL_DB за назвою (нечутливо до регістру, частковий збіг).
    Повертає (список WheelSpec, is_exact):
      - is_exact=True  — знайдено звичайним точним пошуком (всі слова —
                          підрядки назви моделі), як і раніше.
      - is_exact=False — точних збігів не було, це результат нечіткого
                          пошуку (rapidfuzz) на випадок одруку
                          ("octavja" → Octavia, "bmv 3 series" → BMW 3er).

    Приклади запитів:
      "BMW 3er E46"   → точний збіг по моделі
      "Golf 7"        → знайде VW Golf VII (5G)
      "octavia"       → всі Octavia
      "5x112 ET40"    → не для цієї функції, використовуй parse_wheel_string
    """
    q = query.strip().lower()

    # Нормалізація популярних скорочень
    aliases = {
        r"\bgolf\s*7\b":       "golf vii",
        r"\bgolf\s*6\b":       "golf vi",
        r"\bgolf\s*5\b":       "golf v",
        r"\bgolf\s*4\b":       "golf iv",
        r"\bgolf\s*8\b":       "golf viii",
        r"\b3er\b":            "3er",
        r"\b5er\b":            "5er",
        r"\b7er\b":            "7er",
        r"\baudi\s*a3\b":      "audi a3",
        r"\baudi\s*a4\b":      "audi a4",
        r"\bocty\b":           "octavia",
        r"\bskoda\b":          "škoda",
        r"\bskoda\b":          "škoda",
        r"\bmerce\b":          "mercedes",
        r"\bmerc\b":           "mercedes",
        r"\bopel\s*astra\s*g\b": "astra g",
        r"\bopel\s*astra\s*h\b": "astra h",
        r"\bopel\s*astra\s*j\b": "astra j",
        r"\bopel\s*astra\s*k\b": "astra k",
    }
    for pattern, replacement in aliases.items():
        q = _re2.sub(pattern, replacement, q)

    found = []
    words = [w for w in _re2.split(r"[\s/\-]+", q) if w]
    for spec in ALL_DB:
        name_lower = spec.model.lower()
        # Перевіряємо кожне слово запиту (всі мають бути присутні)
        if words and all(_word_in(w, name_lower) for w in words):
            found.append(spec)

    if found:
        return found, True

    # Точних збігів нема — пословний нечіткий пошук (одруки на кшталт «panta» → Panda).
    # Слово зараховується, якщо це підрядок назви або (для слів ≥4 символів) схоже на
    # будь-яке слово назви на ≥80%. Для 1–2 слів потрібні всі, для довших — всі, крім одного.
    if words:
        need = len(words) if len(words) <= 2 else len(words) - 1
        scored: list[tuple[int, int]] = []
        for i, spec in enumerate(ALL_DB):
            name = spec.model.lower()
            name_tokens = [t for t in _re2.split(r"[\s/\-()]+", name) if t]
            hit = 0
            for w in words:
                if _word_in(w, name):
                    hit += 1
                elif len(w) >= 4 and any(fuzz.ratio(w, t) >= 80 for t in name_tokens):
                    hit += 1
            if hit >= need and hit >= 1:
                scored.append((hit, i))
        if scored:
            scored.sort(key=lambda x: (-x[0], x[1]))
            return [ALL_DB[i] for _hit, i in scored[:5]], False

    # Останній шанс: загальна схожість рядка (з вищим порогом, ніж раніше — без випадкових збігів)
    choices = {i: spec.model.lower() for i, spec in enumerate(ALL_DB)}
    fuzzy_raw = process.extract(q, choices, scorer=fuzz.WRatio, limit=5, score_cutoff=78)
    fuzzy_found = [ALL_DB[key] for _matched, _score, key in fuzzy_raw]
    return fuzzy_found, False


def format_car_search_report(query: str, found: list[WheelSpec], is_exact: bool = True) -> str:
    """
    Форматує результат реверсного пошуку по авто для Telegram (Markdown).
    Повертає параметри дисків що підходять до авто + підказку для /fitment.

    is_exact=False — found прийшов із нечіткого пошуку (точних збігів не
    було), тож звіт відкривається попередженням "можливо ви мали на увазі".
    """
    if not found:
        return (
            f"🚗 *Авто не знайдено:* `{query}`\n\n"
            "Спробуй точніше, наприклад:\n"
            "`BMW 3er E46`, `Golf 7`, `Audi A4 B8`, `Octavia III`\n\n"
            "_База покриває: VW, Audi, Škoda, SEAT, BMW, Mercedes, Opel, Ford, "
            "Toyota, Honda, Mazda, Hyundai, Kia, Renault, Volvo, Porsche, Nissan, Subaru, "
            "Peugeot, Citroën_"
        )

    if is_exact:
        header = f"🚗 *Результати для:* `{query}`\n\n"
    else:
        header = (
            f"🤔 *Точного збігу для* `{query}` *нема, можливо ти мав на увазі:*\n\n"
        )
    lines  = [header]

    # ── Спочатку — що вже є на складі ────────────────────────────────────────
    # Перевіряємо КОЖЕН знайдений варіант авто ОКРЕМО (а не зливаємо PCD/ET
    # усіх кандидатів разом — інакше для авто з різним PCD/ET результат виходить
    # безглуздим: PCD береться від першого кандидата, а діапазон ET — від усіх
    # одразу, тож можна пропустити диски, що підходять іншому кандидату, або
    # навпаки показати такі, що не підходять жодному).
    seen_ids: set[str] = set()
    stock_lines: list[str] = []
    try:
        from sheets import find_felgen_for_car
        for spec in found:
            felgen = find_felgen_for_car(spec.pcd, spec.et_min, spec.et_max, spec.zoll)
            for f in felgen:
                fid = str(f.get("ID", "?"))
                if fid in seen_ids:
                    continue
                seen_ids.add(fid)
                reifen = f.get("Reifen", "")
                modell = f.get("Modell", "")
                grosse = f.get("Größe", "")
                pcd_f  = f.get("PCD", "")
                et_f   = f.get("ET", "")
                zoll_f = f.get("Zoll", "")
                dia_f  = f.get("DIA", "")
                preis  = f.get("Preis", "")
                is_grau = f.get("_status_norm") == "grau"
                icon = "🩶" if is_grau else "🔸"
                stock_lines.append(
                    f"{icon} *#{fid}* {reifen} {modell} _(підходить {spec.model})_\n"
                    f"   {grosse} | {pcd_f} ET{et_f} R{zoll_f}"
                    + (f" DIA {dia_f}" if dia_f else "")
                    + (f" | 💶 {preis}" if preis else "")
                    + (" | _сірий, уточни в мене_" if is_grau else "")
                )
    except Exception:
        pass

    if stock_lines:
        lines.append("✅ *Є на складі:*")
        lines.extend(stock_lines)
        lines.append("")  # порожній рядок-роздільник перед загальною базою

    # ── Далі — загальна довідка з бази підбору ───────────────────────────────
    for spec in found:
        zoll_str = ", ".join(f"R{z}" for z in spec.zoll)
        dia_str  = f" | DIA {spec.dia}" if spec.dia else ""
        width_str = f" | {spec.width_j[0]}–{spec.width_j[1]}J" if spec.width_j != (6.0, 9.0) else ""

        lines.append(
            f"🔹 *{spec.model}*\n"
            f"   PCD: `{spec.pcd}` | ET: `{spec.et_min}–{spec.et_max}`{dia_str}\n"
            f"   Розміри: `{zoll_str}`{width_str}\n"
        )
        if spec.notes:
            lines.append(f"   _{spec.notes}_\n")

    # Підказка для fitment-перевірки (беремо перший результат)
    first = found[0]
    example_et  = (first.et_min + first.et_max) // 2
    example_z   = first.zoll[len(first.zoll) // 2] if first.zoll else 17
    lines.append(
        f"\n💡 *Перевір свій диск:*\n"
        f"`/fitment {first.pcd} ET{example_et} {example_z}`"
    )

    lines.append("\n_Завжди перевіряй на wheel\\-size\\.com_")
    return "\n".join(lines)


# ══ Парсер рядка ══════════════════════════════════════════════════════════════

import re as _re

def parse_wheel_string(s: str) -> dict | None:
    """
    Парсить рядок типу:
      "5x112 ET40 R18 57.1"
      "8.5J x 18 | 5x112 | ET40 | DIA 57.1"
      "/fitment 5x112 ET35 18"
    """
    s = s.upper()
    result: dict = {}

    m = _re.search(r"(\d)X(\d{2,5}\.?\d*)", s)
    if m:
        result["pcd"] = f"{m.group(1)}x{m.group(2).rstrip('.')}"

    m = _re.search(r"ET\s*(-?\d+)", s)
    if m:
        result["et"] = int(m.group(1))

    # Zoll шукаємо в рядку БЕЗ PCD та ET: раніше «X11» з «5X112» читалось як R11.
    rest = _re.sub(r"\d\s*X\s*\d{2,5}\.?\d*", " ", s)
    rest = _re.sub(r"ET\s*-?\d+", " ", rest)
    m = (
        _re.search(r"(?<![A-Z])R\s*(\d{2})\b", rest)
        or _re.search(r"ZOLL\s*(\d{2})\b", rest)
        or _re.search(r"J\s*[X×]\s*(\d{2})\b", rest)
        or _re.search(r"\b(1[3-9]|2[0-4])\b", rest)
    )
    if m:
        result["zoll"] = int(m.group(1))

    m = _re.search(r"(?:DIA|NAB|CB)[^\d]*(\d{2,3}\.?\d*)", s)
    if m:
        result["dia"] = float(m.group(1))

    return result if "pcd" in result and "et" in result else None


def check_fitment_by_tyre_size(grosse: str) -> list[str]:
    """
    Повертає список моделей авто, для яких підходить розмір шини.
    grosse: рядок типу '215/55 R17', '205/60R16', '225/45R18' тощо.
    Логіка: шукає авто де zoll збігається з розміром шини.
    """
    import re

    # Підтримуємо формати: "195/60 R15", "195/60R15C", "195/60-15", "195/60 15"
    m = re.search(r"R\s*(\d{2})\b", grosse, re.IGNORECASE)
    if not m:
        # дефісний формат: "195/60-15" або просто число в кінці "195/60 15"
        m = re.search(r"[-\s](\d{2})\b\s*(?:C\b)?$", grosse.strip(), re.IGNORECASE)
    if not m:
        return []
    zoll = int(m.group(1))

    seen: set[str] = set()
    models: list[str] = []
    for spec in ALL_DB:
        if zoll in spec.zoll:
            short = re.sub(r"\s*\([^)]*\)\s*\d{4}.*", "", spec.model).strip()
            if short not in seen:
                seen.add(short)
                models.append(short)

    return models[:10]
