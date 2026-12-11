import shutil
from pathlib import Path

import pytest

import lunar_ai.integrations.models.fingerprint as fingerprint_module
from lunar_ai.integrations.models import implementation_fingerprint, load_config


def test_config_explicit_relative_inheritance_and_environment_precedence(tmp_path):
    directory = tmp_path / "config"
    directory.mkdir()
    (directory / "base.env").write_text("AI_MODEL=base\nAI_TIMEOUT_MS=1000\n", "utf-8")
    (directory / "local.env").write_text("\ufeffAI_ENV_FILE=base.env\nAI_MODEL=local\n", "utf-8")
    override = tmp_path / "override.env"
    override.write_text("AI_MODEL=override\nAI_TIMEOUT_MS=2000\n", "utf-8")
    assert load_config(directory / "local.env", environ={})["AI_MODEL"] == "local"
    value = load_config(directory / "local.env", environ={"AI_ENV_FILE": str(override)})
    assert value["AI_MODEL"] == "override" and value["AI_TIMEOUT_MS"] == "2000"
    value = load_config(
        directory / "local.env", environ={"AI_ENV_FILE": str(override), "AI_MODEL": "environment"}
    )
    assert value["AI_MODEL"] == "environment"


def test_config_rejects_cycle_and_fifth_file_but_accepts_four(tmp_path):
    for index in range(5):
        (tmp_path / f"{index}.env").write_text(
            f"AI_ENV_FILE={index + 1}.env\n" if index < 4 else "AI_MODEL=fifth\n", "utf-8"
        )
    with pytest.raises(ValueError, match="depth"):
        load_config(tmp_path / "0.env", environ={})
    assert load_config(tmp_path / "1.env", environ={})["AI_MODEL"] == "fifth"
    (tmp_path / "4.env").write_text("AI_ENV_FILE=1.env\n", "utf-8")
    with pytest.raises(ValueError, match="cycle"):
        load_config(tmp_path / "1.env", environ={})


def test_fingerprint_covers_source_and_dependencies_without_path_or_line_endings(
    tmp_path, monkeypatch
):
    original = implementation_fingerprint()
    assert len(original) == 64 and set(original) <= set("0123456789abcdef")
    directory = Path(fingerprint_module.__file__).parent
    for path in directory.glob("*.py"):
        shutil.copyfile(path, tmp_path / path.name)
        destination = tmp_path / path.name
        destination.write_bytes(
            destination.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        )
    monkeypatch.setattr(fingerprint_module, "__file__", str(tmp_path / "fingerprint.py"))
    assert implementation_fingerprint() == original
    (tmp_path / "client.py").write_bytes((tmp_path / "client.py").read_bytes() + b"\n# changed\n")
    assert implementation_fingerprint() != original
    monkeypatch.setattr(fingerprint_module, "version", lambda name: "changed-dependency-version")
    assert implementation_fingerprint() != original
