import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from lunar_api import config
from lunar_api.documents.cleanup_files import main as cleanup_files
from tests.database import TestClient
from tests.factories import create_app as platform_app
from tests.factories import documents_app as create_app


@pytest.mark.parametrize(
    "origins",
    [
        "http://127.0.0.1:5100,http://localhost:5100",
        '["http://127.0.0.1:5100","http://localhost:5100"]',
    ],
)
def test_fresh_module_import_and_explicit_document_app_stay_configuration_isolated(
    tmp_path, origins
):
    (tmp_path / ".env").write_text("CORS_ORIGINS=" + origins + "\n", encoding="utf-8")
    script = """
from pathlib import Path
from types import SimpleNamespace
import pydantic_settings
import lunar_gateway
import pytest

def forbidden(*args, **kwargs):
    raise AssertionError('Module import or an explicit directory must not read deployment settings')

pydantic_settings.BaseSettings.__init__ = forbidden
lunar_gateway.load_config = forbidden
from tests.factories import documents_app as create_app
from lunar_api.documents.cleanup_files import main
from lunar_api.documents import cleanup_files
assert not Path('data').exists()
with pytest.raises(TypeError):
    create_app()
assert not Path('data').exists()
app = create_app(data_dir='explicit-documents')
assert app.state.documents.store.data_dir == Path('explicit-documents')
# Maintenance requires the active PostgreSQL backend even if an old SQLite
# database exists beside the document contents.
cleanup_files.config.Settings = lambda: SimpleNamespace(
    database_url=None, paths={'documents': Path('explicit-documents')}
)
with pytest.raises(SystemExit) as error:
    main(['--data-dir', 'explicit-documents'])
assert error.value.code == 2
assert not Path('data').exists()
"""
    script = (
        "import sys; sys.path.insert(0, "
        + repr(str(Path(__file__).resolve().parents[2]))
        + ")\n"
        + script
    )
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script],
        cwd=tmp_path,
        env={**os.environ, "CORS_ORIGINS": origins},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_document_test_factory_requires_explicit_directory_without_deployment_lookup(
    tmp_path, monkeypatch
):
    directory = tmp_path / "unified" / "documents"

    def settings():
        raise AssertionError("Focused document tests must not read deployment settings")

    monkeypatch.setattr(config, "Settings", settings)
    with pytest.raises(TypeError):
        create_app()
    assert not directory.exists()
    app = create_app(directory)
    assert app.state.documents.store.data_dir == directory


def test_document_cleanup_rejects_missing_postgres_configuration(tmp_path, monkeypatch):
    monkeypatch.setattr(
        config,
        "Settings",
        lambda: SimpleNamespace(database_url=None, paths={"documents": tmp_path}),
    )
    with pytest.raises(SystemExit) as error:
        cleanup_files([])
    assert error.value.code == 2
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("serialized", [False, True])
def test_legacy_cors_value_does_not_override_unified_frontend_origin_policy(
    tmp_path, monkeypatch, serialized
):
    old_origins = ["http://127.0.0.1:5000", "http://localhost:5000"]
    value = json.dumps(old_origins) if serialized else ",".join(old_origins)
    deployment = tmp_path / "platform.env"
    deployment.write_text("CORS_ORIGINS=" + value + "\n", encoding="utf-8")

    async def forbidden(*_args, **_kwargs):
        raise AssertionError("CORS preflight and health must not call another service or model")

    monkeypatch.setattr(httpx.AsyncClient, "post", forbidden)
    monkeypatch.setattr(httpx.AsyncClient, "request", forbidden)
    settings = config.Settings(
        data_dir=tmp_path / "isolated-data",
        env_file=deployment,
        environ={},
        frontend_port=5100,
    )
    expected = ["http://127.0.0.1:5100", "http://localhost:5100"]
    assert settings.origins == expected
    assert settings.studio.origins == expected
    with TestClient(platform_app(settings), base_url="http://127.0.0.1:8000") as client:
        assert client.get("/health").status_code == 200
        headers = {
            "Origin": expected[0],
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-chat-turn-id,x-agent-run-id",
        }
        response = client.options("/api/ai-editor/chat", headers=headers)
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == expected[0]
        response = client.options(
            "/api/ai-editor/chat", headers={**headers, "Origin": old_origins[0]}
        )
        assert "access-control-allow-origin" not in response.headers
