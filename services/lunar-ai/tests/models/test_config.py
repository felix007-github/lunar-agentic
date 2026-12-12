import pytest

from lunar_ai.integrations.models import load_config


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
