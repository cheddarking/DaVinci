# DaVinci

A lightweight creative desktop interface built with Python, NiceGUI, and pywebview.

The interface includes conversations, prompt shortcuts, an image canvas, a sample gallery, and settings. Responses are deterministic demonstrations, not model-generated answers. The bundled illustrations are sample artwork. State is held in memory for the current session.

## Run

Python 3.11 or newer is required.

```bash
uv sync
uv run davinci
```

The application opens in a desktop window and binds its local server to `127.0.0.1`.

Browser mode:

```bash
uv run davinci --browser --port 8080
```

Open <http://127.0.0.1:8080>. On Linux systems with graphics issues, use `--software-rendering` for the desktop window. A graphical session and the platform's webview libraries are required for native mode; Windows uses WebView2, macOS uses WebKit, and Linux uses Qt.

## Development

```bash
uv sync --extra dev --extra build
uv run ruff check .
uv run pytest
uv run python scripts/check_ui.py
# Linux graphical session:
uv run python scripts/check_native.py
```

Browser checks require a compatible Chromium installation. Set `DAVINCI_TEST_CHROMIUM` to an existing executable, or install the Playwright browser with `uv run playwright install chromium`.

## Packaging

Build on the target operating system:

```bash
uv run python scripts/package_desktop.py
```

Output is written to the ignored `dist/` directory. Build Windows applications on Windows, macOS applications on macOS, and Linux applications on Linux. Signing and installers are separate distribution steps.

## License

DaVinci's original source and sample illustrations are licensed under [MIT](LICENSE). Dependencies retain their own licenses; see [THIRD_PARTY.md](THIRD_PARTY.md).
