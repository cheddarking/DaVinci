"""Verify the upload ZIP's extracted files. Checksums detect corruption, not authorship."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify(root: Path = ROOT, *, repair_permissions: bool = False) -> int:
    root = root.resolve()
    manifest_path = root / "BUNDLE_MANIFEST.json"
    if not manifest_path.is_file():
        raise RuntimeError("No bundle manifest. This command needs the extracted sandbox ZIP.")
    manifest = json.loads(manifest_path.read_text())
    count = 0
    for name, record in manifest["files"].items():
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Unsafe manifest path: {name}")
        path = root / relative
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError(f"Unsafe bundle file: {name}")
        if not path.is_file() or path.stat().st_size != record["bytes"]:
            raise ValueError(f"Missing file or size mismatch: {name}")
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != record["sha256"]:
            raise ValueError(f"Checksum mismatch: {name}")
        if repair_permissions and name == "vendor/llama.cpp/bin/llama-server":
            path.chmod(0o755)
        count += 1
    print(f"PASS: {count} bundle files verified.")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--repair-permissions",
        action="store_true",
        help="Restore the verified llama-server's executable bit after unzip",
    )
    args = parser.parse_args()
    verify(repair_permissions=args.repair_permissions)
