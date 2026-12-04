"""Reusable plain-text prompt templates and a provider-neutral creative brief."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from string import Formatter
from uuid import uuid4

from .preferences import _atomic_json, _read_json

MAX_TEMPLATE = 10_000
MAX_PROMPT = 20_000
MAX_PRESETS = 200
MAX_STORE_BYTES = 4_000_000
_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}\Z")
_FIELD = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,63}\Z")


def _text(value: str, name: str, limit: int, *, required: bool = False) -> None:
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise ValueError(f"{name} must be text of at most {limit} characters without NUL")
    if required and not value.strip():
        raise ValueError(f"{name} must not be blank")


def _parts(template: str) -> list[tuple[str, str | None, str | None, str | None]]:
    """Parse only names; never perform Python attribute/index/format evaluation."""
    try:
        parts = list(Formatter().parse(template))
    except ValueError as exc:
        raise ValueError("Unmatched template braces; use {{ and }} for literal braces") from exc
    for _, name, spec, conversion in parts:
        if name is not None and (not _FIELD.fullmatch(name) or spec or conversion):
            raise ValueError("Placeholders must be plain names such as {subject}")
    # Validate raw syntax too: Formatter normalizes {subject:} to an empty spec.
    tokens = re.findall(r"\{\{|\}\}|\{[A-Za-z][A-Za-z0-9_]{0,63}\}|[^{}]+", template)
    if "".join(tokens) != template:
        raise ValueError("Only plain placeholders and escaped braces are supported")
    return parts


@dataclass(frozen=True)
class PromptPreset:
    id: str
    title: str
    template: str
    description: str = ""
    builtin: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not _ID.fullmatch(self.id):
            raise ValueError("Invalid preset id")
        _text(self.title, "title", 120, required=True)
        _text(self.template, "template", MAX_TEMPLATE, required=True)
        _text(self.description, "description", 1000)
        if type(self.builtin) is not bool:
            raise ValueError("builtin must be a boolean")
        if len(self.fields) > 32:
            raise ValueError("A template may have at most 32 distinct fields")

    @property
    def fields(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(name for _, name, _, _ in _parts(self.template) if name))


_BUILTINS = (
    PromptPreset(
        "builtin-illustration",
        "Illustration",
        "An illustration of {subject} in {style} style.",
        "Explore a subject through a visual style.",
        True,
    ),
    PromptPreset(
        "builtin-product",
        "Product study",
        "A product study of {subject}. Composition: {composition}. Lighting: {lighting}.",
        "Define a product image with intentional staging and light.",
        True,
    ),
    PromptPreset(
        "builtin-environment",
        "Environment concept",
        "Environment concept: {subject}. Mood: {mood}. Color palette: {palette}.",
        "Develop a setting, mood, and palette.",
        True,
    ),
)
_BUILTIN_IDS = frozenset(p.id for p in _BUILTINS)


class PresetStore:
    """Built-ins plus custom presets in ``root/presets.json``; no session cache.

    Mutations reload the file, then replace it atomically. Separate concurrent writers
    require caller coordination; this is not a multi-process transactional database.
    Missing ids raise KeyError; invalid data and protected mutations raise ValueError.
    """

    def __init__(self, root: Path):
        self.path = Path(root) / "presets.json"

    def _custom(self) -> list[PromptPreset]:
        try:
            data = _read_json(self.path, MAX_STORE_BYTES)
        except FileNotFoundError:
            return []
        if (
            type(data) is not dict
            or set(data) != {"version", "presets"}
            or type(data["version"]) is not int
            or data["version"] != 1
            or type(data["presets"]) is not list
            or len(data["presets"]) > MAX_PRESETS
        ):
            raise ValueError("Invalid preset store schema")
        allowed = {f.name for f in fields(PromptPreset)}
        result = []
        seen = set(_BUILTIN_IDS)
        for item in data["presets"]:
            if type(item) is not dict or set(item) != allowed:
                raise ValueError("Invalid preset record schema")
            preset = PromptPreset(**item)
            if preset.builtin or preset.id in seen:
                raise ValueError("Duplicate or protected preset id")
            seen.add(preset.id)
            result.append(preset)
        return result

    def _write(self, presets: list[PromptPreset]) -> None:
        if len(presets) > MAX_PRESETS:
            raise ValueError(f"At most {MAX_PRESETS} custom presets are allowed")
        _atomic_json(
            self.path, {"version": 1, "presets": [asdict(p) for p in presets]}, MAX_STORE_BYTES
        )

    def list(self) -> list[PromptPreset]:
        return [*_BUILTINS, *self._custom()]

    def get(self, id: str) -> PromptPreset:
        for preset in self.list():
            if preset.id == id:
                return preset
        raise KeyError(id)

    def save(
        self,
        title: str,
        template: str,
        description: str = "",
        preset_id: str | None = None,
    ) -> PromptPreset:
        if preset_id in _BUILTIN_IDS:
            raise ValueError("Built-in presets cannot be overwritten; save without an id to copy")
        preset = PromptPreset(
            uuid4().hex if preset_id is None else preset_id,
            title,
            template,
            description,
        )
        custom = self._custom()
        if preset_id is not None and not any(p.id == preset_id for p in custom):
            raise KeyError(preset_id)
        updated = [preset if p.id == preset.id else p for p in custom]
        if preset_id is None:
            updated.append(preset)
        self._write(updated)
        return preset

    def delete(self, id: str) -> None:
        if id in _BUILTIN_IDS:
            raise ValueError("Built-in presets cannot be deleted")
        custom = self._custom()
        remaining = [p for p in custom if p.id != id]
        if len(remaining) == len(custom):
            raise KeyError(id)
        self._write(remaining)

    def render(self, preset_id: str, values: dict[str, str]) -> str:
        preset = self.get(preset_id)
        if type(values) is not dict or any(type(key) is not str for key in values):
            raise ValueError("Values must be a dictionary with string keys")
        missing, extra = set(preset.fields) - values.keys(), values.keys() - set(preset.fields)
        if missing or extra:
            raise ValueError(f"Missing fields: {sorted(missing)}; unknown fields: {sorted(extra)}")
        for name, value in values.items():
            _text(value, name, MAX_TEMPLATE, required=True)
        # Join literal segments and values once: inserted braces are never interpreted.
        result = "".join(
            literal + (values[name] if name is not None else "")
            for literal, name, _, _ in _parts(preset.template)
        )
        _text(result, "rendered prompt", MAX_PROMPT, required=True)
        return result


@dataclass(frozen=True)
class CreativeBrief:
    subject: str = ""
    medium: str = ""
    composition: str = ""
    lighting: str = ""
    palette: str = ""
    constraints: str = ""

    def __post_init__(self) -> None:
        for field in fields(self):
            _text(getattr(self, field.name), field.name, 2000)

    def to_prompt(self) -> str:
        """Compose only supplied instructions; never claim an image was generated."""
        lines = [
            f"{field.name.capitalize()}: {getattr(self, field.name).strip()}"
            for field in fields(self)
            if getattr(self, field.name).strip()
        ]
        if not lines:
            raise ValueError("Add at least one creative brief detail")
        return "\n".join(lines)
