# Third-party components

**DaVinci's original code is MIT licensed**; see `LICENSE`. This does not relicense dependencies, model weights, or assets distributed by their respective authors.

## Offline model and runtime

| Component | Origin | License | Included license / provenance |
| --- | --- | --- | --- |
| Qwen3-0.6B model | Qwen / Alibaba Cloud | Apache-2.0 | `models/LICENSE` in the sandbox ZIP; pinned upstream license URL/checksum in `sandbox/assets.json` |
| Q4_K_M quantization | `unsloth/Qwen3-0.6B-GGUF` | Repository declares Apache-2.0 | Model source, exact revision, file size, and SHA-256 recorded in `sandbox/assets.json`; this project does not claim to have trained or quantized it |
| llama.cpp | `ggml-org/llama.cpp` | MIT, with vendored components under their respective licenses | `vendor/llama.cpp/LICENSE`, complete pinned source archive, and `build-info.json` in the sandbox ZIP |

The model is distributed unchanged. Its Apache license is not replaced by DaVinci's MIT license. The runtime is compiled from the pinned source without source modifications, using the recorded CPU-only build options. The source archive preserves the project's vendored third-party notices.

## Python packages

Bundled wheels are unmodified upstream distributions with their license metadata/notices retained inside them. Exact package versions appear in `uv.lock` and in wheel filenames. Important examples:

- NiceGUI: MIT.
- pywebview: BSD-3-Clause.
- Pydantic AI: MIT.
- Linux Qt backend: **PyQt6 and PyQt6-WebEngine use GPLv3/commercial licensing**, while the accompanying Qt libraries have their own LGPL/GPL/commercial terms. These are not MIT components.

The standard sandbox ZIP carries independent Python wheels and source code, not a frozen Qt application. **Before publicly redistributing a frozen desktop executable**, review and satisfy the relevant Qt/PyQt GPL/commercial distribution and corresponding-source requirements, or choose a suitable alternative licensed backend and rebuild. An MIT license on the application does not remove those obligations. A successful technical build is not a license-compliance review.

The original bundled SVG sample illustrations and application CSS were created for DaVinci and are covered by the project's MIT license. No Logen source code, model weights, branding assets, or private configuration were copied into the project.
