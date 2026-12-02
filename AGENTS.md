# Working on DaVinci

## Scope

Python-only application using NiceGUI + pywebview. Desktop/native launch is the default. The first task delivered the interface; the next task is Pydantic AI integration. Read `docs/NEXT_TASK.md` and `docs/OFFLINE_TESTING.md` before implementing an agent.

## Commands

```bash
uv sync --extra dev --extra build
uv run davinci
uv run davinci --browser --port 8080
uv run ruff check .
uv run pytest
uv run python scripts/check_ui.py
# Linux graphical session only:
uv run python scripts/check_native.py
uv build
uv run python scripts/package_desktop.py
```

## Constraints

- Preserve the chat/canvas layout and standalone desktop launch.
- Keep model/provider code behind the adapter boundary, not in NiceGUI callbacks.
- No live AI requests or paid tools without approval. No keys or private transcripts in git.
- Label demo responses, sample artwork, and offline test fixtures honestly.
- State is session-only and isolated per client. Never introduce shared global chat history.
- Keep user input as plain text, bind only to loopback, and allow cancellation to reach underlying work.
- Keep tests runnable with no internet and no local model; model-backed evaluations are separate.
- Build executables on their target OS; report platform-specific verification accurately.
- Do not commit `.venv`, `dist`, build output, logs, screenshots containing user data, or credentials.
