"""
cloudinary_handler.py
──────────────────────
Модуль для роботи з Cloudinary API (завантаження, пошук та видалення фото).
Включає автоматичну нормалізацію ID лотів до 4-значного формату (напр., 22 -> 0022).
"""
from __future__ import annotations
import logging
import cloudinary
import cloudinary.uploader
import cloudinary.api
from config import CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, CLOUDINARY_API_SECRET

logger = logging.getLogger(__name__)

# Налаштування Cloudinary API
cloudinary.config(
    cloud_name=CLOUDINARY_CLOUD_NAME,
    api_key=CLOUDINARY_API_KEY,
    api_secret=CLOUDINARY_API_SECRET,
    secure=True,
)

FOLDER_BASE = "tires"

def folder_path(tire_id: str) -> str:
    return _folder(tire_id)

def _folder(tire_id: str) -> str:
    """
    Повертає шлях до папки з автоматичною нормалізацією ID.
    Приводить "22" або " 22 " до "0022", захищаючи від розбіжностей з базою.
    """
    normalized_id = str(tire_id).strip().zfill(4)
    return f"{FOLDER_BASE}/{normalized_id}"

def _public_id(tire_id: str, index: int) -> str:
    """БЕЗ папки в public_id — тільки ім'я файлу."""
    normalized_id = str(tire_id).strip().zfill(4)
    return f"{normalized_id}_{index}"

def _upload(photo_bytes: bytes, tire_id: str, filename: str) -> tuple[str, str]:
    """Базовий upload — folder окремо, filename окремо."""
    result = cloudinary.uploader.upload(
        photo_bytes,
        public_id=filename,
        folder=_folder(tire_id),
        overwrite=True,
        resource_type="image",
        use_filename=False,
    )
    url = result["secure_url"]
    logger.info(f"Uploaded {filename} → {url}")
    return url, result["public_id"]

def upload_quick_photo(photo_bytes: bytes, tire_id: str) -> tuple[str, str]:
    normalized_id = str(tire_id).strip().zfill(4)
    return _upload(photo_bytes, tire_id, f"{normalized_id}_quick")

def upload_gallery_photo(
    photo_bytes: bytes,
    tire_id: str,
    index: int,
) -> tuple[str, str]:
    normalized_id = str(tire_id).strip().zfill(4)
    return _upload(photo_bytes, tire_id, f"{normalized_id}_{index}")

def get_all_photo_urls(tire_id: str) -> list[str]:
    """
    Шукає ВСІ фотографії у папці лоту в Cloudinary та повертає їх відсортованими.
    """
    try:
        result = (
            cloudinary.Search()
            .expression(f"folder:{_folder(tire_id)}")
            .max_results(20)
            .execute()
        )
        resources = result.get("resources", [])
        
        def sort_key(r):
            pid = r["public_id"].split("/")[-1]
            if pid.endswith("_quick"):
                return (0, 0)
            try:
                n = int(pid.rsplit("_", 1)[-1])
                return (1, n)
            except ValueError:
                return (2, 0)
                
        resources.sort(key=sort_key)
        urls = [r["secure_url"] for r in resources]
        logger.info(f"Found {len(urls)} photos for {tire_id} in Cloudinary")
        return urls
    except Exception as e:
        logger.error(f"Cloudinary list error for {tire_id}: {e}")
        return []

def get_gallery_count(tire_id: str) -> int:
    urls = get_all_photo_urls(tire_id)
    return sum(1 for u in urls if "_quick" not in u)


# ==============================================================================
# ДІАГНОСТИКА (для "ℹ️ Інфо" в боті)
# ==============================================================================

def get_folder_photo_index() -> dict[str, dict]:
    """
    Один bulk-запит по всій папці tires/* (з пагінацією) — читає стан фото
    по КОЖНОМУ ID прямо з назв файлів (public_id), без окремого запиту на
    кожен товар. Значно дешевше за виклик get_all_photo_urls() в циклі.

    Повертає:
        {"0082": {"has_quick": True, "gallery_count": 3, "total_count": 4}, ...}

    ID, яких немає серед ключів — не мають в Cloudinary ЖОДНОГО фото
    (тобто позиція ніколи не проходила через бот — /add чи /scan завжди
    завантажують хоча б одне фото одразу при збереженні).
    """
    index: dict[str, dict] = {}
    try:
        next_cursor = None
        while True:
            query = (
                cloudinary.Search()
                .expression(f"folder:{FOLDER_BASE}/*")
                .max_results(500)
            )
            if next_cursor:
                query = query.next_cursor(next_cursor)
            result = query.execute()

            for r in result.get("resources", []):
                parts = r["public_id"].split("/")
                if len(parts) < 2:
                    continue
                raw_id = parts[-2]  # tires/0082/0082_quick → "0082"
                folder_id = raw_id.zfill(4) if str(raw_id).isdigit() else str(raw_id)
                filename = parts[-1]
                entry = index.setdefault(
                    folder_id,
                    {"has_quick": False, "gallery_count": 0, "total_count": 0},
                )
                entry["total_count"] += 1
                if filename.endswith("_quick"):
                    entry["has_quick"] = True
                else:
                    entry["gallery_count"] += 1

            next_cursor = result.get("next_cursor")
            if not next_cursor:
                break
    except Exception as e:
        logger.error(f"Cloudinary get_folder_photo_index error: {e}")

    return index


