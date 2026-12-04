from dataclasses import FrozenInstanceError, asdict

import pytest

from davinci.preferences import Preferences, PreferenceStore


def test_defaults_are_absent_and_workspace_local(tmp_path):
    store = PreferenceStore(tmp_path / "one")
    assert store.load() == Preferences()
    assert not store.path.exists()
    store.save(Preferences(theme="dark", text_scale=1.5, run_timeout=120))
    assert PreferenceStore(tmp_path / "one").load().theme == "dark"
    assert PreferenceStore(tmp_path / "two").load() == Preferences()
    assert store.reset() == Preferences()
    assert PreferenceStore(tmp_path / "one").load() == Preferences()


def test_all_preferences_round_trip_and_are_frozen(tmp_path):
    value = Preferences("system", 2, False, 600, 100, True, False)
    store = PreferenceStore(tmp_path)
    store.save(value)
    assert PreferenceStore(tmp_path).load() == value
    assert set(asdict(value)) == {
        "theme",
        "text_scale",
        "autosave",
        "run_timeout",
        "max_attachment_mb",
        "reduced_motion",
        "shortcuts",
    }
    with pytest.raises(FrozenInstanceError):
        value.theme = "dark"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"theme": "auto"},
        {"theme": []},
        {"text_scale": True},
        {"text_scale": "1"},
        {"text_scale": 0.74},
        {"text_scale": 2.01},
        {"text_scale": float("nan")},
        {"run_timeout": float("inf")},
        {"run_timeout": 0},
        {"run_timeout": 601},
        {"run_timeout": False},
        {"max_attachment_mb": 1.5},
        {"max_attachment_mb": True},
        {"max_attachment_mb": 0},
        {"max_attachment_mb": 101},
        {"autosave": 1},
        {"reduced_motion": "false"},
        {"shortcuts": None},
    ],
)
def test_strict_validation(kwargs):
    with pytest.raises(ValueError):
        Preferences(**kwargs)


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        b"[]",
        b"null",
        b'{"api_key":"no"}',
        b'{"theme":"dark", "x":1}',
        b'{"autosave":1}',
        b'{"theme":"dark","theme":"light"}',
        b"\xff",
        b" " * 16385,
    ],
)
def test_corrupt_unknown_and_oversized_settings_report_error(tmp_path, payload):
    store = PreferenceStore(tmp_path)
    store.path.write_bytes(payload)
    with pytest.raises(ValueError):
        store.load()
    assert store.path.read_bytes() == payload


def test_partial_config_gets_defaults(tmp_path):
    store = PreferenceStore(tmp_path)
    store.path.write_text('{"theme":"system"}', encoding="utf-8")
    assert store.load() == Preferences(theme="system")


@pytest.mark.parametrize("failure", ["replace", "fsync"])
def test_atomic_failure_preserves_old_file_and_cleans_temporary(tmp_path, monkeypatch, failure):
    store = PreferenceStore(tmp_path)
    store.save(Preferences(theme="dark"))
    original = store.path.read_bytes()

    def fail(*args):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(f"davinci.preferences.os.{failure}", fail)
    with pytest.raises(OSError, match="simulated"):
        store.save(Preferences(theme="system"))
    assert store.path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [store.path]


def test_invalid_save_is_not_written(tmp_path):
    store = PreferenceStore(tmp_path)
    with pytest.raises(ValueError):
        store.save({"theme": "dark"})
    assert not store.path.exists()
