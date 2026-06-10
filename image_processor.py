"""
image_processor.py
──────────────────
Обробка фото перед завантаженням на Cloudinary.
- Ресайз до 1600x1200 (зберігає пропорції)
- Конвертація в JPEG
- Налаштування якості

Залежності:
    pip install pillow pillow-heif
"""
from __future__ import annotations

import io
import logging
from PIL import Image

# Реєструє декодер HEIC/HEIF у Pillow — потрібно викликати один раз при імпорті.
# Без цього Pillow не вміє читати .HEIC файли (помилка "cannot identify image file").
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    logging.getLogger(__name__).warning(
        "pillow-heif не встановлено — HEIC файли не підтримуються. "
        "Встановіть: pip install pillow-heif"
    )

logger = logging.getLogger(__name__)

# Максимальний розмір для Kleinanzeigen (рекомендований)
MAX_WIDTH  = 1600
MAX_HEIGHT = 1200
JPEG_QUALITY = 88  # 85-92 — оптимальний баланс якість/розмір


def process_photo(photo_bytes: bytes) -> bytes:
    """
    Приймає сирі байти фото, повертає оброблені байти JPEG.

    Що робить:
      - Конвертує RGBA/P → RGB (підтримка PNG з прозорістю)
      - Змінює розмір до MAX_WIDTH x MAX_HEIGHT (зберігає пропорції)
      - Зберігає як JPEG з якістю JPEG_QUALITY
    """
    try:
        img = Image.open(io.BytesIO(photo_bytes))

        # Конвертуємо в RGB якщо потрібно (PNG, HEIC можуть бути RGBA або P)
        if img.mode in ("RGBA", "P", "LA"):
            background = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            background.paste(img, mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None)
            img = background
        elif img.mode != "RGB":
            img = img.convert("RGB")

        original_size = img.size

        # Ресайз тільки якщо фото більше за максимум
        if img.width > MAX_WIDTH or img.height > MAX_HEIGHT:
            img.thumbnail((MAX_WIDTH, MAX_HEIGHT), Image.LANCZOS)
            logger.info(f"Resized: {original_size} → {img.size}")
        else:
            logger.info(f"No resize needed: {original_size}")

        # Зберігаємо в буфер
        output = io.BytesIO()
        img.save(output, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        output.seek(0)

        result = output.read()
        logger.info(
            f"Processed photo: {len(photo_bytes)//1024}KB → {len(result)//1024}KB"
        )
        return result

    except Exception as e:
        logger.error(f"image_processor error: {e}")
        # Якщо щось пішло не так — повертаємо оригінал
        return photo_bytes


def process_photos(photos: list[bytes]) -> list[bytes]:
    """Обробляє список фото. Зручно для gallery_photo."""
    return [process_photo(p) for p in photos]


def process_photo_from_url(url: str) -> bytes | None:
    """
    Завантажує фото за URL і обробляє його.
    Повертає оброблені байти JPEG або None у разі помилки.
    """
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            photo_bytes = response.read()
        return process_photo(photo_bytes)
    except Exception as e:
        logger.error(f"process_photo_from_url error ({url}): {e}")
        return None


def process_photo_bytes(photo_bytes: bytes) -> io.BytesIO | None:
    """
    Аліас для сумісності з bot.py.
    Повертає io.BytesIO щоб reply_document міг одразу передати файл.
    """
    try:
        result = process_photo(photo_bytes)
        buf = io.BytesIO(result)
        buf.name = "photo.jpg"  # деякі клієнти перевіряють .name
        return buf
    except Exception as e:
        logger.error(f"process_photo_bytes error: {e}")
        return None
