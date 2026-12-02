"""Bundled original illustrations, never represented as generated results."""

from dataclasses import dataclass
from pathlib import Path

ASSET_DIR = Path(__file__).parent / "assets"


@dataclass(frozen=True)
class Artwork:
    id: str
    title: str
    description: str

    @property
    def url(self) -> str:
        return f"/assets/{self.id}.svg"

    @property
    def path(self) -> Path:
        return ASSET_DIR / f"{self.id}.svg"


ARTWORKS = (
    Artwork("orbit", "Orbital study", "Sculptural rings above a quiet lavender landscape."),
    Artwork("dune", "Desert geometry", "Soft dunes and an architectural arch beneath a pale sun."),
    Artwork("bloom", "Chromatic bloom", "A translucent blue and violet petal study."),
)
