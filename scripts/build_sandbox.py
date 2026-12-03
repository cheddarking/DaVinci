"""Assemble the uploadable Linux CPU sandbox ZIP; large payloads stay out of git.

Run after preparing the Python wheelhouse. Downloads only pinned public assets
on the connected build machine. The resulting archive requires no internet.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from build_cpu_runtime import build

ROOT = Path(__file__).resolve().parents[1]


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(url: str, destination: Path, expected: str | None = None) -> None:
    if destination.is_file() and (expected is None or digest(destination) == expected):
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Download into a new isolated directory, never beside Python/build scripts.
    with tempfile.TemporaryDirectory(prefix="download-", dir=ROOT / ".bundle-cache") as folder:
        temporary = Path(folder) / "payload"
        request = urllib.request.Request(url, headers={"User-Agent": "offline-bundle-builder"})
        with urllib.request.urlopen(request, timeout=180) as source, temporary.open("wb") as target:
            shutil.copyfileobj(source, target)
        if expected and digest(temporary) != expected:
            raise ValueError(f"Checksum mismatch for {destination.name}")
        shutil.copy2(temporary, destination)


def project_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    allowed_dirs = {"src", "tests", "scripts", "docs", "sandbox"}
    allowed_root = {
        "LICENSE",
        "THIRD_PARTY.md",
        "START_HERE.md",
        "README.md",
        "AGENTS.md",
        "pyproject.toml",
        "uv.lock",
        ".python-version",
        ".gitignore",
        "desktop_entry.py",
    }
    files = []
    for name in set(result.stdout.decode().split("\0")) - {""}:
        relative = Path(name)
        if relative.parts[0] not in allowed_dirs and name not in allowed_root:
            continue
        path = ROOT / relative
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Refusing non-regular source file: {relative}")
        if any(part in {"__pycache__", ".venv", ".git"} for part in relative.parts):
            continue
        files.append(path)
    return sorted(files)


def assemble(*, rebuild: bool, jobs: int, include_desktop: bool, output: Path) -> Path:
    config = json.loads((ROOT / "sandbox/assets.json").read_text())
    cache = ROOT / ".bundle-cache"
    cache.mkdir(exist_ok=True)
    archive = ROOT / "vendor/llama.cpp/source.tar.gz"
    fetch(config["runtime"]["url"], archive, config["runtime"]["sha256"])
    runtime = ROOT / "vendor/llama.cpp/bin/llama-server"
    if rebuild or not runtime.exists():
        build(archive, jobs)
    fetch(
        config["model"]["url"], ROOT / "models" / config["model"]["name"], config["model"]["sha256"]
    )
    fetch(
        config["model"]["license_url"], ROOT / "models/LICENSE", config["model"]["license_sha256"]
    )
    wheelhouse = ROOT / "dist/wheelhouse"
    if not list(wheelhouse.glob("davinci_studio-*.whl")):
        raise RuntimeError(
            "Prepare dist/wheelhouse with scripts/bundle_offline.py --with-tests first"
        )
    subprocess.run([sys.executable, str(ROOT / "sandbox/run_model.py"), "--check"], check=True)
    work = ROOT / ".bundle-work"
    work.mkdir(exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="stage-", dir=work)) / "DaVinci-sandbox"
    stage.mkdir()
    for source in project_files():
        destination = stage / source.relative_to(ROOT)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    payloads = [ROOT / "models" / config["model"]["name"], ROOT / "models/LICENSE"]
    payloads.extend(
        ROOT / "vendor/llama.cpp" / name
        for name in (
            "bin/llama-server",
            "LICENSE",
            "build-info.json",
            "source.tar.gz",
        )
    )
    for source in payloads:
        destination = stage / source.relative_to(ROOT)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    (stage / "wheelhouse").mkdir()
    shutil.copy2(wheelhouse / "requirements.txt", stage / "wheelhouse/requirements.txt")
    for source in sorted(wheelhouse.glob("*.whl")):
        shutil.copy2(source, stage / "wheelhouse" / source.name)
    if include_desktop:
        executable_folder = ROOT / "dist/DaVinci"
        if not (executable_folder / "DaVinci").exists():
            raise RuntimeError("Build the desktop executable before using --include-desktop")
        shutil.copytree(executable_folder, stage / "desktop")
    manifest = {
        "schema_version": 1,
        "built_utc": datetime.now(UTC).strftime("%d-%m-%Y %H:%M:%S UTC"),
        "target": "Linux x86_64; CPython 3.11 wheels; runtime needs glibc per build-info.json",
        "model": config["model"],
        "files": {},
    }
    for path in sorted(stage.rglob("*")):
        if path.is_file():
            manifest["files"][str(path.relative_to(stage))] = {
                "sha256": digest(path),
                "bytes": path.stat().st_size,
                "mode": path.stat().st_mode & 0o777,
            }
    (stage / "BUNDLE_MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")
    output.parent.mkdir(parents=True, exist_ok=True)
    # Never destroy the last complete ZIP if packaging is interrupted.
    temporary_zip = output.with_suffix(".zip.part")
    with zipfile.ZipFile(
        temporary_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=5, allowZip64=True
    ) as bundle:
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                stored = path.suffix in {".gguf", ".whl", ".gz"}
                bundle.write(
                    path,
                    str(path.relative_to(stage.parent)),
                    compress_type=zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED,
                )
    temporary_zip.replace(output)
    output.with_suffix(".zip.sha256").write_text(f"{digest(output)}  {output.name}\n")
    print(f"Sandbox ZIP: {output} ({output.stat().st_size / 1024**2:.1f} MiB)")
    print("Unzip, read START_HERE.md, and run: python3 sandbox/check_model.py")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rebuild-runtime", action="store_true")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--include-desktop", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/DaVinci-sandbox.zip")
    args = parser.parse_args()
    assemble(
        rebuild=args.rebuild_runtime,
        jobs=args.jobs,
        include_desktop=args.include_desktop,
        output=args.output.resolve(),
    )