def list_all_tire_resources() -> list[dict]:
    """
    Усі файли в tires/* через Admin API (з width/height для KA_Ready).
    Еквівалент Apps Script syncPhotosFromCloudinary → fetchAllCloudinaryResources_.
    """
    all_resources: list[dict] = []
    next_cursor = None
    try:
        while True:
            kwargs: dict = {
                "type": "upload",
                "prefix": f"{FOLDER_BASE}/",
                "max_results": 500,
            }
            if next_cursor:
                kwargs["next_cursor"] = next_cursor
            result = cloudinary.api.resources(**kwargs)
            all_resources.extend(result.get("resources") or [])
            next_cursor = result.get("next_cursor")
            if not next_cursor:
                break
    except Exception as e:
        logger.error(f"Cloudinary list_all_tire_resources error: {e}")
        raise
    return all_resources

# ==============================================================================
# ФУНКЦІЇ ДЛЯ ФОЛБЕКУ ТА СУМІСНОСТІ
# ==============================================================================

def get_only_gallery_urls(tire_id: str) -> list[str]:
    """
    Повертає тільки фото галереї (БЕЗ головного фото _quick).
    Використовувати як fallback, якщо в photos_sheet порожньо.
    """
    all_urls = get_all_photo_urls(tire_id)
    return [url for url in all_urls if "_quick" not in url]

def get_all_resources(tire_id: str) -> list[dict]:
    """Повертає всі ресурси Cloudinary для конкретної шини."""
    try:
        result = (
            cloudinary.Search()
            .expression(f"folder:{_folder(tire_id)}")
            .max_results(100)
            .execute()
        )
        return result.get("resources", [])
    except Exception as e:
        logger.error(f"Cloudinary search error for {tire_id}: {e}")
        return []

def delete_all_photos(tire_id: str) -> int:
    """Видаляє всі фото шини з Cloudinary. Повертає кількість видалених файлів."""
    try:
        resources = get_all_resources(tire_id)
        public_ids = [r["public_id"] for r in resources]
        deleted = 0
        for k in range(0, len(public_ids), 100):  # Admin API: до 100 id за запит
            chunk = public_ids[k:k + 100]
            cloudinary.api.delete_resources(chunk, resource_type="image", invalidate=True)
            deleted += len(chunk)
            logger.info(f"Deleted {chunk}")
            
        logger.info(f"Deleted {deleted} photos from {_folder(tire_id)}")
        return deleted
    except Exception as e:
        logger.error(f"Cloudinary delete error for {tire_id}: {e}")
        return 0

def replace_photos(
    tire_id: str,
    quick_photo: bytes | None,
    gallery_photos: list[bytes],
) -> list[str]:
    """Повністю замінює комплект фото: видаляє старі та завантажує нові."""
    delete_all_photos(tire_id)
    uploaded_urls = []
    try:
        if quick_photo:
            url, _ = upload_quick_photo(quick_photo, tire_id)
            uploaded_urls.append(url)
            
        for index, photo_bytes in enumerate(gallery_photos, start=1):
            url, _ = upload_gallery_photo(photo_bytes, tire_id, index)
            uploaded_urls.append(url)
            
        logger.info(f"Replaced photos for {tire_id}. Uploaded: {len(uploaded_urls)}")
        return uploaded_urls
    except Exception as e:
        logger.error(f"Photo replace error for {tire_id}: {e}")
        return []

def delete_quick_photo(tire_id: str) -> bool:
    """Видаляє тільки головне фото."""
    try:
        normalized_id = str(tire_id).strip().zfill(4)
        public_id = f"{_folder(tire_id)}/{normalized_id}_quick"
        cloudinary.uploader.destroy(
            public_id,
            resource_type="image",
            invalidate=True,
        )
        logger.info(f"Deleted quick photo for {tire_id}")
        return True
    except Exception as e:
        logger.error(f"Quick photo delete error for {tire_id}: {e}")
        return False
