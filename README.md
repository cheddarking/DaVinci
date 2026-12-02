# DaVinci

A stripped-down creative desktop studio inspired by Logen: chat on the left, artwork on the right. Built in **Python with NiceGUI and pywebview**, not Electron or TypeScript.

**Status:** interface-only prototype. Responses are deterministic demos. Artwork consists of three bundled original SVG illustrations, not generated images. There is no model, image-generation engine, telemetry, or network API integration.

![DaVinci studio interface](docs/studio.png)

## Run the desktop app

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.11 or newer, then:

```bash
uv sync
uv run davinci
```

This starts a loopback-only local server and opens a standalone desktop window. Closing the window stops the app. The first dependency installation needs internet access; the running demo does not need an AI service.

### Platform requirements

- **Windows:** Microsoft Edge WebView2 Runtime (usually already installed). Run from Windows Python for a Windows desktop app, not from WSL if you want native Windows packaging.
- **macOS:** system WebKit. A packaged app for other users may need signing/notarization.
- **Linux:** a graphical session and Qt system libraries. The Python Qt webview backend is installed by the project. On Ubuntu, missing platform-library errors may require `sudo apt install libegl1 libgl1 libxcb-cursor0 libxkbcommon-x11-0 libnss3 libasound2t64`. Package names vary by distribution.
- **WSL:** WSLg is needed for the desktop window. Without a display, use browser mode for development.

WSLg software rendering is enabled automatically. On other Linux systems with GPU issues, use `uv run davinci --software-rendering`.

For development or browser-based tests:

```bash
uv run davinci --browser --port 8080
```

Then open <http://127.0.0.1:8080>. Browser mode is a development alternative; native desktop mode is the default.

## What works

- New explorations and switching between conversations.
- Prompt shortcuts, multiline input, sending, and stopping a response.
- Chat alongside an artwork canvas; selection, expansion, and sample downloads.
- A small sample gallery and generation-direction controls passed to the demo adapter.
- Clear demo/offline status, error presentation, and session-only state.
- Responsive layout for smaller windows.

Conversations are held only in memory. Closing or refreshing the interface clears them. Format and direction controls set the next request's parameters; they do not transform or generate the sample illustrations.

## Next task: connect Pydantic AI

Give the next coding AI **[docs/NEXT_TASK.md](docs/NEXT_TASK.md)** first. It specifies scope, the adapter boundary, cancellation, security constraints, acceptance criteria, and tests. **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** maps the current app. No agent implementation is included in this task.

## Offline sandbox testing

See **[docs/OFFLINE_TESTING.md](docs/OFFLINE_TESTING.md)** for dependency bundling and the next agent's required `TestModel`/`FunctionModel` test strategy. The current interface works without a model; testing the real agent offline is explicitly part of the next task.

## Checks

```bash
uv sync --extra dev
uv run ruff check .
uv run pytest
uv run playwright install chromium
uv run python scripts/check_ui.py
# Linux with a graphical display: test the actual native window
uv run python scripts/check_native.py
```

The browser check launches its own loopback server on a free port, exercises the interface, and writes screenshots to `test-results/` (ignored by git). Native-window launch must also be checked on the target operating system; browser tests alone do not prove native packaging works.

## Build a desktop executable

From a checkout on the **target operating system**:

```bash
uv sync --extra build
uv run python scripts/package_desktop.py
```

The script invokes NiceGUI's packager to create an executable in `dist/`. Build Windows binaries on Windows, macOS binaries on macOS, and Linux binaries on Linux. There is no cross-platform installer, signing, auto-updater, or installer wizard in this prototype. The source is ready for packaging; consult [docs/TESTING.md](docs/TESTING.md) for what was actually verified in this environment.
