"""Explicit local bootstrap never resets accounts or weakens normal password rules."""

import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest
from tests.database import database_for

from lunar_api.app import bootstrap
from lunar_api.common.auth.passwords import verify_password
from lunar_api.common.errors import ServiceError
from lunar_api.config import Settings
from lunar_api.services.auth.service import AuthService

PASSWORD = "Updated local password 123!"


@pytest.fixture
def service(tmp_path):
    return AuthService(database_for(tmp_path))


def test_empty_local_bootstrap_claims_original_workspace_without_logging_in(service):
    created = service.ensure_local_admin()
    assert created["username"] == "admin"
    assert created["role"] == "admin"
    assert created["documentPermission"] == "edit"
    assert created["active"] is True
    assert "storagePrefix" not in created
    assert "password_hash" not in created
    row = service.repository.by_username("admin")
    assert row["storage_prefix"] == service.repository.database.schema_prefix
    assert row["password_hash"].startswith("$argon2id$")
    assert row["password_hash"] != "Abc123"
    assert verify_password(row["password_hash"], "Abc123")
    with closing(service.repository.connect()) as connection:
        assert connection.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    assert service.login("admin", "Abc123").user["id"] == created["id"]


def test_operator_init_admin_uses_hidden_input_without_resetting_existing_user(
    service, monkeypatch, capsys
):
    database = service.repository.database
    settings = Settings(
        database_url=database.dsn,
        database_schema_prefix=database.schema_prefix,
        env_file=None,
        environ={},
    )
    monkeypatch.setattr(bootstrap, "Settings", lambda: settings)
    monkeypatch.setattr(sys, "argv", ["lunar-api", "--init-admin", "pilot-admin"])
    inputs = iter([PASSWORD, PASSWORD, "Replacement password", "Replacement password"])
    monkeypatch.setattr(bootstrap, "getpass", lambda _: next(inputs))

    bootstrap.main()
    output = capsys.readouterr()
    assert output.out == "Administrator pilot-admin created.\n"
    assert PASSWORD not in output.out + output.err
    original = service.repository.by_username("pilot-admin")
    assert original["role"] == "admin"
    assert original["storage_prefix"] == database.schema_prefix
    with closing(service.repository.connect()) as connection:
        assert connection.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0

    with pytest.raises(SystemExit) as failed:
        bootstrap.main()
    assert failed.value.code == 2
    assert "account table is not empty" in capsys.readouterr().err
    assert service.repository.count() == 1
    assert (
        service.repository.by_username("pilot-admin")["password_hash"] == original["password_hash"]
    )


def test_simultaneous_local_bootstraps_create_one_original_workspace_owner(service):
    other = AuthService(service.repository.database)
    started = Barrier(2)

    def ensure(instance):
        started.wait(timeout=5)
        return instance.ensure_local_admin()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(ensure, (service, other)))
    assert sum(result is not None for result in results) == 1
    assert service.repository.count() == 1
    assert service.login("admin", "Abc123").user["storagePrefix"] == (
        service.repository.database.schema_prefix
    )


def test_local_bootstrap_and_first_registration_keep_one_original_workspace_owner(service):
    started = Barrier(2)

    def ensure():
        started.wait(timeout=5)
        return service.ensure_local_admin()

    def register():
        started.wait(timeout=5)
        return service.register("owner", PASSWORD)

    with ThreadPoolExecutor(max_workers=2) as executor:
        bootstrapping = executor.submit(ensure)
        registering = executor.submit(register)
        created, session = bootstrapping.result(), registering.result()
    with closing(service.repository.connect()) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM users WHERE role='admin' AND disabled=FALSE"
            ).fetchone()[0]
            == 1
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM users WHERE storage_prefix=?",
                (service.repository.database.schema_prefix,),
            ).fetchone()[0]
            == 1
        )
    if created is None:
        assert service.repository.count() == 1
        assert session.user["role"] == "admin"
        assert session.user["storagePrefix"] == service.repository.database.schema_prefix
    else:
        assert service.repository.count() == 2
        assert session.user["role"] == "member"
        assert session.user["storagePrefix"] != service.repository.database.schema_prefix


def test_existing_admin_password_is_not_reset_by_a_later_bootstrap(service):
    service.ensure_local_admin()
    session = service.login("admin", "Abc123")
    service.change_password(session.user, "Abc123", PASSWORD, current_token=session.token)
    assert service.ensure_local_admin() is None
    assert service.repository.count() == 1
    assert service.login("admin", PASSWORD).user["id"] == session.user["id"]
    with pytest.raises(ServiceError) as failure:
        service.login("admin", "Abc123")
    assert failure.value.status == 401


def test_disabled_local_admin_is_not_reenabled_by_a_later_bootstrap(service):
    created = service.ensure_local_admin()
    first = service.login("admin", "Abc123")
    service.create_user(
        first.user, "second-admin", PASSWORD, role="admin", current_token=first.token
    )
    second = service.login("second-admin", PASSWORD)
    service.update_user(second.user, created["id"], {"active": False}, current_token=second.token)
    assert service.ensure_local_admin() is None
    assert service.repository.by_username("admin")["disabled"] is True
    assert service.authenticate(first.token) is None
    assert service.repository.count() == 2
    with pytest.raises(ServiceError) as failure:
        service.login("admin", "Abc123")
    assert failure.value.status == 401


def test_existing_other_account_prevents_local_admin_creation(service):
    original = service.register("owner", PASSWORD)
    assert service.ensure_local_admin() is None
    assert service.repository.by_username("admin") is None
    assert service.repository.count() == 1
    assert service.authenticate(original.token) == original.user


def test_local_admin_password_change_follows_the_standard_length_rule(service):
    service.ensure_local_admin()
    session = service.login("admin", "Abc123")
    with pytest.raises(ServiceError) as password:
        service.change_password(session.user, "Abc123", "Def45", current_token=session.token)
    assert password.value.status == 400
    service.change_password(session.user, "Abc123", "Def456", current_token=session.token)
    assert service.authenticate(session.token) == session.user
    assert service.login("admin", "Def456").user["id"] == session.user["id"]
