"""
image_processor.py
──────────────────
Обробка фото перед завантаженням на Cloudinary / передачею у Vision.

Три окремих сценарії:
  1. add_tire → Vision:      контраст підвищений, тільки в пам'яті, НЕ в Cloudinary
  2. add_tire → Cloudinary:  оригінал, тільки HEIC→JPEG + resize до 1600×1200
  3. addphoto / importphoto: файл без змін (тільки HEIC→JPEG якщо потрібно)
  4. post (генерація):       перевіряє URL, конвертує HEIC→JPEG, повертає байти

Залежності:
    pip install pillow pillow-heif
"""
from __future__ import annotations

import io
import logging
from PIL import Image, ImageEnhance, ImageOps

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    logging.getLogger(__name__).warning(
        "pillow-heif не встановлено — HEIC файли не підтримуються. "
        "Встановіть: pip install pillow-heif"
    )

logger = logging.getLogger(__name__)

MAX_WIDTH    = 1600
MAX_HEIGHT   = 1200
JPEG_QUALITY = 88   # 85–92 — оптимальний баланс якість/розмір
KA_WIDTH     = 1600
KA_HEIGHT    = 1200
KA_RATIO     = KA_WIDTH / KA_HEIGHT  # 4:3 — Kleinanzeigen

# Підсилення для Vision (не впливає на те, що іде в Cloudinary)
VISION_CONTRAST    = 1.4   # 1.0 = без змін, 1.4 = +40% контраст
VISION_SHARPNESS   = 1.3   # трохи різкіше — щоб DOT / маркування читались
VISION_BRIGHTNESS  = 1.05  # мінімальне освітлення для темних гаражних фото


# ── Внутрішній хелпер ─────────────────────────────────────────────────────────

def _to_rgb(img: Image.Image) -> Image.Image:
    """Конвертує будь-який режим у RGB (підтримка PNG/HEIC з прозорістю)."""
    if img.mode in ("RGBA", "LA", "P"):
        background = Image.new("RGB", img.size, (255, 255, 255))
        if img.mode == "P":
            img = img.convert("RGBA")
        mask = img.split()[-1] if img.mode in ("RGBA", "LA") else None
        background.paste(img, mask=mask)
        return background
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def _open(photo_bytes: bytes) -> Image.Image:
    """Відкриває зображення і виправляє орієнтацію по EXIF (важливо для айфона)."""
    img = Image.open(io.BytesIO(photo_bytes))
    img = ImageOps.exif_transpose(img)   # авто-поворот — айфон часто зберігає "на боці"
    return img


def _to_jpeg(img: Image.Image, quality: int = JPEG_QUALITY) -> bytes:
    """Зберігає Image у JPEG-байти."""
    output = io.BytesIO()
    img.save(output, format="JPEG", quality=quality, optimize=True)
    output.seek(0)
    return output.read()


# ── 1. Для Vision: підвищений контраст, тільки в пам'яті ─────────────────────

def prepare_for_vision(photo_bytes: bytes) -> bytes:
    """
    Повертає JPEG-байти з підвищеним контрастом для Gemini Vision.
    НЕ використовувати для Cloudinary.

    Що робить:
      - exif_transpose (авто-поворот)
      - контраст +40%, різкість +30%, яскравість +5%
      - resize до 1600×1200 (Vision не потребує більшого)
      - JPEG 88
    """
    try:
        img = _open(photo_bytes)
        img = _to_rgb(img)

        # Resize для Vision (швидше аналізується, не потрібен оригінальний розмір)
        if img.width > MAX_WIDTH or img.height > MAX_HEIGHT:
            img.thumbnail((MAX_WIDTH, MAX_HEIGHT), Image.LANCZOS)

        # Підсилення
        img = ImageEnhance.Contrast(img).enhance(VISION_CONTRAST)
        img = ImageEnhance.Sharpness(img).enhance(VISION_SHARPNESS)
        img = ImageEnhance.Brightness(img).enhance(VISION_BRIGHTNESS)

        result = _to_jpeg(img)
        logger.info(
            f"prepare_for_vision: {len(photo_bytes)//1024}KB → {len(result)//1024}KB"
        )
        return result

    except Exception as e:
        logger.error(f"prepare_for_vision error: {e}")
        return photo_bytes   # fallback — оригінал краще ніж нічого


