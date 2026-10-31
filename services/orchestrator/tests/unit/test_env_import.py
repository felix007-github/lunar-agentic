import importlib.util
import sys
from pathlib import Path

from dotenv import dotenv_values


def importer():
    path = Path(__file__).parents[2] / "scripts/import-legacy-env.py"
    spec = importlib.util.spec_from_file_location("orchestrator_env_import", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_env_import_is_preview_by_default_and_never_prints_credentials(
    tmp_path, monkeypatch, capsys
):
    module = importer()
    legacy = tmp_path / "ai-service"
    target = tmp_path / "orchestrator"
    legacy.mkdir()
    target.mkdir()
    (legacy / ".env").write_text(
        "AI_PROVIDER=gateway\nAI_GATEWAY_TENANT_KEY=private-test-key\nQDRANT_COLLECTION=legacy-data\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(module, "ROOT", target)
    monkeypatch.setattr(sys, "argv", ["import-legacy-env.py"])
    module.main()
    assert not (target / ".env").exists()
    assert "private-test-key" not in capsys.readouterr().out
    (target / ".env").write_text("PORT=8123\nAI_PROVIDER=none\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["import-legacy-env.py", "--apply"])
    module.main()
    result = dotenv_values(target / ".env")
    assert result["PORT"] == "8123" and result["AI_PROVIDER"] == "none"
    assert result["AI_GATEWAY_TENANT_KEY"] == "private-test-key"
    assert result["QDRANT_COLLECTION"] == "lunar_orchestrator_chunks"
    assert "private-test-key" not in capsys.readouterr().out
