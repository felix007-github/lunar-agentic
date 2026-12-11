"""Production startup never silently selects a retained SQLite database."""

import pytest

from lunar_api import app as application
from lunar_api.app import bootstrap
from lunar_api.config import Settings
from tests.applications.documents import create_app as documents_app
from tests.applications.search import create_app as search_app
from tests.applications.studio import create_app as studio_app


def settings(directory, **kwargs):
    return Settings(data_dir=directory, environ={}, env_file=None, **kwargs)


def test_local_admin_bootstrap_is_explicit_and_validated():
    assert Settings(env_file=None, environ={}).auth_local_admin is False
    assert Settings(env_file=None, environ={"AUTH_LOCAL_ADMIN": "true"}).auth_local_admin is True
    assert Settings(env_file=None, environ={"AUTH_LOCAL_ADMIN": "false"}).auth_local_admin is False
    with pytest.raises(ValueError, match="AUTH_LOCAL_ADMIN"):
        Settings(env_file=None, environ={"AUTH_LOCAL_ADMIN": "yes"})


@pytest.mark.parametrize("overrides", [None, {}, {"database": None}])
def test_production_app_requires_postgres_before_creating_resources(tmp_path, overrides):
    configuration = settings(tmp_path / "untouched")
    with pytest.raises(ValueError, match="DATABASE_URL is required"):
        application.create_app(configuration, overrides=overrides)
    assert not configuration.data_dir.exists()


def test_default_production_app_checks_resolved_settings_before_composition(tmp_path, monkeypatch):
    configuration = settings(tmp_path / "untouched")
    monkeypatch.setattr(bootstrap, "Settings", lambda: configuration)
    with pytest.raises(ValueError, match="DATABASE_URL is required"):
        application.create_app()
    assert not configuration.data_dir.exists()


@pytest.mark.parametrize("factory", [documents_app, search_app, studio_app])
def test_focused_factories_require_explicit_test_storage(tmp_path, monkeypatch, factory):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(TypeError):
        factory()
    assert list(tmp_path.iterdir()) == []
