"""Choose private user-data locations without writing conversations into source folders."""

import os
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2]


def user_data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return base / "DaVinci"


def default_workspace() -> Path:
    return user_data_dir() / "workspaces/default"


def workspace_path(value: str | Path) -> Path:
    path = Path(value).expanduser().resolve()
    if path == Path(path.anchor):
        raise ValueError("Choose a dedicated workspace directory, not a filesystem root.")
    if path == APP_ROOT or path.is_relative_to(APP_ROOT):
        ignored = APP_ROOT / ".davinci"
        if path != ignored and not path.is_relative_to(ignored):
            raise ValueError(
                "Keep private workspaces outside the source tree, "
                "or inside its ignored .davinci folder."
            )
    if path.exists() and not path.is_dir():
        raise ValueError("The workspace location must be a directory.")
    return path
