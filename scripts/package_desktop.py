"""Build on the target OS; signing and installers are separate release tasks."""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--onefile", action="store_true", help="Use a single-file bundle")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--replace", action="store_true", help="Replace the existing generated app bundle"
    )
    args = parser.parse_args()
    packager = shutil.which("nicegui-pack")
    if packager is None:
        raise SystemExit("Run uv sync --extra build first, then uv run this script.")
    command = [
        packager,
        "--name",
        "DaVinci",
        "--windowed",
        "--onefile" if args.onefile else "--onedir",
        "--add-data",
        f"{ROOT / 'src/davinci/assets'}{os.pathsep}davinci/assets",
    ]
    if args.dry_run:
        command.append("--dry-run")
    if args.replace:
        command.append("--noconfirm")
    command.append(str(ROOT / "desktop_entry.py"))
    subprocess.run(command, cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
