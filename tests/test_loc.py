import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.count_loc import collect_files, count_css, count_python, make_report


def test_python_count_excludes_comments_blank_lines_and_docstrings():
    source = (
        '"""Module description.\nMore documentation.\n"""\n\n'
        "# a comment\nvalue = 1  # inline comment\n"
        'def total():\n    """Function description."""\n    return value\n'
    )
    result = count_python(source)
    assert result["physical"] == 9
    assert result["code"] == 3
    assert result["comment"] == 1
    assert result["docstring"] == 4


def test_docstrings_after_a_definition_on_the_same_line_do_not_hide_code():
    result = count_python('def total(): """Description."""; return 1\n')
    assert result["code"] == 1


def test_strings_with_hashes_are_code_not_comments():
    result = count_python('url = "https://example.invalid/#section"\n')
    assert result["code"] == 1
    assert result["comment"] == 0


def test_syntax_errors_are_reported_instead_of_inflating_counts():
    with pytest.raises(SyntaxError):
        count_python("def invalid(:\n")


def test_css_comments_do_not_contribute_to_code_lines():
    source = "/* Documentation\n * More text\n */\nbody { color: red; } /* note */\n\n"
    assert count_css(source) == {
        "physical": 5,
        "nonblank": 4,
        "code": 1,
        "comment": 3,
        "docstring": 0,
    }


def test_only_first_party_python_and_css_are_counted_without_git(tmp_path):
    for name, data in {
        "src/app.py": "value = 1\n",
        "src/style.css": "body { margin: 0; }\n",
        "tests/test_app.py": "assert 1 == 1\n",
        "scripts/check.py": "pass\n",
        "scripts/other.py": "pass\n",
        "desktop_entry.py": "pass\n",
        "vendor/library.py": "pass\n" * 1000,
        "models/fake.py": "pass\n" * 1000,
        "dist/generated.py": "pass\n" * 1000,
        "docs/notes.md": "hello\n" * 1000,
        "uv.lock": "dependency\n" * 1000,
        "src/__pycache__/cache.py": "pass\n" * 1000,
    }.items():
        destination = tmp_path / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(data)
    report = make_report(tmp_path)
    assert report["total"]["files"] == 6
    assert report["total"]["code"] == 6
    assert report["categories"]["application"]["code"] == 2
    assert report["categories"]["tests"]["code"] == 1
    assert report["categories"]["tooling"]["code"] == 3


def test_symlinked_files_are_not_counted(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    actual = tmp_path / "outside.py"
    actual.write_text("pass\n" * 100)
    try:
        (source / "linked.py").symlink_to(actual)
    except OSError:
        pytest.skip("This platform does not permit test symlinks")
    assert collect_files(tmp_path) == []


def test_cli_minimum_is_enforced_and_json_report_is_reproducible(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    (source / "app.py").write_text("# fixture\n\npass\n")
    script = Path(__file__).resolve().parents[1] / "scripts/count_loc.py"
    report_file = tmp_path / "counts.json"
    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--root",
            str(tmp_path),
            "--minimum",
            "2",
            "--metric",
            "code",
            "--json",
            str(report_file),
        ],
        text=True,
        capture_output=True,
    )
    assert result.returncode != 0
    assert "below 2" in result.stderr
    assert json.loads(report_file.read_text())["total"]["code"] == 1
    passing = subprocess.run(
        [
            sys.executable,
            str(script),
            "--root",
            str(tmp_path),
            "--minimum",
            "3",
            "--metric",
            "physical",
        ],
        capture_output=True,
        text=True,
    )
    assert passing.returncode == 0
    assert "PASS" in passing.stdout
