"""Create an editable development environment using bundled wheels only by default.

No root access or model downloads. --use-mirror permits the sandbox's configured
package index; never point that option at a public index in an air-gapped test.
"""

import argparse
import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--use-mirror",
        action="store_true",
        help="Use the sandbox's configured offline PyPI mirror instead of wheels",
    )
    parser.add_argument("--venv", type=Path, default=ROOT / ".venv")
    args = parser.parse_args()
    if sys.version_info < (3, 11):  # noqa: UP036 - entry point may run before installation
        raise SystemExit("Python 3.11+ is required.")
    if sys.version_info[:2] != (3, 11) and not args.use_mirror:
        raise SystemExit("Bundled wheels target CPython 3.11. Use --use-mirror on another Python.")
    destination = args.venv.resolve()
    if not (destination / "pyvenv.cfg").exists():
        venv.EnvBuilder(with_pip=True).create(destination)
    python = destination / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        raise SystemExit("Virtual environment Python is missing.")
    command = [str(python), "-m", "pip", "install", "--disable-pip-version-check"]
    if not args.use_mirror:
        command.extend(
            [
                "--no-index",
                "--find-links",
                str(ROOT / "wheelhouse"),
                "--constraint",
                str(ROOT / "wheelhouse/requirements.txt"),
            ]
        )
    subprocess.run([*command, "hatchling>=1.27", "editables>=0.5"], cwd=ROOT, check=True)
    subprocess.run(
        [*command, "--no-build-isolation", "--editable", f"{ROOT}[dev,agent]"], cwd=ROOT, check=True
    )
    print("Editable app and agent/test dependencies installed.")
    print(f"Test real local inference: {python} sandbox/check_model.py --with-agent")
    print(f"Run unit tests: {python} -m pytest")
    print(f"No display? Use browser mode: {destination / 'bin/davinci'} --browser --port 8080")


if __name__ == "__main__":
    main()
