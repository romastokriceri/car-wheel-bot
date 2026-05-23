import logging
import cloudinary
import cloudinary.uploader
import cloudinary.api
from config import CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, CLOUDINARY_API_SECRET

logger = logging.getLogger(__name__)

cloudinary.config(
    cloud_name=CLOUDINARY_CLOUD_NAME,
    api_key=CLOUDINARY_API_KEY,
    api_secret=CLOUDINARY_API_SECRET,
    secure=True,
)

FOLDER_BASE = "tires"


def _folder(tire_id: str) -> str:
    """Папка на Cloudinary: tires/0049"""
    return f"{FOLDER_BASE}/{tire_id}"


def _public_id(tire_id: str, index: int) -> str:
    """Повний public_id файлу: tires/0049/0049_1"""
    return f"{_folder(tire_id)}/{tire_id}_{index}"


def upload_quick_photo(photo_bytes: bytes, tire_id: str) -> tuple[str, str]:
    """
    Завантажує швидке (розпізнавальне) фото.
    Шлях: tires/0049/0049_quick
    Повертає (secure_url, public_id).
    """
    pid = f"{_folder(tire_id)}/{tire_id}_quick"
    result = cloudinary.uploader.upload(
        photo_bytes,
        public_id=pid,
        overwrite=True,
        resource_type="image",
        quality="auto",
        fetch_format="auto",
        # Явно вказуємо папку — гарантує створення в Media Library
        folder=_folder(tire_id),
        use_filename=False,
    )
    url = result["secure_url"]
    logger.info(f"Quick photo uploaded: {url}")
    return url, result["public_id"]


def upload_gallery_photo(photo_bytes: bytes, tire_id: str, index: int) -> tuple[str, str]:
    """
    Завантажує галерейне фото для посту.
    Шлях: tires/0049/0049_1, tires/0049/0049_2 ...
    Повертає (secure_url, public_id).
    """
    pid = _public_id(tire_id, index)
    result = cloudinary.uploader.upload(
        photo_bytes,
        public_id=pid,
        overwrite=True,
        resource_type="image",
        quality="auto",
        fetch_format="auto",
        # Явно вказуємо папку — гарантує створення в Media Library
        folder=_folder(tire_id),
        use_filename=False,
    )
    url = result["secure_url"]
    logger.info(f"Gallery photo {index} uploaded for {tire_id}: {url}")
    return url, result["public_id"]


def get_all_photo_urls(tire_id: str) -> list[str]:
    """
    Повертає всі URL фото для товару.
    0049_quick першим, потім 0049_1, 0049_2 ...
    """
    try:
        # search() — сучасний метод, працює в усіх типах акаунтів
        result = cloudinary.Search()\
            .expression(f"folder:{_folder(tire_id)}")\
            .with_field("secure_url")\
            .max_results(20)\
            .execute()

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
        logger.info(f"Found {len(urls)} photos for {tire_id}")
        return urls

    except Exception as e:
        logger.error(f"Cloudinary list error for {tire_id}: {e}")
        return []


def get_gallery_count(tire_id: str) -> int:
    """Повертає кількість галерейних фото (без _quick)."""
    urls = get_all_photo_urls(tire_id)
    return sum(1 for u in urls if "_quick" not in u)
