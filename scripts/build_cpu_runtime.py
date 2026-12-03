"""Build a baseline Linux x86_64 llama-server without GPU or download-time dependencies.

Run from the trusted project, never from a downloaded source directory. This
script does not download anything: build_sandbox.py supplies a verified archive.
"""

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(archive: Path, jobs: int = 2) -> Path:
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SystemExit("This CPU bundle targets Linux x86_64; build another target separately.")
    assets = json.loads((ROOT / "sandbox/assets.json").read_text())
    with archive.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    if checksum != assets["runtime"]["sha256"]:
        raise ValueError("llama.cpp archive checksum mismatch")
    cache = ROOT / ".bundle-cache"
    cache.mkdir(exist_ok=True)
    source_dir = Path(tempfile.mkdtemp(prefix="source-", dir=cache))
    with tarfile.open(archive) as source:
        source.extractall(source_dir, filter="data")
    roots = list(source_dir.iterdir())
    if len(roots) != 1 or not roots[0].is_dir():
        raise ValueError("Unexpected source archive layout")
    build_dir = Path(tempfile.mkdtemp(prefix="build-", dir=cache))
    flags = [
        "-DCMAKE_BUILD_TYPE=Release",
        "-DBUILD_SHARED_LIBS=OFF",
        "-DGGML_NATIVE=OFF",
        "-DGGML_OPENMP=OFF",
        "-DGGML_BACKEND_DL=OFF",
        "-DGGML_AVX=OFF",
        "-DGGML_AVX2=OFF",
        "-DGGML_BMI2=OFF",
        "-DGGML_FMA=OFF",
        "-DGGML_F16C=OFF",
        "-DGGML_AVX512=OFF",
        "-DGGML_AVX_VNNI=OFF",
        "-DGGML_AVX512_VNNI=OFF",
        "-DGGML_LLAMAFILE=OFF",
        "-DLLAMA_BUILD_TESTS=OFF",
        "-DLLAMA_BUILD_EXAMPLES=OFF",
        "-DLLAMA_BUILD_SERVER=ON",
        "-DLLAMA_CURL=OFF",
        "-DLLAMA_OPENSSL=OFF",
        "-DLLAMA_LLGUIDANCE=OFF",
        "-DCMAKE_C_FLAGS=-march=x86-64 -mtune=generic",
        "-DCMAKE_CXX_FLAGS=-march=x86-64 -mtune=generic",
        "-DCMAKE_EXE_LINKER_FLAGS=-static-libstdc++ -static-libgcc",
    ]
    subprocess.run(
        ["cmake", "-S", str(roots[0]), "-B", str(build_dir), *flags], cwd=ROOT, check=True
    )
    subprocess.run(
        [
            "cmake",
            "--build",
            str(build_dir),
            "--target",
            "llama-server",
            "--parallel",
            str(max(1, jobs)),
        ],
        cwd=ROOT,
        check=True,
    )
    destination = ROOT / "vendor/llama.cpp"
    (destination / "bin").mkdir(parents=True, exist_ok=True)
    executable = destination / "bin/llama-server"
    shutil.copy2(build_dir / "bin/llama-server", executable)
    executable.chmod(0o755)
    shutil.copy2(roots[0] / "LICENSE", destination / "LICENSE")
    subprocess.run(["strip", str(executable)], check=True)
    dependencies = subprocess.run(["ldd", str(executable)], capture_output=True, text=True)
    info = {
        "source_revision": assets["runtime"]["revision"],
        "sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
        "platform": platform.system(),
        "architecture": platform.machine(),
        "libc": list(platform.libc_ver()),
        "cmake_flags": flags,
        "dynamic_dependencies": dependencies.stdout,
    }
    (destination / "build-info.json").write_text(json.dumps(info, indent=2) + "\n")
    print(f"CPU server: {executable}")
    print(dependencies.stdout)
    return executable


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    arguments = parser.parse_args()
    build(arguments.archive.resolve(), arguments.jobs)
