"""Один раз: відкриває Chromium із профілем агента, щоб ви увійшли в Kleinanzeigen самі.

Запуск:  python3 ka_login.py
Увійдіть у вікні (разом із будь-якою перевіркою, яку покаже сайт), потім натисніть Enter тут.
Профіль зберігається в .ka_profile — це ваша сесія, не додавайте його в git і нікому не надсилайте.
"""
from pathlib import Path

from playwright.sync_api import sync_playwright

PROFILE_DIR = Path(__file__).parent / ".ka_profile"

with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(str(PROFILE_DIR), headless=False)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto("https://www.kleinanzeigen.de/")
    input("Увійдіть в акаунт у відкритому вікні, потім натисніть Enter тут… ")
    ctx.close()
print("Профіль збережено.")
