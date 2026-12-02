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
    args = parser.parse_args()
    destination = ROOT / "dist" / "wheelhouse"
    destination.mkdir(parents=True, exist_ok=True)
    source = f"{ROOT}[dev]" if args.with_tests else str(ROOT)
    subprocess.run(
        [sys.executable, "-m", "pip", "wheel", "--wheel-dir", str(destination), source],
        check=True,
    )
    print(f"Offline wheels: {destination}")
    print("Copy wheelhouse and the repository into a matching sandbox, then:")
    print("python -m pip install --no-index --find-links wheelhouse davinci-studio")
    print("Python must already be available. Playwright browser binaries are separate.")


if __name__ == "__main__":
    main()
