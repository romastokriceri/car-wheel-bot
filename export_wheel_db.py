"""
export_wheel_db.py
──────────────────
Збирає wheel_database.py + wheel_database_extra.py в один wheel_db.json,
який читає сайт (WheelAds/api/cars.js).

Перевіряє кожен запис. Якщо є помилки — JSON НЕ пишеться.
Старий файл зберігається як wheel_db.json.bak.

Запуск (з папки car-wheel-bot):
    pip install rapidfuzz
    python export_wheel_db.py
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

import wheel_database as main_db
import wheel_database_extra as extra_db
from wheel_database import WheelSpec

# car-wheel-bot і WheelAds лежать поруч у C:\Users\Roma\Developer\
SITE_JSON = Path(__file__).resolve().parent.parent / "WheelAds" / "wheel_db.json"

PCD_RE = re.compile(r"^\d{1,2}x\d{2,3}(\.\d)?$")   # 5x112, 4x98, 5x114.3
BROKEN_CHARS = ("\ufffd", "?")                      # битий символ у тексті


def collect_specs() -> list[WheelSpec]:
    specs: list[WheelSpec] = []

    # Основна база: усі списки WheelSpec, що є в модулі (VAG_DB, BMW_DB, ...)
    for value in vars(main_db).values():
        if isinstance(value, list) and value and all(isinstance(x, WheelSpec) for x in value):
            specs.extend(value)

    # Доповнення: EXTRA_RAW = [(model, pcd, et_min, et_max, dia, zoll, tires, notes), ...]
    for raw in getattr(extra_db, "EXTRA_RAW", []):
        if len(raw) != 8:
            raise ValueError(f"EXTRA_RAW: очікую 8 полів, є {len(raw)}: {raw[:1]}")
        model, pcd, et_min, et_max, dia, zoll, tires, notes = raw
        specs.append(WheelSpec(model, pcd, et_min, et_max, dia, list(zoll),
                               notes=notes, tires=list(tires)))
    return specs


def check(spec: WheelSpec, seen: set) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    if not PCD_RE.match(spec.pcd):
        errors.append(f"PCD '{spec.pcd}' не схожий на 5x112")
    if spec.et_min > spec.et_max:
        errors.append(f"et_min {spec.et_min} > et_max {spec.et_max}")
    if not (50 <= float(spec.dia) <= 120):
        errors.append(f"DIA {spec.dia} поза 50–120")
    if not spec.zoll or any(not (12 <= z <= 24) for z in spec.zoll):
        errors.append(f"zoll {spec.zoll} поза 12–24")

    key = (spec.model, spec.pcd)
    if key in seen:
        warnings.append("дубль: та сама модель і PCD")
    seen.add(key)

    if not spec.tires:
        warnings.append("немає типових розмірів шин (tires пусто)")
    if any(ch in spec.notes for ch in BROKEN_CHARS):
        warnings.append("битий символ у notes — перевір кодування файлу")

    return errors, warnings


def main() -> int:
    specs = collect_specs()
    seen: set = set()
    records: list[dict] = []
    error_count = 0

    for spec in specs:
        errors, warnings = check(spec, seen)
        for msg in errors:
            print(f"ERROR  {spec.model}: {msg}")
        for msg in warnings:
            print(f"warn   {spec.model}: {msg}")
        error_count += len(errors)

        records.append({
            "model": spec.model,
            "pcd": spec.pcd,
            "et_min": spec.et_min,
            "et_max": spec.et_max,
            "dia": spec.dia,
            "zoll": list(spec.zoll),
            "notes": spec.notes,
            "tires": list(spec.tires),
        })

    print(f"\nЗаписів: {len(records)}, помилок: {error_count}")
    if error_count:
        print("JSON НЕ записано. Виправ помилки і запусти ще раз.")
        return 1

    if SITE_JSON.exists():
        shutil.copy2(SITE_JSON, SITE_JSON.with_suffix(".json.bak"))
    SITE_JSON.write_text(
        json.dumps(records, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"OK → {SITE_JSON}")
    print("Далі: перевір сайт локально або задеплой WheelAds (git push).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
