import asyncio
import base64
import io

import pytest
from PIL import Image, PngImagePlugin

from davinci.files import download_name, image_preview, read_upload


class UploadFixture:
    name = "fixture.txt"

    def __init__(self, chunks, declared=None):
        self.chunks = chunks
        self.declared = sum(len(chunk) for chunk in chunks) if declared is None else declared

    def size(self):
        return self.declared

    async def iterate(self, *, chunk_size):
        assert chunk_size == 65536
        for chunk in self.chunks:
            yield chunk


def test_read_upload_accepts_valid_chunks():
    assert asyncio.run(read_upload(UploadFixture([b"first", b"second"]), 100)) == b"firstsecond"


def test_declared_upload_limit_is_checked_before_iteration():
    with pytest.raises(ValueError, match="exceeds"):
        asyncio.run(read_upload(UploadFixture([b"a"], declared=1000), 5))


def test_actual_size_is_checked_even_when_declared_size_is_false():
    with pytest.raises(ValueError, match="exceeds"):
        asyncio.run(read_upload(UploadFixture([b"a", b"12345"], declared=1), 5))


def test_empty_and_invalid_upload_chunks_are_rejected():
    with pytest.raises(ValueError, match="empty"):
        asyncio.run(read_upload(UploadFixture([]), 10))
    with pytest.raises(ValueError, match="invalid data"):
        asyncio.run(read_upload(UploadFixture(["not bytes"], declared=1), 100))


@pytest.mark.parametrize("limit", [0, -1, True, 2.5])
def test_upload_limit_must_be_positive_integer(limit):
    with pytest.raises(ValueError, match="positive"):
        asyncio.run(read_upload(UploadFixture([b"a"]), limit))


@pytest.mark.parametrize(
    "title,extension,expected",
    [
        ("A blue tower", ".json", "A-blue-tower.json"),
        ("../../another/idea", "png", "another-idea.png"),
        ("  ", "txt", "exploration.txt"),
        ("portrait", "PNG", "portrait.png"),
    ],
)
def test_download_names_are_portable_and_never_paths(title, extension, expected):
    assert download_name(title, extension) == expected


def test_download_extension_cannot_inject_a_path():
    with pytest.raises(ValueError, match="extension"):
        download_name("demo", "../../secret")
    assert len(download_name("x" * 500, "png").split(".")[0]) == 72


def test_image_preview_is_resized_and_metadata_free(tmp_path):
    original = tmp_path / "fixture.png"
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Author", "explicit offline fixture")
    Image.new("RGB", (800, 400), "purple").save(original, pnginfo=metadata)
    uri = image_preview(original)
    assert uri.startswith("data:image/png;base64,")
    decoded = Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1])))
    assert decoded.size == (320, 160)
    assert "Author" not in decoded.info
    assert not decoded.getexif()
    assert Image.open(original).info["Author"] == "explicit offline fixture"


def test_preview_rejects_non_image_and_oversize_pixels(tmp_path, monkeypatch):
    bad = tmp_path / "bad.png"
    bad.write_text("not an image")
    with pytest.raises(ValueError, match="decoded"):
        image_preview(bad)
    image = tmp_path / "large.png"
    Image.new("RGB", (20, 20)).save(image)
    monkeypatch.setattr("davinci.files.MAX_PREVIEW_PIXELS", 100)
    with pytest.raises(ValueError, match="dimensions"):
        image_preview(image)


def test_svg_is_not_accepted_as_a_user_raster_preview(tmp_path):
    svg = tmp_path / "fixture.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    with pytest.raises(ValueError):
        image_preview(svg)
