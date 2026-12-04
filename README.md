# DaVinci

A local creative desktop workspace built with Python, NiceGUI, and pywebview.

## Features

- Persistent conversations with search, rename, duplication, archive/restore, and export.
- A reference library for PNG/JPEG/WebP images and UTF-8 text, Markdown, and JSON files.
- Image zoom, panning, fit, expansion, and side-by-side comparison.
- Favourites, reference names/notes, file metadata, and downloads.
- Structured creative briefs and reusable plain-placeholder prompt presets.
- Saved themes, text scale, autosave, timeouts, reduced motion, and shortcuts.
- Response history, cancellation, timeout handling, and explicit retry.
- Workspace ZIP import/export with validated files and remapped identifiers.

Assistant responses currently use a labelled deterministic demonstration adapter. Sample illustrations and imported images are not generated outputs. The app does not make hosted model requests or collect credentials.

## Run

Python 3.11 or newer is required.

```bash
uv sync
uv run davinci
```

Native mode opens a standalone desktop window and binds the local server to `127.0.0.1`. It uses a persistent workspace in the operating system's user-data directory.

```bash
uv run davinci --workspace /path/to/private/workspace
uv run davinci --ephemeral
uv run davinci --browser --port 8080
uv run davinci --browser --port 8080 --workspace /path/to/private/workspace
```

Browser mode is available at <http://127.0.0.1:8080>. Without an explicit workspace it uses isolated temporary state. Use one active editor per workspace; concurrent windows do not merge changes automatically.

Windows needs WebView2, macOS uses WebKit, and Linux needs a graphical session and Qt system libraries for native mode. WSLg uses software rendering automatically. On other Linux systems with graphics issues, add `--software-rendering`. Browser mode does not need a native desktop display.

## Local data

Workspaces contain SQLite conversation/media records, managed files, and JSON preferences/presets/run metadata. Imported raster images are validated and reencoded without EXIF data; originals outside the workspace are not modified. Removing a conversation preserves its library media. Duplicating copies its messages/settings, not attachment files.

Autosave controls conversation messages; explicit library, preset, rename, and archive actions save immediately. Use Save workspace before closing or switching directories when autosave is disabled. Workspace exports contain conversations and managed media, so share them deliberately. Private workspaces, environments, model weights, and build outputs are excluded from Git.

## Development

```bash
uv sync --extra dev --extra build
uv run ruff check .
uv run pytest
uv run python scripts/count_loc.py
uv run python scripts/check_ui.py
uv run python scripts/check_workspace_ui.py
# Linux graphical session:
uv run python scripts/check_native.py
```

Browser checks require compatible Chromium. Set `DAVINCI_TEST_CHROMIUM` to an existing executable or install the Playwright browser with `uv run playwright install chromium`. Checks use temporary data and ignored output directories.

## Packaging

Build on the target operating system:

```bash
uv run python scripts/package_desktop.py
```

Use `--replace` to replace a previous generated bundle. Output is written to the ignored `dist/` directory. Build Windows applications on Windows, macOS applications on macOS, and Linux applications on Linux. Signing, installers, and dependency-license compliance are separate distribution steps.

## License

DaVinci's original source and sample illustrations are licensed under [MIT](LICENSE). Dependencies retain their own licenses; see [THIRD_PARTY.md](THIRD_PARTY.md).
