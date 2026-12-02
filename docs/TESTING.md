# Verification record

Date: **02-12-2026**

Environment: Linux x86_64, WSL2/WSLg, Python 3.11.14, NiceGUI 4.1.0, pywebview 6.2.1. Exact Python dependency versions are recorded in `uv.lock`.

## Passed

- `ruff check .`: no findings.
- `pytest`: **9 tests passed**, covering blank/overlong prompts, duplicate-send guards, request snapshots/settings, stable conversation titles, isolated state, sample assets, the demo event contract, and cancellation.
- `python scripts/check_ui.py`: real browser checks passed for prompt shortcuts, send, Shift+Enter, Enter, follow-ups, cancellation, switching conversations, separate-client isolation, canvas selection, expansion/Escape, sample download, gallery, settings, and a 390px-wide layout. No browser page exceptions.
- `python scripts/check_native.py`: **actual native Qt desktop webview** rendered and handled chat and gallery interactions. This is not just a browser-mode test.
- `uv build`: source distribution and Python wheel built successfully.
- `python scripts/package_desktop.py`: Linux directory-based executable bundle built at `dist/DaVinci/DaVinci`.
- `python scripts/check_native.py --executable dist/DaVinci/DaVinci`: **packaged executable** rendered the actual desktop interface and handled chat/gallery interactions.
- `python scripts/bundle_offline.py --with-tests`: matching Linux/Python 3.11 installation wheels prepared at `dist/wheelhouse/`.
- A fresh virtual environment installed DaVinci and pytest using **only the wheelhouse**, with `--offline --no-index`. All 9 unit tests passed against that installed wheel.
- Screenshots from browser and native tests were opened and visually inspected. A clean initial-interface preview is committed as `docs/studio.png`; transient test output is ignored.

## Issues encountered and resolved

- Initial dependency installation started before README.md existed; the editable-package metadata build failed. Created README.md and repeated installation successfully.
- NiceGUI's default row alignment initially collapsed the chat scroll area. Corrected flex heights/stretching and reran all UI checks.
- Quasar's layered important primary colors overrode button colors. Added targeted theme-layer overrides; inspected screenshots after the fix.
- WSLg's Vulkan path repeatedly failed to initialize Skia. Added an explicit `--software-rendering` option and an automatic WSLg fallback, preserving user-specified environment overrides.
- Qt's embedded Chromium does not support Playwright's default browser-context download policy. The native driver uses `connect_over_cdp(..., no_defaults=True)` with Playwright 1.65.3 or newer.

## Platform limitations

- Windows and macOS executables have **not** been built or tested. Build on the target OS and check the webview runtime, signing, and distribution requirements there.
- PyInstaller reported a missing `libxcb-cursor.so.0` dependency for the X11 Qt platform plugin. The WSLg/Wayland native tests passed; X11-only Linux environments may need the `libxcb-cursor0` system package before launch.
- Native tests use a graphical session and software rendering. They enable a temporary loopback-only debug port for automation, not in normal app launches.
- The fresh-environment wheelhouse install was performed without an index or downloads. It was not a test inside the operator's final sandbox image; that image's system libraries, graphics, and sandbox policy still need checking.
- The offline wheelhouse is OS/architecture/Python-version specific. It and the executable bundle are local build artifacts, not committed to git.
- No real AI, Pydantic AI agent, generated image, or model-quality evaluation was tested. These belong to the next task. The demo does not require any AI provider.
- No signed installer, automatic updater, database persistence, or multi-user deployment is included.
