"""Bounded file-preview and upload helpers. No arbitrary browser filesystem routes."""

import base64
import io
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Protocol

from PIL import Image, UnidentifiedImageError

MAX_PREVIEW_PIXELS = 24_000_000
MAX_PREVIEW_BYTES = 32 * 1024 * 1024


class UploadSource(Protocol):
    """The small subset of NiceGUI's FileUpload used by the application."""

    name: str

    def size(self) -> int: ...

    def iterate(self, *, chunk_size: int = 65536) -> AsyncIterator[bytes]: ...


async def read_upload(source: UploadSource, max_bytes: int) -> bytes:
    """Check declared size and actual streamed size before allocating an upload."""
    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes < 1:
        raise ValueError("Upload limit must be a positive number of bytes.")
    if source.size() > max_bytes:
        raise ValueError(f"File exceeds the {max_bytes // (1024 * 1024)} MB upload limit.")
    result = bytearray()
    async for chunk in source.iterate(chunk_size=65536):
        if not isinstance(chunk, bytes):
            raise ValueError("The uploaded file contains an invalid data chunk.")
        if len(result) + len(chunk) > max_bytes:
            raise ValueError("The uploaded file exceeds the size limit.")
        result.extend(chunk)
    if not result:
        raise ValueError("Choose a file that is not empty.")
    return bytes(result)


def download_name(title: str, extension: str) -> str:
    """Produce a portable download filename, never a filesystem path."""
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", title).strip("-_")[:72]
    suffix = extension.lstrip(".").lower()
    if not re.fullmatch(r"[a-z0-9]{1,8}", suffix):
        raise ValueError("Invalid download extension.")
    return f"{stem or 'exploration'}.{suffix}"


def image_preview(path: Path, *, thumbnail: bool = True) -> str:
    """Render an already-authorized managed raster file to a metadata-free data URI.

    Callers must obtain `path` from WorkspaceStore.media_path, not user input.
    Bundled SVGs use their fixed static routes and never enter this decoder.
    """
    if path.stat().st_size > MAX_PREVIEW_BYTES:
        raise ValueError("This image is too large to preview safely.")
    try:
        with Image.open(path) as image:
            if image.width * image.height > MAX_PREVIEW_PIXELS:
                raise ValueError("Image dimensions exceed the preview limit.")
            if image.format not in {"PNG", "JPEG", "WEBP"}:
                raise ValueError("Only PNG, JPEG, and WebP images can be previewed.")
            image.load()
            converted = image.convert("RGBA")
            converted.thumbnail((320, 320) if thumbnail else (1800, 1800))
            clean = Image.new("RGBA", converted.size)
            clean.paste(converted)
            output = io.BytesIO()
            clean.save(output, format="PNG")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as error:
        raise ValueError("The image could not be decoded safely.") from error
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")
