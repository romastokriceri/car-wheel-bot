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
    return f"{FOLDER_BASE}/{tire_id}"


def _public_id(tire_id: str, index: int) -> str:
    # БЕЗ папки в public_id — тільки ім'я файлу
    return f"{tire_id}_{index}"


def _upload(photo_bytes: bytes, tire_id: str, filename: str) -> tuple[str, str]:
    """Базовий upload — folder окремо, filename окремо."""
    result = cloudinary.uploader.upload(
        photo_bytes,
        public_id=filename,          # тільки ім'я: "0052_1"
        folder=_folder(tire_id),     # тільки папка: "tires/0052"
        overwrite=True,
        resource_type="image",
        quality="auto",
        fetch_format="auto",
        use_filename=False,
    )
    url = result["secure_url"]
    logger.info(f"Uploaded {filename} → {url}")
    return url, result["public_id"]


def upload_quick_photo(photo_bytes: bytes, tire_id: str) -> tuple[str, str]:
    return _upload(photo_bytes, tire_id, f"{tire_id}_quick")


def upload_gallery_photo(photo_bytes: bytes, tire_id: str, index: int) -> tuple[str, str]:
    return _upload(photo_bytes, tire_id, f"{tire_id}_{index}")


def get_all_photo_urls(tire_id: str) -> list[str]:
    try:
        result = (
            cloudinary.Search()
            .expression(f"folder:{_folder(tire_id)}")
            .with_field("secure_url")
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
        logger.info(f"Found {len(urls)} photos for {tire_id}")
        return urls

    except Exception as e:
        logger.error(f"Cloudinary list error for {tire_id}: {e}")
        return []


def get_gallery_count(tire_id: str) -> int:
    urls = get_all_photo_urls(tire_id)
    return sum(1 for u in urls if "_quick" not in u)
