# Offline sandbox testing

There are now two complementary paths:

1. **Deterministic, no-model tests:** TestModel/FunctionModel plus fake tools exercise agent orchestration without inference.
2. **Opt-in local-model tests:** the full upload ZIP includes a real CPU-only Qwen3 0.6B Q4 model and llama.cpp server. `sandbox/check_model.py` verifies inference, streaming, and a forced tool round trip; `--with-agent` also tests a simple real Pydantic AI request. These environment smoke checks do not implement the app's future agent.

See `START_HERE.md` for the complete upload/install/run sequence and platform limits. The default CPU model is an integration target, not evidence of production-level reasoning or autonomous tool choice.

## Current interface

DaVinci currently uses a deterministic `DemoAgent` and bundled artwork. It needs no AI model or API credentials. This is enough to test UI interactions, but **does not test a Pydantic AI agent**, because that integration is deliberately the next task.

## Required next-task test architecture

The next AI must exercise the **real Pydantic AI Agent**, replacing only its model and external dependencies:

- **TestModel:** schema-driven tool execution and structured-output integration checks.
- **FunctionModel:** deterministic scripted tool choices, arguments, text, and error/retry scenarios. Supply a `stream_function` for streaming tests.
- **Agent.override:** inject the test model, dependencies, and toolsets into the same production agent.
- Set `pydantic_ai.models.ALLOW_MODEL_REQUESTS = False` for the deterministic no-model suite. The separately opted-in local-inference suite must allow model requests **only to the loopback server**. Keep external egress blocked in both cases: this flag alone does not constrain arbitrary HTTP inside tools.
- Never initialize provider clients or require a dummy API key just to import the offline test path.
- Fake image, search, filesystem, and other external tools deliberately. Model substitution alone does not mock tools. Use temporary, sandbox-owned directories for file tests.
- Keep the current UI demo distinct from the future **offline agent test mode**. The latter must run through Pydantic AI, not bypass it.

Official testing guide: <https://pydantic.dev/docs/ai/guides/testing/>. Verify APIs against the installed Pydantic AI version.

## Scenario checklist for the next AI

1. Valid prompt produces scripted text through the real adapter into the UI.
2. Scripted model chooses a tool; assert its name, validated arguments, execution count, result, and final answer.
3. Invalid tool arguments trigger validation/retry; bounded invalid outputs terminate with a usable error.
4. A follow-up preserves the right history; separate conversations never share context.
5. Multiple text deltas appear in order, without duplication.
6. Stop during streaming cancels model and tool work and releases busy state.
7. Tool exception, timeout, and invalid structured result produce safe errors and allow another run.
8. Blank/duplicate submissions do not invoke the model.
9. Any generated-image test uses an explicit local fixture and labels it as a test fixture.
10. No credentials, network access, or local model are required for the entire offline suite.

Required next-task commands should include `pytest -m offline` and a documented desktop offline-test launch option. These commands are **requirements for the next task**, not implemented agent features in this interface-only repository.

## Bring dependencies into the sandbox

Prepare dependencies on an internet-connected machine with the **same OS, CPU architecture, and Python version** as the sandbox:

```bash
uv sync --extra build --extra dev --extra agent
uv run python scripts/bundle_offline.py --with-tests --with-agent
```

Copy the repository and `dist/wheelhouse/` into the sandbox. Python itself must already be installed. Then:

```bash
python -m venv .venv
# Linux/macOS; on Windows use .venv\Scripts\activate
. .venv/bin/activate
python -m pip install --no-index --find-links /path/to/wheelhouse davinci-studio
python -m pip install --no-index --find-links /path/to/wheelhouse pytest
pytest
# Launch the installed desktop app:
davinci
```

Use the installed `davinci` command rather than `uv run` in an offline sandbox: uv may otherwise try to download Python or resolve dependencies. The wheelhouse is not cross-platform. OS-level graphical libraries and WebView2/WebKit prerequisites must be provisioned in the sandbox image ahead of time; pip wheels cannot provide all system libraries.

For browser UI tests, install the bundled Playwright wheel and pre-copy the matching Playwright Chromium cache, or set `DAVINCI_TEST_CHROMIUM` to an existing compatible Chromium executable. Without that browser, unit tests and the desktop app can still run, but `scripts/check_ui.py` cannot.

A packaged executable is an alternative to Python installation, but it still needs compatible OS libraries. Test it in the actual sandbox image before distribution.

## What passing means

Passing proves that the code handles the scripted cases, typed data, tool calls, event delivery, cancellation, and UI transitions. It does **not** prove a trained model will choose those tools or produce useful responses. Keep a later, separately approved model-backed evaluation suite for that question.
