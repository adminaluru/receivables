"""Image upload checks shared by receipts and timesheet screenshots.

Type is detected from the file's bytes, never from its name or the browser's claim.
"""
import io
import logging
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import get_settings
from app.errors import PayloadTooLarge, UnsupportedMedia

_SIGNATURES: list[tuple[bytes, int, str, str]] = [
    (b"\xff\xd8\xff", 0, "image/jpeg", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", 0, "image/png", ".png"),
    (b"WEBP", 8, "image/webp", ".webp"),
]
_MIME_BY_EXT = {ext: mime for _, _, mime, ext in _SIGNATURES}
logger = logging.getLogger(__name__)


def sniff_image(data: bytes) -> tuple[str, str] | None:
    for sig, offset, mime, ext in _SIGNATURES:
        if data[offset:offset + len(sig)] == sig:
            return mime, ext
    return None


def mime_for(path: str | Path) -> str:
    return _MIME_BY_EXT.get(Path(path).suffix, "image/jpeg")


def check_image_upload(data: bytes) -> tuple[str, str]:
    """Validate size and type of an uploaded image. Returns (mime_type, file_extension)."""
    max_mb = get_settings().max_upload_mb
    if len(data) > max_mb * 1024 * 1024:
        raise PayloadTooLarge(f"Max {max_mb} MB")
    kind = sniff_image(data)
    if kind is None:
        raise UnsupportedMedia("Upload a JPEG, PNG or WEBP image")
    return kind


def prepare_for_model(data: bytes, mime_type: str) -> tuple[bytes, str]:
    """Copy of an image sized for the AI model: upright (phone EXIF rotation applied), longest
    side at most `MODEL_IMAGE_MAX_PX`, re-encoded as JPEG. The stored original is never changed.

    Phone photos are ~12 MP; vision models gain nothing from that but get much slower. If the
    image can't be decoded, the original bytes are returned unchanged (the model may still cope).
    """
    max_px = get_settings().model_image_max_px
    try:
        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail((max_px, max_px))  # keeps aspect ratio; never enlarges
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=85, optimize=True)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        logger.warning("Could not resize image for the model (%s); sending the original", type(exc).__name__)
        return data, mime_type
    return out.getvalue(), "image/jpeg"
