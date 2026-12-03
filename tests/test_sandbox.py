import hashlib
import json
from pathlib import Path

import pytest

from sandbox import run_model
from sandbox.verify_bundle import verify


def test_runtime_defaults_are_cpu_only_and_loopback(monkeypatch):
    monkeypatch.setattr(run_model, "preflight", lambda **_: (Path("server"), Path("model.gguf")))
    command = run_model.server_command(port=8999, threads=100)
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert command[command.index("--ctx-size") + 1] == "2048"
    assert command[command.index("--n-gpu-layers") + 1] == "0"
    assert command[command.index("--parallel") + 1] == "1"
    assert command[command.index("--threads") + 1] == "4"
    assert "--no-webui" in command


def test_bundle_checksums_and_corruption(tmp_path):
    data = b"an offline fixture"
    (tmp_path / "fixture.txt").write_bytes(data)
    manifest = {
        "files": {
            "fixture.txt": {
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "mode": 0o644,
            }
        }
    }
    (tmp_path / "BUNDLE_MANIFEST.json").write_text(json.dumps(manifest))
    assert verify(tmp_path) == 1
    (tmp_path / "fixture.txt").write_bytes(b"x" * len(data))
    with pytest.raises(ValueError, match="Checksum mismatch"):
        verify(tmp_path)


def test_bundle_manifest_rejects_traversal(tmp_path):
    (tmp_path / "BUNDLE_MANIFEST.json").write_text(json.dumps({"files": {"../secret": {}}}))
    with pytest.raises(ValueError, match="Unsafe manifest"):
        verify(tmp_path)


def test_preflight_uses_checksums_and_libc(tmp_path, monkeypatch):
    model_data, binary_data = b"GGUF fixture", b"binary fixture"
    model_dir = tmp_path / "models"
    runtime = tmp_path / "vendor/llama.cpp"
    (runtime / "bin").mkdir(parents=True)
    model_dir.mkdir()
    (tmp_path / "sandbox").mkdir()
    model = model_dir / "test.gguf"
    model.write_bytes(model_data)
    executable = runtime / "bin/llama-server"
    executable.write_bytes(binary_data)
    executable.chmod(0o755)
    (tmp_path / "sandbox/assets.json").write_text(
        json.dumps(
            {
                "model": {
                    "name": "test.gguf",
                    "sha256": hashlib.sha256(model_data).hexdigest(),
                }
            }
        )
    )
    (runtime / "build-info.json").write_text(
        json.dumps(
            {
                "libc": ["glibc", "2.35"],
                "sha256": hashlib.sha256(binary_data).hexdigest(),
            }
        )
    )
    monkeypatch.setattr(run_model.platform, "system", lambda: "Linux")
    monkeypatch.setattr(run_model.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(run_model.platform, "libc_ver", lambda: ("glibc", "2.35"))
    assert run_model.preflight(tmp_path) == (executable, model)
    model.write_bytes(b"bad model")
    with pytest.raises(RuntimeError, match="Checksum mismatch"):
        run_model.preflight(tmp_path)
    monkeypatch.setattr(run_model.platform, "libc_ver", lambda: ("glibc", "2.31"))
    with pytest.raises(RuntimeError, match="glibc >="):
        run_model.preflight(tmp_path)


def test_missing_payload_has_actionable_error(tmp_path, monkeypatch):
    (tmp_path / "sandbox").mkdir()
    (tmp_path / "sandbox/assets.json").write_text(json.dumps({"model": {"name": "absent.gguf"}}))
    monkeypatch.setattr(run_model.platform, "system", lambda: "Linux")
    monkeypatch.setattr(run_model.platform, "machine", lambda: "x86_64")
    with pytest.raises(RuntimeError, match="complete sandbox ZIP"):
        run_model.preflight(tmp_path)
