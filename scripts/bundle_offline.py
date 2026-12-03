"""Prepare Python wheels on a connected machine matching the sandbox's OS/architecture."""

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--with-tests", action="store_true", help="Include pytest and UI test tools"
    )
    parser.add_argument(
        "--with-agent", action="store_true", help="Include the Pydantic AI/OpenAI-compatible SDK"
    )
    args = parser.parse_args()
    destination = ROOT / "dist" / "wheelhouse"
    destination.mkdir(parents=True, exist_ok=True)
    extras = []
    if args.with_tests:
        extras.append("dev")
    if args.with_agent:
        extras.append("agent")
    source = f"{ROOT}[{','.join(extras)}]" if extras else str(ROOT)
    requirements = destination / "requirements.txt"
    export = [
        "uv",
        "export",
        "--frozen",
        "--no-hashes",
        "--no-emit-project",
        "--format",
        "requirements-txt",
        "--output-file",
        "dist/wheelhouse/requirements.txt",
    ]
    for extra in extras:
        export.extend(["--extra", extra])
    subprocess.run(export, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--constraint",
            str(requirements),
            "--wheel-dir",
            str(destination),
            "hatchling>=1.27",
            "editables>=0.5",
            source,
        ],
        check=True,
    )
    print(f"Offline wheels: {destination}")
    print("Copy wheelhouse and the repository into a matching sandbox, then:")
    print("python -m pip install --no-index --find-links wheelhouse davinci-studio")
    print("Python must already be available. Playwright browser binaries are separate.")


if __name__ == "__main__":
    main()
