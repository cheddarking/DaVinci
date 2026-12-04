import json
from dataclasses import FrozenInstanceError

import pytest

from davinci.presets import CreativeBrief, PresetStore, PromptPreset


def test_crud_unicode_and_restart(tmp_path):
    store = PresetStore(tmp_path)
    builtins = store.list()
    assert builtins and all(p.builtin for p in builtins)
    assert not store.path.exists()
    saved = store.save("Étude 日本語", "Draw {subject}, then {subject} in {style}.", "🎨")
    assert saved.fields == ("subject", "style")
    assert not saved.builtin
    restarted = PresetStore(tmp_path)
    assert restarted.get(saved.id) == saved
    assert restarted.render(saved.id, {"subject": "猫", "style": "水彩"}) == (
        "Draw 猫, then 猫 in 水彩."
    )
    updated = restarted.save("New title", "A {subject}", preset_id=saved.id)
    assert store.get(saved.id) == updated
    assert len(store.list()) == len(builtins) + 1
    store.delete(saved.id)
    assert PresetStore(tmp_path).list() == builtins
    with pytest.raises(KeyError):
        store.get(saved.id)


def test_builtin_protection_and_copy(tmp_path):
    store = PresetStore(tmp_path)
    builtin = store.list()[0]
    with pytest.raises(FrozenInstanceError):
        builtin.template = "changed"
    with pytest.raises(ValueError, match="Built-in"):
        store.delete(builtin.id)
    with pytest.raises(ValueError, match="Built-in"):
        store.save("No", "No", preset_id=builtin.id)
    copy = store.save(builtin.title, builtin.template, builtin.description)
    assert copy.id != builtin.id and not copy.builtin
    store.delete(copy.id)
    assert store.get(builtin.id) == builtin


@pytest.mark.parametrize(
    "template",
    [
        "{subject.__class__}",
        "{subject[0]}",
        "{subject!r}",
        "{subject:>10}",
        "{subject:}",
        "{{{subject:}}}",
        "{subject:{width}}",
        "{}",
        "{0}",
        "{_private}",
        "{subject",
        "subject}",
        "{subject()}",
        "{a-b}",
        "{é}",
    ],
)
def test_unsafe_or_malformed_placeholders_rejected(tmp_path, template):
    with pytest.raises(ValueError):
        PresetStore(tmp_path).save("Unsafe", template)
    assert not (tmp_path / "presets.json").exists()


def test_escaped_braces_and_insertions_are_plain_text(tmp_path):
    store = PresetStore(tmp_path)
    preset = store.save("Literal", '{{"subject": "{subject}"}} and {{{subject}}}')
    injected = "{subject.__class__} <script>not executed</script>"
    assert store.render(preset.id, {"subject": injected}) == (
        '{"subject": "' + injected + '"} and {' + injected + "}"
    )
    assert store.render(store.save("Static", "Keep {{literal}}.").id, {}) == "Keep {literal}."


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"subject": "cat", "unknown": "x"},
        {"subject": ""},
        {"subject": "  "},
        {"subject": 1},
        {"subject": None},
        {"subject": "a" * 10001},
        {1: "cat"},
        [],
    ],
)
def test_render_requires_exact_nonblank_string_values(tmp_path, values):
    store = PresetStore(tmp_path)
    preset = store.save("Example", "Draw {subject}")
    with pytest.raises(ValueError):
        store.render(preset.id, values)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title": ""},
        {"title": "a" * 121},
        {"template": " "},
        {"template": "a" * 10001},
        {"description": "a" * 1001},
        {"template": "\x00"},
        {"builtin": 1},
        {"id": "../../file"},
        {"template": " ".join("{f" + str(i) + "}" for i in range(33))},
    ],
)
def test_preset_limits(kwargs):
    values = {"id": "example", "title": "Example", "template": "Draw"}
    values.update(kwargs)
    with pytest.raises(ValueError):
        PromptPreset(**values)


def test_output_and_preset_count_limits(tmp_path, monkeypatch):
    store = PresetStore(tmp_path)
    preset = store.save("Repeated", "{subject}" * 3)
    with pytest.raises(ValueError, match="rendered prompt"):
        store.render(preset.id, {"subject": "a" * 10000})
    monkeypatch.setattr("davinci.presets.MAX_PRESETS", 1)
    with pytest.raises(ValueError, match="At most"):
        store.save("Second", "Static")
    assert store.get(preset.id) == preset


@pytest.mark.parametrize(
    "data",
    [
        [],
        {},
        {"version": True, "presets": []},
        {"version": 2, "presets": []},
        {"version": 1, "presets": [], "api_key": "no"},
        {"version": 1, "presets": [{}]},
        {"version": 1, "presets": [None]},
    ],
)
def test_invalid_store_schema(tmp_path, data):
    store = PresetStore(tmp_path)
    store.path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        store.list()


@pytest.mark.parametrize("corruption", ["duplicate", "builtin", "protected", "extra"])
def test_invalid_custom_records(tmp_path, corruption):
    store = PresetStore(tmp_path)
    saved = store.save("Custom", "{subject}")
    data = json.loads(store.path.read_text())
    item = data["presets"][0]
    if corruption == "duplicate":
        data["presets"].append(item.copy())
    elif corruption == "builtin":
        item["builtin"] = True
    elif corruption == "protected":
        item["id"] = store.list()[0].id
    else:
        item["credential"] = "no"
    store.path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        store.get(saved.id)


def test_missing_ids_and_isolated_workspaces(tmp_path):
    store = PresetStore(tmp_path / "one")
    saved = store.save("One", "Plain text")
    with pytest.raises(KeyError):
        PresetStore(tmp_path / "two").get(saved.id)
    with pytest.raises(KeyError):
        store.delete("missing")
    with pytest.raises(KeyError):
        store.save("No", "No", preset_id="missing")


@pytest.mark.parametrize("operation", ["save", "delete"])
def test_atomic_failure_preserves_presets(tmp_path, monkeypatch, operation):
    store = PresetStore(tmp_path)
    saved = store.save("Keep", "{subject}")
    before = store.path.read_bytes()

    def fail(*args):
        raise OSError("simulated replacement failure")

    monkeypatch.setattr("davinci.preferences.os.replace", fail)
    with pytest.raises(OSError):
        if operation == "delete":
            store.delete(saved.id)
        else:
            store.save("Changed", "changed", preset_id=saved.id)
    assert store.path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [store.path]
    assert store.get(saved.id) == saved


def test_brief_formats_only_provided_details_as_plain_text():
    brief = CreativeBrief(
        subject="  猫 {subject}  ",
        medium="Watercolor",
        composition="Off center",
        lighting="Soft daylight",
        palette="Blue and gold",
        constraints="No lettering",
    )
    assert brief.to_prompt() == (
        "Subject: 猫 {subject}\nMedium: Watercolor\nComposition: Off center\n"
        "Lighting: Soft daylight\nPalette: Blue and gold\nConstraints: No lettering"
    )
    assert CreativeBrief(lighting="Soft").to_prompt() == "Lighting: Soft"
    with pytest.raises(FrozenInstanceError):
        brief.subject = "changed"
    with pytest.raises(ValueError):
        CreativeBrief().to_prompt()


@pytest.mark.parametrize("value", [None, 1, "\x00", "a" * 2001])
def test_brief_validation(value):
    with pytest.raises(ValueError):
        CreativeBrief(subject=value)
