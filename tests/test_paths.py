from pathlib import Path

import pytest

from davinci import paths
from davinci.widgets import readable_size, timestamp


def test_linux_data_root_respects_xdg(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert paths.user_data_dir() == tmp_path / "DaVinci"
    assert paths.default_workspace() == tmp_path / "DaVinci/workspaces/default"


def test_windows_data_root_respects_local_app_data(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert paths.user_data_dir() == tmp_path / "DaVinci"


def test_workspace_cannot_be_a_root_or_existing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "APP_ROOT", tmp_path / "application")
    with pytest.raises(ValueError, match="filesystem root"):
        paths.workspace_path(Path(tmp_path.anchor))
    file = tmp_path / "file.txt"
    file.write_text("fixture")
    with pytest.raises(ValueError, match="directory"):
        paths.workspace_path(file)


def test_source_workspaces_must_use_ignored_location(tmp_path, monkeypatch):
    project = tmp_path / "application"
    project.mkdir()
    monkeypatch.setattr(paths, "APP_ROOT", project)
    for value in (project, project / "src", project / "docs/private-data"):
        with pytest.raises(ValueError, match="source tree"):
            paths.workspace_path(value)
    assert paths.workspace_path(project / ".davinci/private") == project / ".davinci/private"
    assert paths.workspace_path(tmp_path / "user-data/project") == tmp_path / "user-data/project"


def test_workspace_symlink_cannot_bypass_source_tree_guard(tmp_path, monkeypatch):
    project = tmp_path / "application"
    project.mkdir()
    monkeypatch.setattr(paths, "APP_ROOT", project)
    alias = tmp_path / "alias"
    try:
        alias.symlink_to(project, target_is_directory=True)
    except OSError:
        pytest.skip("Symlinks are not supported")
    with pytest.raises(ValueError, match="source tree"):
        paths.workspace_path(alias / "src")


def test_dates_use_requested_day_month_year_format():
    assert timestamp(0) == "01-01-1970 00:00 UTC"
    assert timestamp(None) == "In progress"


@pytest.mark.parametrize(
    "value,expected",
    [
        (12, "12 bytes"),
        (1024, "1.0 KB"),
        (1536, "1.5 KB"),
        (1024 * 1024, "1.0 MB"),
        (5 * 1024 * 1024, "5.0 MB"),
    ],
)
def test_human_readable_file_sizes(value, expected):
    assert readable_size(value) == expected