def collage_grid(n: int) -> tuple[int, int]:
    """(cols, rows) для колажа з n кадрів: 1→1×1, 2→2×1, 3–4→2×2, 5–9→3×N."""
    if n <= 1:
        return 1, 1
    if n == 2:
        return 2, 1
    if n <= 4:
        return 2, 2
    return 3, (n + 2) // 3


def compose_vision_contact_sheet(photos: list[bytes], cell: int | None = None, max_photos: int = 9) -> bytes:
    """
    Колаж для Gemini: кілька ракурсів як ОДНЕ зображення (дешевше/швидше). Сітка залежить від кількості (collage_grid).
    PDF не вигідніший — API все одно тарифікує сторінки як окремі кадри.
    """
    thumbs: list[Image.Image] = []
    # Для 5+ кадрів клітинка менша, щоб колаж не вийшов за ~2048 px і не стискався потім.
    cell = cell or (768 if len(photos[:max_photos]) <= 4 else 640)
    for b in photos[:max_photos]:
        try:
            img = _to_rgb(_open(b))
        except Exception:
            continue
        img.thumbnail((cell - 12, cell - 12), Image.LANCZOS)
        thumbs.append(img)
    if not thumbs:
        return photos[0] if photos else b""
    if len(thumbs) == 1:
        return _to_jpeg(thumbs[0], quality=80)

    cols, rows = collage_grid(len(thumbs))
    canvas = Image.new("RGB", (cols * cell, rows * cell), (18, 18, 18))
    for i, img in enumerate(thumbs):
        x = (i % cols) * cell + (cell - img.width) // 2
        y = (i // cols) * cell + (cell - img.height) // 2
        canvas.paste(img, (x, y))
    return _to_jpeg(canvas, quality=82)


# ── 2. Для Cloudinary (add_tire): оригінал, resize, без підсилення ────────────

def prepare_for_cloudinary(photo_bytes: bytes) -> bytes:
    """
    Готує фото для збереження в Cloudinary після add_tire.

    Що робить:
      - exif_transpose
      - HEIC/PNG → RGB
      - resize до 1600×1200 (зберігає пропорції, без кропу)
      - JPEG 88
      НЕ змінює контраст/яскравість.
    """
    try:
        img = _open(photo_bytes)
        img = _to_rgb(img)

        original_size = img.size
        if img.width > MAX_WIDTH or img.height > MAX_HEIGHT:
            img.thumbnail((MAX_WIDTH, MAX_HEIGHT), Image.LANCZOS)
            logger.info(f"prepare_for_cloudinary resize: {original_size} → {img.size}")

        result = _to_jpeg(img)
        logger.info(
            f"prepare_for_cloudinary: {len(photo_bytes)//1024}KB → {len(result)//1024}KB"
        )
        return result

    except Exception as e:
        logger.error(f"prepare_for_cloudinary error: {e}")
        return photo_bytes


# ── 3. Для addphoto / importphoto: тільки HEIC→JPEG, без змін ────────────────

def prepare_for_gallery(photo_bytes: bytes) -> bytes:
    """
    Мінімальна обробка для фото, що додаються вручну (/addphoto, /importphoto).

    Що робить:
      - exif_transpose (авто-поворот)
      - HEIC → JPEG (якщо потрібно)
      - якщо вже JPEG/PNG — повертає без змін
      Розмір, контраст, різкість НЕ змінюються.
    """
    try:
        img = _open(photo_bytes)

        # Якщо вже JPEG і не HEIC — повертаємо оригінал (тільки exif-поворот)
        fmt = getattr(img, "format", None)
        if fmt == "JPEG":
            # Вже JPEG — зберегти з тим самим вмістом але виправленою орієнтацією
            img = _to_rgb(img)
            return _to_jpeg(img, quality=95)   # висока якість — без ресайзу

        # HEIC, PNG або інше — конвертуємо в JPEG без resize
        img = _to_rgb(img)
        result = _to_jpeg(img, quality=95)
        logger.info(
            f"prepare_for_gallery ({fmt}→JPEG): "
            f"{len(photo_bytes)//1024}KB → {len(result)//1024}KB"
        )
        return result

    except Exception as e:
        logger.error(f"prepare_for_gallery error: {e}")
        return photo_bytes


# ── 4. Для генерації посту: перевірити URL / байти → JPEG ────────────────────

def prepare_for_kleinanzeigen(photo_bytes: bytes) -> bytes:
    """
    Готове фото для Kleinanzeigen: JPEG, 4:3, 1600×1200.
    Робиться локально ДО завантаження в Cloudinary — без eager-трансформацій.
    """
    try:
        img = _to_rgb(_open(photo_bytes))
        w, h = img.size
        if w <= 0 or h <= 0:
            return prepare_for_cloudinary(photo_bytes)
        ratio = w / h
        if ratio > KA_RATIO:
            new_w = max(1, int(h * KA_RATIO))
            left = (w - new_w) // 2
            img = img.crop((left, 0, left + new_w, h))
        elif ratio < KA_RATIO:
            new_h = max(1, int(w / KA_RATIO))
            top = (h - new_h) // 2
            img = img.crop((0, top, w, top + new_h))
        img = img.resize((KA_WIDTH, KA_HEIGHT), Image.LANCZOS)
        result = _to_jpeg(img, quality=JPEG_QUALITY)
        logger.info(
            f"prepare_for_kleinanzeigen: {len(photo_bytes)//1024}KB → {len(result)//1024}KB "
            f"{img.size[0]}x{img.size[1]}"
        )
        return result
    except Exception as e:
        logger.error(f"prepare_for_kleinanzeigen error: {e}")
        return prepare_for_cloudinary(photo_bytes)


def prepare_for_post(photo_bytes: bytes) -> bytes:
    """
    Готує фото для вставки в пост Kleinanzeigen.
    Якщо вже JPEG — повертає без змін.
    Якщо HEIC/PNG — конвертує в JPEG.
    Розмір не змінює (Cloudinary вже зберіг у правильному розмірі).
    """
    return prepare_for_gallery(photo_bytes)


def prepare_for_post_from_url(url: str) -> bytes | None:
    """
    Завантажує фото за URL (з Cloudinary) і конвертує якщо потрібно.
    Повертає JPEG-байти або None у разі помилки.
    """
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            photo_bytes = response.read()
        return prepare_for_post(photo_bytes)
    except Exception as e:
        logger.error(f"prepare_for_post_from_url error ({url}): {e}")
        return None


# ── Зворотна сумісність з bot.py ─────────────────────────────────────────────
# Старі виклики process_photo / process_photo_bytes / process_photo_from_url
# продовжують працювати — маппляться на prepare_for_cloudinary.

def process_photo(photo_bytes: bytes) -> bytes:
    """Зворотна сумісність. Використовуй prepare_for_cloudinary() у новому коді."""
    return prepare_for_cloudinary(photo_bytes)


def process_photos(photos: list[bytes]) -> list[bytes]:
    return [prepare_for_cloudinary(p) for p in photos]


def process_photo_from_url(url: str) -> bytes | None:
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            return prepare_for_kleinanzeigen(response.read())
    except Exception as e:
        logger.error(f"process_photo_from_url error ({url}): {e}")
        return None


def process_photo_bytes(photo_bytes: bytes) -> io.BytesIO | None:
    """Зворотна сумісність — повертає BytesIO для reply_document."""
    try:
        result = prepare_for_kleinanzeigen(photo_bytes)
        buf = io.BytesIO(result)
        buf.name = "photo.jpg"
        return buf
    except Exception as e:
        logger.error(f"process_photo_bytes error: {e}")
        return None
