# Next task: integrate a Pydantic AI agent into DaVinci

Use this document as the starting prompt for the next coding AI.

## Your assignment

You are working on **DaVinci**, a Python desktop creative studio built with **NiceGUI + pywebview**. The interface is already implemented. Replace the deterministic demo assistant with a **Pydantic AI** agent. Preserve the existing desktop layout and working interactions. Do not migrate to Electron, TypeScript, PySide6, Streamlit, or another UI framework.

The operator intentionally split the work into two tasks:

1. Current task: standalone desktop interface, using explicitly labelled mock responses and sample artwork.
2. **Your task:** integrate the Pydantic AI agent. No real agent is implemented yet.

## First steps

1. Read README.md, docs/ARCHITECTURE.md, and docs/TESTING.md.
2. Run the unit tests and UI smoke check before editing.
3. Inspect `src/davinci/agent.py`, `state.py`, and `ui.py`.
4. Confirm the desired model provider, model identifier, credentials source, and whether real image generation is part of this task. These decisions have **not** been made. Do not choose a paid service or make billable calls without approval.
5. Consult the current official Pydantic AI docs for the installed version before implementing its APIs. Pin compatible dependencies and update `uv.lock`.

## Existing integration seam

`Studio(adapter=...)` accepts any object satisfying `AgentAdapter`:

```python
class AgentAdapter(Protocol):
    def run(self, request: AgentRequest) -> AsyncIterator[AgentEvent]: ...
```

`AgentRequest` is an immutable snapshot containing:

- `conversation_id`: stable within a conversation;
- `messages`: ordered tuple of `Message(role, content)`, including the latest user turn;
- `settings`: aspect ratio (`1:1`, `4:3`, `16:9`) and creative direction.

The UI currently consumes three event kinds:

- `status`: replace the visible status text;
- `text`: append a text delta to the current assistant message;
- `complete`: finish the response.

The UI owns its `asyncio` task. Stop and disconnect cancel that task. Cancellation must propagate into the model stream and tool tasks, not merely hide their output. The UI prevents switching conversations and submitting again while a run is active; snapshots prevent later settings edits from changing an in-flight request.

## Suggested implementation

- Add a separate real-agent module, keeping provider and Pydantic AI imports out of the view layer.
- Configure the model and credentials through environment variables or a clearly documented Python configuration object. Store no credentials in git, logs, rendered HTML, browser storage, or screenshots.
- Keep demo mode available for offline development. Make the current mode unambiguous; never fall back from a failed real request to an unlabelled demo result.
- Inject the selected adapter in one factory/composition point rather than embedding model setup into NiceGUI callbacks.
- Maintain Pydantic AI message history per conversation. Translate messages deliberately; do not resend the whole UI transcript plus a duplicate backend history, and do not lose tool messages by reconstructing them from plain text.
- Keep blocking I/O and CPU-heavy tools off the NiceGUI event loop.
- Stream text through the existing event boundary. Provide timeouts, bounded retries, useful status, sanitized errors, and retry behavior that cannot duplicate the user's last turn.
- Use typed Pydantic models for tool inputs and structured results. Validate paths, URLs, file types, and model outputs before treating them as app data.

## Image tools

No image engine or image provider has been selected. The three SVG illustrations are bundled samples, **not agent outputs**. A Pydantic AI language model does not automatically generate images.

If image generation is approved, introduce a typed image-result event and a separate generated-artifact model rather than overwriting the sample records. Define ownership/lifetime of generated files, allowed save directories, metadata, error events, download handling, and gallery persistence. Only display a result as generated when the tool actually succeeds. Any external image service and associated costs require operator approval.

## Scope boundaries

- Keep default launch as a standalone desktop window: `uv run davinci`.
- Keep the loopback bind; do not expose a network service, add public tunnelling, or turn this into a hosted multi-user app.
- Do not add authentication, billing, licensing, model downloaders, auto-updaters, training pipelines, or unrelated infrastructure.
- Do not invent training data, model-evaluation results, or provider credentials.
- Persistence is currently session-only. If durable conversations are needed, agree the storage and privacy behavior before adding them.

## Acceptance criteria

- [ ] The desktop app launches with the existing chat/canvas/gallery/settings layout.
- [ ] Demo mode still runs with no provider credentials.
- [ ] Real mode clearly indicates the configured agent rather than claiming a connection before verification.
- [ ] A user turn invokes a real Pydantic AI agent and streams the result into the correct conversation.
- [ ] Follow-ups retain context; separate conversations never share histories or tool outputs.
- [ ] Stop/disconnect cancels the underlying stream and tools, leaving the UI usable.
- [ ] Missing credentials, offline services, invalid results, timeouts, and tool errors produce actionable errors without exposing secrets.
- [ ] Repeated send/retry cannot duplicate a turn or leave the UI stuck busy.
- [ ] No sample image is presented as generated.
- [ ] Unit tests use a fake/test model, not paid API calls.
- [ ] UI tests, lint, desktop smoke test, and wheel/executable packaging still pass, with platform limitations reported.
- [ ] README, architecture, `.env.example`, lockfile, and testing notes match the implementation.

## Offline sandbox testing is mandatory

The operator will test inside a sandbox with **no internet and no local AI model**. Read `docs/OFFLINE_TESTING.md` before implementing.

- Provide an offline agent mode that runs the real Pydantic AI agent with `TestModel` or scripted `FunctionModel` callbacks and mocked external tools. Do not simply reuse `DemoAgent` and call that an agent test.
- Block real model requests, require no API keys for offline imports, and support a fully blocked network.
- Include deterministic tests for tool calls, validation/retry, streaming, cancellation, follow-ups, isolation, and failure recovery.
- Provide `pytest -m offline` and document a desktop launch command for the agent's offline test mode.
- Extend and regenerate the matching-platform wheelhouse after adding dependencies, so all tests can install without downloads. Include any fixture files.
- Report the distinction between integration coverage and real-model quality; do not claim offline fixtures evaluate the trained model's reasoning.

## Required handoff

Report changed files, exact run commands, tests run with results, provider configuration, any billable checks explicitly approved and run, and remaining limitations. Do not report an untested desktop build as working on every operating system.
