"""Count authored application/test/tooling code, not lockfiles or vendored payloads.

Reports physical, nonblank, and code-only lines separately. Python docstrings,
comment-only lines, and blank lines do not contribute to the strict code metric.
Works in a git checkout and in an extracted source archive.
"""

import argparse
import ast
import io
import json
import re
import subprocess
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {"src", "tests", "scripts"}
EXCLUDED = {
    "__pycache__",
    ".venv",
    "vendor",
    "models",
    "dist",
    "build",
    ".git",
    ".davinci",
    "workspace-data",
}


def count_python(text: str) -> dict[str, int]:
    tree = ast.parse(text)
    lines = text.splitlines()
    comments = set()
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT:
            line = lines[token.start[0] - 1]
            if not line[: token.start[1]].strip():
                comments.add(token.start[0])
    docstrings = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = node.body
        if not body or not isinstance(body[0], ast.Expr):
            continue
        value = body[0].value
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            continue
        for number in range(value.lineno, value.end_lineno + 1):
            prefix = lines[number - 1][: value.col_offset] if number == value.lineno else ""
            suffix = lines[number - 1][value.end_col_offset :] if number == value.end_lineno else ""
            if not prefix.strip() and not suffix.strip(" ;\t"):
                docstrings.add(number)
    nonblank = {index for index, line in enumerate(lines, 1) if line.strip()}
    return {
        "physical": len(lines),
        "nonblank": len(nonblank),
        "code": len(nonblank - comments - docstrings),
        "comment": len(nonblank & comments),
        "docstring": len(nonblank & docstrings),
    }


def count_css(text: str) -> dict[str, int]:
    lines = text.splitlines()
    clean = re.sub(
        r"/\*.*?\*/", lambda match: "\n" * match.group().count("\n"), text, flags=re.DOTALL
    )
    nonblank = sum(bool(line.strip()) for line in lines)
    code = sum(bool(line.strip()) for line in clean.splitlines())
    return {
        "physical": len(lines),
        "nonblank": nonblank,
        "code": code,
        "comment": nonblank - code,
        "docstring": 0,
    }


def collect_files(root: Path) -> list[Path]:
    root = root.resolve()
    if (root / ".git").exists():
        result = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
            ],
            capture_output=True,
            check=True,
        )
        candidates = [root / name for name in result.stdout.decode().split("\0") if name]
    else:
        candidates = [
            path
            for folder in ALLOWED
            if (root / folder).is_dir()
            for path in (root / folder).rglob("*")
        ]
        candidates.append(root / "desktop_entry.py")
    files = set()
    for path in candidates:
        if not path.is_file() or path.is_symlink() or path.suffix not in {".py", ".css"}:
            continue
        relative = path.relative_to(root)
        if relative.parts[0] not in ALLOWED and str(relative) != "desktop_entry.py":
            continue
        if EXCLUDED.intersection(relative.parts) or not path.resolve().is_relative_to(root):
            continue
        files.add(path)
    return sorted(files)


def make_report(root: Path = ROOT) -> dict:
    root = root.resolve()
    result = {
        "definition": "Authored Python/CSS; no docs, lockfiles, generated or vendor files.",
        "categories": {},
        "files": [],
        "total": {
            "files": 0,
            "physical": 0,
            "nonblank": 0,
            "code": 0,
            "comment": 0,
            "docstring": 0,
        },
    }
    for path in collect_files(root):
        relative = str(path.relative_to(root))
        category = (
            "application"
            if relative.startswith("src/")
            else ("tests" if relative.startswith("tests/") else "tooling")
        )
        text = path.read_text(encoding="utf-8")
        count = count_python(text) if path.suffix == ".py" else count_css(text)
        summary = {"path": relative, "category": category, **count}
        result["files"].append(summary)
        category_total = result["categories"].setdefault(
            category, {key: 0 for key in result["total"]}
        )
        for totals in (category_total, result["total"]):
            totals["files"] += 1
            for key, value in count.items():
                totals[key] += value
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--minimum", type=int, default=0)
    parser.add_argument("--metric", choices=["physical", "nonblank", "code"], default="code")
    parser.add_argument("--json", type=Path, help="Write a detailed report outside tracked source")
    arguments = parser.parse_args()
    result = make_report(arguments.root)
    print(result["definition"])
    print(f"{'Category':<16} {'Files':>6} {'Physical':>10} {'Nonblank':>10} {'Code only':>10}")
    for category, values in [*sorted(result["categories"].items()), ("TOTAL", result["total"])]:
        print(
            f"{category:<16} {values['files']:>6} {values['physical']:>10} "
            f"{values['nonblank']:>10} {values['code']:>10}"
        )
    if arguments.json:
        arguments.json.parent.mkdir(parents=True, exist_ok=True)
        arguments.json.write_text(json.dumps(result, indent=2) + "\n")
    if result["total"][arguments.metric] < arguments.minimum:
        raise SystemExit(f"FAIL: {arguments.metric} lines are below {arguments.minimum}.")
    if arguments.minimum:
        print(f"PASS: {arguments.metric} lines meet the minimum of {arguments.minimum}.")


if __name__ == "__main__":
    main()
