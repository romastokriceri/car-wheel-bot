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

FOLDER_BASE = "carwheel/tires"


def _folder(tire_id: str) -> str:
    return f"{FOLDER_BASE}/{tire_id}"


def upload_quick_photo(photo_bytes: bytes, tire_id: str) -> str:
    """
    Завантажує швидке фото (для бази).
    Зберігається як carwheel/tires/0001/quick
    Повертає тільки secure_url (str).
    """
    result = cloudinary.uploader.upload(
        photo_bytes,
        folder=_folder(tire_id),
        public_id="quick",
        overwrite=True,
        resource_type="image",
        quality="auto",
        fetch_format="auto",
    )
    url = result["secure_url"]
    logger.info(f"Quick photo uploaded: {url}")
    return url


def upload_gallery_photo(photo_bytes: bytes, tire_id: str, index: int) -> str:
    """
    Завантажує гарне фото для посту.
    Зберігається як carwheel/tires/0001/photo_1
    Повертає тільки secure_url (str).
    """
    result = cloudinary.uploader.upload(
        photo_bytes,
        folder=_folder(tire_id),
        public_id=f"photo_{index}",
        overwrite=True,
        resource_type="image",
        quality="auto",
        fetch_format="auto",
    )
    url = result["secure_url"]
    logger.info(f"Gallery photo {index} uploaded for {tire_id}: {url}")
    return url


def get_all_photo_urls(tire_id: str) -> list[str]:
    """
    Повертає всі URL фото для товару.
    quick.jpg буде першим, потім photo_1, photo_2...
    """
    try:
        res = cloudinary.api.resources(
            type="upload",
            prefix=f"{_folder(tire_id)}/",
            max_results=20,
        )
        resources = res.get("resources", [])

        # Сортуємо: quick перший, потім photo_1, photo_2...
        def sort_key(r):
            pid = r["public_id"].split("/")[-1]
            if pid == "quick":
                return (0, 0)
            try:
                n = int(pid.replace("photo_", ""))
                return (1, n)
            except ValueError:
                return (2, 0)

        resources.sort(key=sort_key)
        return [r["secure_url"] for r in resources]

    except Exception as e:
        logger.error(f"Cloudinary list error for {tire_id}: {e}")
        return []


def get_gallery_count(tire_id: str) -> int:
    """Повертає кількість фото (без quick)"""
    urls = get_all_photo_urls(tire_id)
    return sum(1 for u in urls if "photo_" in u)
