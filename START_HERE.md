# Start here: offline CPU sandbox

This repository has two forms:

- **Public git checkout:** MIT-licensed application, tests, documentation, and bundle-building scripts. No model, native runtime, or package wheels are tracked.
- **`DaVinci-sandbox.zip`:** the upload bundle, containing that source plus the actual CPU runtime, quantized model, licenses, and offline wheels.

Uploading GitHub's ordinary source ZIP does **not** include the model. Use the locally built `dist/DaVinci-sandbox.zip`.

## Target

- Linux x86_64, glibc **2.35 or newer** (not musl/Alpine).
- Python **3.11+** for standard-library model checks. Bundled package wheels target **CPython 3.11**.
- CPU only. Defaults: **2 threads, 1 slot, 2,048-token context**.
- Intended for a sandbox with **up to 4 GB RAM**. The server's measured peak on the build machine was approximately 0.7 GiB; the app, Python process, and other sandbox processes add to that. This is not a memory-limit guarantee.
- The default ZIP omits the frozen desktop executable and browser binaries to keep it smaller. Application source, NiceGUI, and native-backend Python wheels are included. Browser mode needs no display; the actual desktop window does.
- Allow several GB of disk space for the ZIP, extracted payload, and virtual environment. The model alone is 396,705,472 bytes.

## 1. Verify the extracted upload

From the extracted `DaVinci-sandbox` directory:

```bash
python3 sandbox/verify_bundle.py --repair-permissions
python3 sandbox/run_model.py --check
```

Checksums detect missing/corrupt files. They are not cryptographic signatures of the publisher. The archive's external `.sha256` file can be checked separately before extraction.

## 2. Test real CPU inference, with no pip installation

```bash
python3 sandbox/check_model.py
```

This starts a temporary loopback-only server, tests text generation, SSE streaming, a **forced named tool call**, and tool-result continuation, then stops it. Results go to `test-results/local-model/`. It does not require NiceGUI, Pydantic AI, a GPU, an API key, or internet access.

A forced call proves tool-call transport works for the test. It does **not** evaluate autonomous tool selection or reasoning quality.

## 3. Install the editable app and agent/test SDKs offline

```bash
python3 sandbox/install.py
.venv/bin/python -m pytest
.venv/bin/python sandbox/check_model.py --with-agent
```

The installer uses **only `wheelhouse/`**, disables the pip index/version check, and installs the source **editable**, so the training AI's changes are used immediately. It also includes Pydantic AI's OpenAI-compatible provider SDK, not just the interface dependencies.

On another Python version, or if your sandbox's package policy requires its configured offline PyPI mirror:

```bash
python3 sandbox/install.py --use-mirror
```

This option permits package-index access; configure it to your sandbox's offline mirror. The default does not use an index. Python's `venv`/`ensurepip` support must be installed in the sandbox image ahead of time.

## 4. Run the local model service for the agent you build

```bash
python3 sandbox/run_model.py
```

- Base URL: `http://127.0.0.1:8001/v1`
- Model identifier: `davinci-local`
- API key: no authentication is configured. If a client SDK requires a string, use the non-secret placeholder `local-only`.
- No hosted OpenAI account or service is used.
- Stop with Ctrl+C. Only one inference request should run at a time.

The launcher verifies the model/runtime checksums and CPU/libc compatibility. If the system blocks native executables or loopback networking, the sandbox policy must be changed; pip cannot work around those restrictions. If the mount is `noexec`, copy the extracted directory to an allowed executable location.

## 5. Run DaVinci

For a training sandbox without a desktop display:

```bash
.venv/bin/davinci --browser --port 8080
```

For a graphical Linux session:

```bash
.venv/bin/davinci --software-rendering
```

The current DaVinci interface **still uses its labelled demo adapter**. Merely starting the local model does not connect it to the UI. Integrating Pydantic AI into the app is the training AI's task: read **`docs/NEXT_TASK.md`** and **`docs/OFFLINE_TESTING.md`**.

Use scripted TestModel/FunctionModel tests for deterministic orchestration, then opt-in local-model checks for actual inference. This 0.6B model is a lightweight integration target, not a production-quality creative agent.

## Rebuild the upload bundle on a connected Linux machine

```bash
uv sync --extra build --extra dev --extra agent
uv run python scripts/bundle_offline.py --with-tests --with-agent
uv run python scripts/build_sandbox.py
```

The builder fetches pinned, checksum-verified model/runtime assets. Its first build needs a C/C++ compiler, CMake, and standard Linux development tools. Later sandbox inference does not need them. It includes the pinned llama.cpp source archive in case a separate compatible runtime build is needed.

Output: **`dist/DaVinci-sandbox.zip`** and **`dist/DaVinci-sandbox.zip.sha256`**. To include a previously built frozen desktop app as well, pass `--include-desktop`; check its platform and third-party distribution obligations first.

## Licenses

DaVinci's own code is MIT licensed. The Qwen model is Apache-2.0, llama.cpp is MIT, and bundled package wheels retain their own licenses, including the Qt backend's licenses. See **`THIRD_PARTY.md`** and the license files inside the upload. Do not relabel the entire bundle as MIT.
