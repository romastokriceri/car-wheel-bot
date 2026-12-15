"""Тести для ka_validate і ka_templates. Запуск: python test_ka.py"""
from datetime import date

from ka_validate import parse_price, row_to_item, validate
from ka_templates import choose_template, render_defect, render_spare

TODAY = date(2026, 12, 12)
BRANDS = {"Pirelli", "Michelin", "Continental"}


def row(over=None):
    base = {2: "Доступно", 3: "42", 4: "Pirelli", 6: "205/55", 7: "R16", 8: "0320",
            9: "winter", 10: "4", 11: "5.5", 17: "80,00€"}
    base.update(over or {})
    cells = [""] * 20
    for col, val in base.items():
        cells[col - 1] = val
    return cells


def item_ok(**over):
    item = row_to_item(row())
    item.update({"photo_count": 3, "zustand": "Gut", "defects": [], "flagged_photos": 0})
    item.update(over)
    return item


def test_good_row():
    res = validate(item_ok(), BRANDS, TODAY)
    assert res.ok, res.errors


def test_dot_lost_zero():
    res = validate(row_to_item(row({8: "320"})) | {"photo_count": 1, "zustand": "Gut"}, BRANDS, TODAY)
    assert any("нуль" in e for e in res.errors), res.errors


def test_dot_future_year():
    res = validate(item_ok(dot="0199"), BRANDS, TODAY)
    assert any("DOT" in e for e in res.errors)


def test_tread_below_legal():
    res = validate(item_ok(tread=1.2), BRANDS, TODAY)
    assert any("нижче 1.6" in e for e in res.errors), res.errors


def test_brand_typo():
    res = validate(item_ok(marke="Pereli"), BRANDS, TODAY)
    assert any("Pereli" in e for e in res.errors)


def test_size_and_season():
    item = row_to_item(row({6: "2055", 9: "herbst"}))
    res = validate(item | {"photo_count": 1, "zustand": "Gut"}, BRANDS, TODAY)
    assert any("Розмір" in e for e in res.errors)
    assert any("Сезон" in e for e in res.errors)


def test_price_formats():
    assert parse_price("80,00€") == 80.0
    assert parse_price("1.240,00") == 1240.0
    assert parse_price("") == 0.0


def test_defect_needs_flagged_photo():
    res = validate(item_ok(defects=["Scheuerstelle an der Flanke"], zustand="Mängel kosmetisch"), BRANDS, TODAY)
    assert any("позначкою" in e for e in res.errors)


def test_choose_template():
    assert choose_template(item_ok()) == "standard"
    assert choose_template(item_ok(spare=True)) == "spare"
    assert choose_template(item_ok(zustand="Mängel kosmetisch")) == "defect"
    assert choose_template(item_ok(spare=True, defects=["Riss/Porosität"], zustand="Mängel kosmetisch")) == "defect"


def test_forbidden_phrase_blocked():
    item = item_ok(zustand="Mängel kosmetisch", defects=["Kratzer"], marke="Pirelli",
                   size="205/55 R16", type="reifen", set_count=4, free_text="wie neu, fast")
    try:
        render_defect(item)
    except ValueError as e:
        assert "wie neu" in str(e)
    else:
        raise AssertionError("фраза не заблокована")


def test_defect_render_not_road():
    item = item_ok(zustand="Defekt / nicht straßentauglich", defects=["Schnitt"], marke="Pirelli",
                   size="205/55 R16", type="reifen", set_count=4)
    title, text = render_defect(item)
    assert title.startswith("4x Pirelli 205/55 R16"), title
    assert "Ersatzteil" in text


def test_spare_notrad_and_vollrad():
    base = item_ok(spare=True, size="T125/70 R17", pcd="4x100", et="40", dia="54.1",
                   felgenart="Stahlfelge", zustand_text="Gebrauchsspuren", spare_kind="notrad")
    title, text = render_spare(base)
    assert title.startswith("Reserverad T125/70 R17 4x100 – Notrad"), title
    assert "Notrad nur für kurze Strecken" in text
    title2, text2 = render_spare(base | {"spare_kind": "vollrad"})
    assert "Vollrad" in title2 and "Notrad nur" not in text2


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"Усі тести пройшли: {len(tests)}")
