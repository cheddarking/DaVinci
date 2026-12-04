"""Desktop entry point. Browser mode is reserved for development and testing."""

import argparse
import os
import sys
from multiprocessing import freeze_support
from pathlib import Path

from nicegui import app, ui

from .art import ASSET_DIR
from .paths import default_workspace, workspace_path
from .ui import Studio


def main() -> None:
    freeze_support()
    parser = argparse.ArgumentParser(description="DaVinci creative desktop studio")
    parser.add_argument(
        "--browser", action="store_true", help="Use browser mode instead of desktop"
    )
    parser.add_argument(
        "--port", type=int, default=None, help="Loopback server port (default: auto)"
    )
    parser.add_argument(
        "--software-rendering", action="store_true", help="Disable native GPU rendering"
    )
    parser.add_argument("--workspace", type=Path, help="Open a persistent workspace directory")
    parser.add_argument(
        "--ephemeral", action="store_true", help="Use a private temporary workspace"
    )
    args = parser.parse_args()
    if args.workspace and args.ephemeral:
        parser.error("Choose either --workspace or --ephemeral, not both.")
    try:
        workspace = (
            workspace_path(args.workspace or default_workspace())
            if args.workspace or (not args.browser and not args.ephemeral)
            else None
        )
    except ValueError as error:
        parser.error(str(error))
    if not args.browser and sys.platform.startswith("linux"):
        os.environ.setdefault("PYWEBVIEW_GUI", "qt")
        # WSLg's virtual GPU may not support QtWebEngine's Vulkan renderer.
        if args.software_rendering or os.environ.get("WSL_DISTRO_NAME"):
            os.environ.setdefault(
                "QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-features=Vulkan"
            )
            os.environ.setdefault("QT_QUICK_BACKEND", "software")
    app.add_static_files("/assets", str(ASSET_DIR))

    @ui.page("/")
    def index() -> None:
        ui.colors(primary="#6552c4", positive="#2f7e68", negative="#a33249")
        Studio(workspace=workspace)

    ui.run(
        title="DaVinci",
        host="127.0.0.1",
        port=args.port if args.port is not None else (8080 if args.browser else None),
        native=not args.browser,
        window_size=(1380, 900) if not args.browser else None,
        reload=False,
        show=False,
        dark=False,
        favicon="✦",
        binding_refresh_interval=0.1,
    )


if __name__ == "__main__":
    main()
