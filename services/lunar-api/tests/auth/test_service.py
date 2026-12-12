"""Account/session policy against isolated PostgreSQL schemas."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from argon2 import Type, extract_parameters
from tests.database import database_for

from lunar_api.common.auth.passwords import verify_password
from lunar_api.common.errors import ServiceError
from lunar_api.services.auth import service as service_module
from lunar_api.services.auth import users as users_module
from lunar_api.services.auth.limits import AttemptLimits
from lunar_api.services.auth.service import AuthService, public_user
from lunar_api.storage.database import PostgresDatabase

PASSWORD = "Correct horse 123!"
SECOND_PASSWORD = "Another secure phrase 456!"


@pytest.fixture
def service(tmp_path):
    return AuthService(database_for(tmp_path))


def raises_status(status, callback, *args, **kwargs):
    with pytest.raises(ServiceError) as failure:
        callback(*args, **kwargs)
    assert failure.value.status == status
    return failure.value.message


def test_registration_claims_existing_prefix_once_and_keeps_storage_identity_private(service):
    assert service.status() == {"setupRequired": True, "registrationEnabled": True}
    first = service.register(" Admin ", PASSWORD, " 首位管理员 ")
    second = service.register("reader", PASSWORD)
    assert first.user["role"] == "admin"
    assert first.user["documentPermission"] == "edit"
    assert first.user["username"] == "admin"
    assert first.user["displayName"] == "首位管理员"
    assert first.user["storagePrefix"] == service.repository.database.schema_prefix
    assert second.user["role"] == "member"
    assert second.user["documentPermission"] == "read"
    assert second.user["storagePrefix"].startswith("user_")
    assert second.user["storagePrefix"] != first.user["storagePrefix"]
    assert service.authenticate(first.token) == first.user
    assert service.authenticate(second.token) == second.user
    assert "storagePrefix" not in public_user(first.user)
    assert set(public_user(first.user)) == {
        "id",
        "username",
        "displayName",
        "role",
        "documentPermission",
        "active",
        "createdAt",
    }
    assert service.status()["setupRequired"] is False


def test_document_permission_migration_applies_to_existing_accounts_with_sessions(service):
    admin = service.register("admin", PASSWORD)
    member = service.register("member", PASSWORD)
    with service.repository.transaction() as connection:
        connection.execute("ALTER TABLE users DROP COLUMN document_permission")
        connection.execute("DELETE FROM schema_migrations WHERE version=3")

    previous = service.repository.database
    with closing(PostgresDatabase(previous.dsn, previous.schema_prefix)) as database:
        upgraded = AuthService(database)
        assert upgraded.authenticate(admin.token)["documentPermission"] == "edit"
        assert upgraded.authenticate(member.token)["documentPermission"] == "read"


def test_simultaneous_first_registrations_create_exactly_one_original_workspace_owner(service):
    with ThreadPoolExecutor(max_workers=2) as executor:
        sessions = list(
            executor.map(lambda username: service.register(username, PASSWORD), ("first", "second"))
        )
    owners = [value.user for value in sessions if value.user["role"] == "admin"]
    assert len(owners) == 1
    assert owners[0]["storagePrefix"] == service.repository.database.schema_prefix
    assert len({value.user["storagePrefix"] for value in sessions}) == 2


def test_simultaneous_case_equivalent_registration_has_one_winner(service):
    started = Barrier(2)

    def register(username):
        started.wait(timeout=5)
        try:
            return service.register(username, PASSWORD)
        except ServiceError as error:
            return error.status

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(register, ("owner", " OWNER ")))
    assert results.count(409) == 1
    session = next(result for result in results if result != 409)
    assert session.user["role"] == "admin"
    assert session.user["storagePrefix"] == service.repository.database.schema_prefix
    assert service.repository.count() == 1
    assert service.authenticate(session.token) == session.user


def test_passwords_are_argon2id_and_database_stores_only_a_hash_of_session_token(service):
    session = service.register("admin", PASSWORD)
    row = service.repository.by_username("admin")
    assert row["password_hash"] != PASSWORD
    parameters = extract_parameters(row["password_hash"])
    assert (
        parameters.type,
        parameters.time_cost,
        parameters.memory_cost,
        parameters.parallelism,
    ) == (Type.ID, 3, 65536, 1)
    assert verify_password(row["password_hash"], PASSWORD)
    assert not verify_password(row["password_hash"], SECOND_PASSWORD)
    with closing(service.repository.connect()) as connection:
        stored = connection.execute("SELECT token_hash FROM sessions").fetchone()[0]
    assert stored != session.token
    assert len(stored) == 64
    assert session.token not in repr(session)


def test_username_is_case_insensitive_unique_and_extra_registration_is_a_member(service):
    service.register("admin", PASSWORD)
    raises_status(409, service.register, "ADMIN", PASSWORD)
    assert service.login(" ADMIN ", PASSWORD).user["username"] == "admin"


@pytest.mark.parametrize("username", ["ab", "1admin", "space user", "x" * 33, None, []])
def test_invalid_usernames_create_no_account(service, username):
    raises_status(400, service.register, username, PASSWORD)
    assert service.repository.count() == 0


@pytest.mark.parametrize(
    "password", ["short", "x" * 129, "invalid\x00password", 123, "\ud800" * 10]
)
def test_invalid_passwords_create_no_account_without_echoing_input(service, password):
    message = raises_status(400, service.register, "admin", password)
    assert service.repository.count() == 0
    assert message in ("密码需为 6—128 个字符。", "密码包含不支持的字符。")


@pytest.mark.parametrize("display_name", ["", "x" * 81, "bad\nname", "\ud800", 123])
def test_invalid_display_names_are_rejected_before_the_database(service, display_name):
    raises_status(400, service.register, "admin", PASSWORD, display_name)
    assert service.repository.count() == 0


def test_login_failures_are_uniform_and_unknown_accounts_also_verify_a_password_hash(
    service, monkeypatch
):
    service.register("admin", PASSWORD)
    seen = []

    def invalid(encoded, password):
        seen.append(encoded)
        return False

    monkeypatch.setattr(service_module, "verify_password", invalid)
    known = raises_status(401, service.login, "admin", SECOND_PASSWORD)
    unknown = raises_status(401, service.login, "missing", SECOND_PASSWORD)
    assert known == unknown == "账号或密码错误。"
    assert len(seen) == 2
    assert all(extract_parameters(value).type == Type.ID for value in seen)


def test_successful_login_rotates_supplied_session_and_logout_revokes_immediately(service):
    first = service.register("admin", PASSWORD)
    second = service.login("admin", PASSWORD, previous_token=first.token)
    assert second.token != first.token
    assert service.authenticate(first.token) is None
    assert service.authenticate(second.token) == second.user
    service.logout(second.token)
    assert service.authenticate(second.token) is None
    service.logout(second.token)
    assert service.authenticate("malformed-cookie") is None


def test_expired_session_and_disabled_user_cannot_authenticate(tmp_path):
    now = [datetime.now(UTC)]
    service = AuthService(database_for(tmp_path), clock=lambda: now[0])
    admin = service.register("admin", PASSWORD)
    member = service.register("member", PASSWORD)
    service.update_user(admin.user, member.user["id"], {"active": False}, current_token=admin.token)
    assert service.authenticate(member.token) is None
    assert raises_status(401, service.login, "member", PASSWORD) == "账号或密码错误。"
    now[0] = admin.expires_at
    assert service.authenticate(admin.token) is None
    raises_status(401, service.renew_session, admin.user, current_token=admin.token)
    raises_status(401, service.renew_session, member.user, current_token=member.token)


def test_renewal_racing_logout_cannot_restore_the_session(service):
    session = service.register("owner", PASSWORD)
    ready = Barrier(2)

    def renew():
        ready.wait()
        try:
            return service.renew_session(session.user, current_token=session.token)
        except ServiceError as failure:
            assert failure.status == 401
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        renewal = executor.submit(renew)
        ready.wait()
        service.logout(session.token)
        outcome = renewal.result()
    if outcome is not None:
        assert outcome.token == session.token
    assert service.authenticate(session.token) is None
    raises_status(401, service.renew_session, session.user, current_token=session.token)


def test_preexisting_sessions_can_renew_with_the_current_idle_timeout(tmp_path):
    database = database_for(tmp_path)
    now = [datetime.now(UTC)]
    previous = AuthService(database, session_hours=12, clock=lambda: now[0])
    session = previous.register("owner", PASSWORD)
    current = AuthService(database, session_hours=24, clock=lambda: now[0])
    now[0] += timedelta(hours=11)
    renewed = current.renew_session(session.user, current_token=session.token)
    assert renewed.expires_at == now[0] + timedelta(hours=24)
    assert renewed.token == session.token
    now[0] = session.expires_at
    assert current.authenticate(session.token) == session.user


def test_members_cannot_manage_accounts_or_escalate_by_forging_actor_role(service):
    admin = service.register("admin", PASSWORD)
    member = service.register("member", PASSWORD)
    forged = {**member.user, "role": "admin"}
    assert len(service.users(forged, current_token=member.token)) == 2
    raises_status(403, service.create_user, forged, "third", PASSWORD, current_token=member.token)
    raises_status(
        403,
        service.update_user,
        forged,
        admin.user["id"],
        {"active": False},
        current_token=member.token,
    )
    assert len(service.users(admin.user, current_token=admin.token)) == 2


def test_admin_controls_revoke_sessions_and_never_change_private_storage_identity(service):
    admin = service.register("admin", PASSWORD)
    member = service.register("member", PASSWORD)
    original_prefix = member.user["storagePrefix"]
    raises_status(
        400,
        service.update_user,
        admin.user,
        member.user["id"],
        {"storagePrefix": "stolen"},
        current_token=admin.token,
    )
    changed = service.update_user(
        admin.user, member.user["id"], {"active": False}, current_token=admin.token
    )
    assert changed["active"] is False
    assert "storagePrefix" not in changed
    assert service.authenticate(member.token) is None
    service.update_user(
        admin.user,
        member.user["id"],
        {"active": True, "displayName": "Reader"},
        current_token=admin.token,
    )
    restored = service.login("member", PASSWORD)
    assert restored.user["storagePrefix"] == original_prefix
    assert restored.user["displayName"] == "Reader"


def test_last_administrator_and_current_login_cannot_be_disabled(service):
    admin = service.register("admin", PASSWORD)
    raises_status(
        409,
        service.update_user,
        admin.user,
        admin.user["id"],
        {"active": False},
        current_token=admin.token,
    )
    raises_status(
        409,
        service.update_user,
        admin.user,
        admin.user["id"],
        {"role": "member"},
        current_token=admin.token,
    )
    second = service.create_user(
        admin.user, "secondadmin", PASSWORD, role="admin", current_token=admin.token
    )
    assert second["role"] == "admin"
    service.update_user(admin.user, admin.user["id"], {"role": "member"}, current_token=admin.token)
    assert service.authenticate(admin.token) is None


def test_concurrent_administrators_cannot_both_remove_their_admin_role(service):
    first = service.register("firstadmin", PASSWORD)
    service.create_user(
        first.user, "secondadmin", PASSWORD, role="admin", current_token=first.token
    )
    second = service.login("secondadmin", PASSWORD)
    started = Barrier(2)

    def demote(session):
        started.wait(timeout=5)
        try:
            service.update_user(
                session.user, session.user["id"], {"role": "member"}, current_token=session.token
            )
        except ServiceError as error:
            return error.status
        return 200

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(demote, (first, second)))
    assert sorted(outcomes) == [200, 409]
    sessions = [session for session in (first, second) if service.authenticate(session.token)]
    assert len(sessions) == 1
    assert service.authenticate(sessions[0].token)["role"] == "admin"


@pytest.mark.parametrize("operation", ["list", "create", "update", "password", "renew"])
def test_sensitive_operations_require_a_session_belonging_to_the_actor(service, operation):
    admin = service.register("admin", PASSWORD)
    member = service.register("member", PASSWORD)
    callbacks = {
        "list": lambda: service.users(admin.user, current_token=member.token),
        "create": lambda: service.create_user(
            admin.user, "third", PASSWORD, current_token=member.token
        ),
        "update": lambda: service.update_user(
            admin.user, member.user["id"], {"role": "admin"}, current_token=member.token
        ),
        "password": lambda: service.change_password(
            admin.user, PASSWORD, SECOND_PASSWORD, current_token=member.token
        ),
        "renew": lambda: service.renew_session(admin.user, current_token=member.token),
    }
    raises_status(401, callbacks[operation])
    assert service.repository.count() == 2
    assert service.authenticate(member.token)["role"] == "member"
    assert verify_password(service.repository.by_username("admin")["password_hash"], PASSWORD)


def test_create_user_rechecks_the_admin_session_after_password_work(service, monkeypatch):
    admin = service.register("admin", PASSWORD)
    original = users_module.hash_password

    def hash_and_logout(password):
        encoded = original(password)
        service.logout(admin.token)
        return encoded

    with monkeypatch.context() as patch:
        patch.setattr(users_module, "hash_password", hash_and_logout)
        raises_status(
            401, service.create_user, admin.user, "third", PASSWORD, current_token=admin.token
        )
    assert service.repository.count() == 1


def test_admin_password_reset_rechecks_the_session_after_password_work(service, monkeypatch):
    admin = service.register("admin", PASSWORD)
    member = service.register("member", PASSWORD)
    original = users_module.hash_password

    def hash_and_logout(password):
        encoded = original(password)
        service.logout(admin.token)
        return encoded

    monkeypatch.setattr(users_module, "hash_password", hash_and_logout)
    raises_status(
        401,
        service.update_user,
        admin.user,
        member.user["id"],
        {"displayName": "Renamed", "newPassword": SECOND_PASSWORD},
        current_token=admin.token,
    )
    assert service.authenticate(member.token) == member.user
    assert service.login("member", PASSWORD).user == member.user


def test_admin_self_reset_keeps_current_session_while_role_is_unchanged(service):
    first = service.register("admin", PASSWORD)
    second = service.login("admin", PASSWORD)
    updated = service.update_user(
        first.user, first.user["id"], {"newPassword": "Reset1"}, current_token=first.token
    )
    assert updated == public_user(first.user)
    assert service.authenticate(first.token) == first.user
    assert service.authenticate(second.token) is None
    raises_status(401, service.login, "admin", PASSWORD)
    assert service.login("admin", "Reset1").user == first.user


def test_password_change_keeps_current_session_and_revokes_every_other_session(service):
    first = service.register("admin", PASSWORD)
    second = service.login("admin", PASSWORD)
    raises_status(
        400,
        service.change_password,
        first.user,
        "wrong-current",
        SECOND_PASSWORD,
        current_token=first.token,
    )
    service.change_password(first.user, PASSWORD, SECOND_PASSWORD, current_token=first.token)
    assert service.authenticate(first.token) == first.user
    assert service.authenticate(second.token) is None
    raises_status(401, service.login, "admin", PASSWORD)
    assert service.login("admin", SECOND_PASSWORD).user["id"] == first.user["id"]


@pytest.mark.parametrize("revocation", ["logout", "expiry", "role", "disable-restore"])
def test_password_change_rechecks_the_session_after_password_work(service, monkeypatch, revocation):
    admin = service.register("admin", PASSWORD)
    session = service.register("member", PASSWORD)
    now = [datetime.now(UTC)]
    monkeypatch.setattr(service, "_clock", lambda: now[0])
    original = service_module.verify_password

    def verify_and_revoke(encoded, password):
        valid = original(encoded, password)
        if revocation == "logout":
            service.logout(session.token)
        elif revocation == "expiry":
            now[0] = session.expires_at
        elif revocation == "role":
            service.update_user(
                admin.user, session.user["id"], {"role": "admin"}, current_token=admin.token
            )
        else:
            for active in (False, True):
                service.update_user(
                    admin.user, session.user["id"], {"active": active}, current_token=admin.token
                )
        return valid

    with monkeypatch.context() as patch:
        patch.setattr(service_module, "verify_password", verify_and_revoke)
        raises_status(
            401,
            service.change_password,
            session.user,
            PASSWORD,
            SECOND_PASSWORD,
            current_token=session.token,
        )
    assert service.login("member", PASSWORD).user["id"] == session.user["id"]


def test_oldest_session_is_revoked_after_ten_more_logins(service):
    first = service.register("admin", PASSWORD)
    sessions = [service.login("admin", PASSWORD) for _ in range(10)]
    assert service.authenticate(first.token) is None
    assert all(service.authenticate(session.token) == session.user for session in sessions)


def test_login_limits_apply_per_username_and_recover_after_the_window():
    now = [0.0]
    limits = AttemptLimits(clock=lambda: now[0])
    for index in range(10):
        limits.consume("login", f"client-{index}", "same-user")
    raises_status(429, limits.consume, "login", "another-client", "same-user")
    limits.consume("login", "another-client", "different-user")
    now[0] = 301
    limits.consume("login", "another-client", "same-user")
