"""Photo intake: validate, strip metadata (EXIF GPS etc.), store, and encode for the vision model."""
import base64
import io
import uuid
from pathlib import Path

from PIL import Image, UnidentifiedImageError

UPLOAD_DIR = Path("uploads")
MAX_BYTES = 8 * 1024 * 1024
MAX_SIDE = 1600


class BadPhoto(ValueError):
    pass


def process(raw: bytes) -> tuple[str, tuple[str, str]]:
    """Return (stored filename, (mime, base64)) for a photo. Re-encoding drops all metadata."""
    if len(raw) > MAX_BYTES:
        raise BadPhoto("Photo is larger than 8 MB")
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except (UnidentifiedImageError, OSError):
        raise BadPhoto("Not a valid image")
    img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)  # fresh encode: no EXIF, no GPS
    data = buf.getvalue()
    UPLOAD_DIR.mkdir(exist_ok=True)
    name = f"{uuid.uuid4().hex}.jpg"
    (UPLOAD_DIR / name).write_bytes(data)
    return name, ("image/jpeg", base64.b64encode(data).decode())
