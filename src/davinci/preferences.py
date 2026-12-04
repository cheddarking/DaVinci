"""Workspace-local, credential-free preferences with atomic JSON persistence."""

from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class Preferences:
    """Validated display and execution preferences; no provider credentials."""

    theme: Literal["light", "dark", "system"] = "light"
    text_scale: float = 1.0
    autosave: bool = True
    run_timeout: float = 30
    max_attachment_mb: int = 10
    reduced_motion: bool = False
    shortcuts: bool = True

    def __post_init__(self) -> None:
        if type(self.theme) is not str or self.theme not in {"light", "dark", "system"}:
            raise ValueError("theme must be light, dark, or system")
        for name in ("autosave", "reduced_motion", "shortcuts"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"{name} must be a boolean")
        for name, low, high in (("text_scale", 0.75, 2.0), ("run_timeout", 1, 600)):
            value = getattr(self, name)
            if type(value) not in (int, float) or not low <= value <= high:
                raise ValueError(f"{name} must be a finite number between {low} and {high}")
            if not math.isfinite(value):
                raise ValueError(f"{name} must be finite")
        if type(self.max_attachment_mb) is not int or not 1 <= self.max_attachment_mb <= 100:
            raise ValueError("max_attachment_mb must be an integer between 1 and 100")


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _read_json(path: Path, max_bytes: int) -> object:
    """Bound the read itself, not just a potentially stale stat result."""
    try:
        with path.open("rb") as stream:
            data = stream.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError(f"{path.name} exceeds {max_bytes} bytes")
        return json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(f"Invalid JSON in {path.name}") from exc


def _atomic_json(path: Path, value: object, max_bytes: int) -> None:
    """Replace only after serialization and a flushed write have succeeded."""
    data = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if len(data) > max_bytes:
        raise ValueError(f"{path.name} exceeds {max_bytes} bytes")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as f:
            temporary = Path(f.name)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class PreferenceStore:
    """Store preferences in ``root/preferences.json``; instances never cache settings."""

    def __init__(self, root: Path):
        self.path = Path(root) / "preferences.json"

    def load(self) -> Preferences:
        try:
            data = _read_json(self.path, 16_384)
        except FileNotFoundError:
            return Preferences()
        allowed = {f.name for f in fields(Preferences)}
        if type(data) is not dict or set(data) - allowed:
            raise ValueError("Preferences must be an object containing only supported fields")
        return Preferences(**data)

    def save(self, preferences: Preferences) -> None:
        if type(preferences) is not Preferences:
            raise ValueError("Expected Preferences")
        validated = Preferences(**asdict(preferences))
        _atomic_json(self.path, asdict(validated), 16_384)

    def reset(self) -> Preferences:
        defaults = Preferences()
        self.save(defaults)
        return defaults
