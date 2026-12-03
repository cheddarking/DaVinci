"""Launch the bundled CPU model. No pip install or internet access is needed.

Usage: python sandbox/run_model.py
The real Pydantic AI integration remains the next application task.
"""

import argparse
import hashlib
import json
import os
import platform
import signal
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def configuration() -> dict:
    return json.loads((ROOT / "sandbox/assets.json").read_text())


def preflight(root: Path = ROOT, *, verify: bool = True) -> tuple[Path, Path]:
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("The bundled runtime requires Linux x86_64.")
    config = json.loads((root / "sandbox/assets.json").read_text())
    runtime_dir = root / "vendor/llama.cpp"
    executable = runtime_dir / "bin/llama-server"
    model = root / "models" / config["model"]["name"]
    if not executable.is_file() or not model.is_file():
        raise RuntimeError(
            "Runtime/model missing. Use the complete sandbox ZIP, not a git-only ZIP."
        )
    build_info = json.loads((runtime_dir / "build-info.json").read_text())
    if not os.access(executable, os.X_OK):
        raise RuntimeError(f"Executable permission missing. Run: chmod +x {executable}")
    libc_name, libc_version = platform.libc_ver()
    required_name, required_version = build_info["libc"]
    if required_name == "glibc":
        if libc_name != "glibc":
            raise RuntimeError("The runtime needs glibc; musl/Alpine needs a separate build.")
        current = tuple(int(v) for v in libc_version.split("."))
        required = tuple(int(v) for v in required_version.split("."))
        if current < required:
            raise RuntimeError(f"Runtime needs glibc >= {required_version}; found {libc_version}.")
    if verify:
        for path, expected in (
            (model, config["model"]["sha256"]),
            (executable, build_info["sha256"]),
        ):
            with path.open("rb") as stream:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
            if actual != expected:
                raise RuntimeError(f"Checksum mismatch: {path.name}")
    return executable, model


def server_command(port: int = 8001, threads: int = 2, *, verify: bool = True) -> list[str]:
    executable, model = preflight(verify=verify)
    return [
        str(executable),
        "--model",
        str(model),
        "--alias",
        "davinci-local",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--ctx-size",
        "2048",
        "--threads",
        str(max(1, min(threads, 4))),
        "--threads-batch",
        str(max(1, min(threads, 4))),
        "--parallel",
        "1",
        "--n-gpu-layers",
        "0",
        "--batch-size",
        "128",
        "--ubatch-size",
        "64",
        "--jinja",
        "--chat-template-kwargs",
        '{"enable_thinking":false}',
        "--no-webui",
    ]


def stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run DaVinci's bundled CPU model on loopback")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument(
        "--check", action="store_true", help="Verify platform and checksums, then exit"
    )
    args = parser.parse_args()
    try:
        command = server_command(args.port, args.threads)
    except (RuntimeError, OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
    if args.check:
        print("PASS: Linux x86_64, compatible libc, model and runtime checksums verified.")
        return
    print(f"Starting CPU inference at http://127.0.0.1:{args.port}/v1", flush=True)
    print("Model: Qwen3 0.6B Q4_K_M; context: 2048; slots: 1; no GPU.", flush=True)
    print("This does not connect the current UI to an agent. Press Ctrl+C to stop.", flush=True)
    process = subprocess.Popen(command, cwd=ROOT, start_new_session=True)
    try:
        process.wait()
    except KeyboardInterrupt:
        pass
    finally:
        stop_process(process)
    if process.returncode not in (0, -signal.SIGTERM, -signal.SIGINT):
        sys.exit(process.returncode or 1)


if __name__ == "__main__":
    main()
