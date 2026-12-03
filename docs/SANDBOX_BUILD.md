# CPU sandbox bundle verification

Date: **03-12-2026**. Target requested by the operator: **Linux x86_64, no GPU, 4 GB RAM or less**, with an offline PyPI mirror and no external internet access.

## Included payload

- Original Python/NiceGUI application source and training handoff.
- Qwen3-0.6B Q4_K_M GGUF, **396,705,472 bytes**, unmodified from the pinned quantization repository.
- A baseline x86_64 `llama-server`, built without GPU backends, native-host CPU tuning, AVX/AVX2, OpenMP, or dynamic backend plugins. libstdc++ and libgcc are linked statically; the executable still needs the host's glibc/libm (build host: glibc 2.35).
- Exact upstream source revision, model/source/license checksums, runtime build metadata, source archive, and original licenses.
- CPython 3.11 Linux wheels for the application, pytest, editable installation, and the optional Pydantic AI/OpenAI-compatible SDK.
- Standard-library-only launch, integrity verification, and real-inference smoke checks.

No `.git`, `.venv`, private configuration, model-build cache, or conversation logs are intended to be included. Only allowlisted project files and the explicit payload files are copied by the bundle builder. Large payloads and ZIP outputs are ignored by git.

## Observed checks

- Existing interface/unit checks remain separate from inference checks.
- **14 unit tests passed**, including bundle corruption/traversal guards and runtime checksum/libc preflight tests.
- Lint passed for the application, sandbox helpers, and builder.
- Real CPU model health, text inference, SSE streaming, forced named function call, and tool-result continuation passed.
- A real **Pydantic AI 2.78.0** request through its OpenAI-compatible provider to the local server passed. No hosted OpenAI account or credential was used.
- A complete ZIP was extracted into a clean directory, all payload checksums verified, executable permission restored, and the source installed editable using **only bundled wheels with no package index**. All 14 unit tests and the real model/SDK smoke check passed from that extracted installation. The dependency builder/installer also carries an export of `uv.lock` as pip constraints, preventing a later mirror version from silently changing application dependencies.
- The combined model/SDK smoke check took approximately **12 seconds** on the build machine. The **server process** peaked at approximately **698 MiB RSS**. These are environment-specific observations, not a latency or whole-sandbox RAM guarantee.

The Pydantic AI SDK removed an `instrument` constructor argument from an older API shape; the probe was corrected to use the currently documented constructor and rerun successfully.

## What this does not prove

- The desktop app is not yet connected to a real Pydantic AI adapter. The next coding AI still has that task.
- The tool test forces the function name. It does not measure autonomous tool selection, reasoning quality, robustness on creative requests, or training effectiveness.
- The final training sandbox image has not been tested here. Its exact RAM/CPU/time limits, glibc version, executable-mount policy, and permission to bind loopback still matter.
- A small 0.6B model is chosen to keep memory use modest. It is not a substitute for later evaluations against the intended production model.
- CPU inference needs no display, but native desktop testing requires a graphical environment and the appropriate system webview libraries.

## Distribution

The public repository contains the MIT-licensed original code and reproducible builder configuration, not weights or native binaries. The locally generated `dist/DaVinci-sandbox.zip` is the upload artifact. Third-party components retain their licenses; see `THIRD_PARTY.md`. Frozen desktop redistribution has additional Qt/PyQt license obligations and is not included by default.
