"""Registration, authentication and revocable sessions."""

import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from lunar_api.common.auth.passwords import (
    LOGIN_ERROR,
    dummy_password_hash,
    hash_password,
    validate_password,
    verify_password,
)
from lunar_api.common.auth.tokens import session_token_digest
from lunar_api.common.errors import ServiceError
from lunar_api.repositories.auth.repository import AuthRepository
from lunar_api.services.auth.limits import AttemptLimits
from lunar_api.services.auth.users import (
    USERNAME_PATTERN,
    UserAccounts,
    internal_user,
    normalize_username,
    public_user,
    validate_display_name,
    validate_username,
)
from lunar_api.storage.database import PostgresDatabase

SESSION_COOKIE = "lunar_session"


@dataclass(frozen=True)
class AuthSession:
    user: dict
    token: str = field(repr=False)
    expires_at: datetime


class AuthService:
    def __init__(
        self,
        database: PostgresDatabase,
        *,
        session_hours: int = 24,
        cookie_secure: bool = False,
        registration_enabled: bool = True,
        clock=None,
        limits=None,
    ):
        if type(session_hours) is not int or not 1 <= session_hours <= 168:
            raise ValueError("Session lifetime must be 1-168 hours.")
        self.repository = AuthRepository(database)
        self.session_hours = session_hours
        self.cookie_secure = cookie_secure
        self.registration_enabled = registration_enabled
        self._clock = clock or (lambda: datetime.now(UTC))
        self.limits = limits or AttemptLimits()
        self._dummy_hash = dummy_password_hash()
        self._accounts = UserAccounts(self.repository, self._require_session)

    def status(self):
        return {
            "setupRequired": self.repository.count() == 0,
            "registrationEnabled": self.registration_enabled,
        }

    def ensure_local_admin(self):
        """Seed an empty local development workspace, never reset existing users."""
        return self.initialize_first_admin("admin", "Abc123", "管理员")

    def initialize_first_admin(self, username, password, display_name=None):
        """Claim an empty workspace without opening registration or issuing a session."""
        if self.repository.count():
            return None
        username = validate_username(username)
        display_name = validate_display_name(display_name, username)
        encoded = hash_password(validate_password(password))
        with self.repository.transaction() as db:
            if self.repository.count(connection=db):
                return None
            row = self.repository.create_user(
                db,
                uuid4().hex,
                username,
                display_name,
                encoded,
                "admin",
                self.repository.database.schema_prefix,
            )
            return public_user(internal_user(row))

    def authenticate(self, token):
        digest = session_token_digest(token)
        if digest is None:
            return None
        return internal_user(self.repository.session_user(digest, self._clock()))

    def _issue_session(self, db, row, previous_token=None):
        previous = session_token_digest(previous_token)
        if previous is not None:
            self.repository.remove_session(db, previous)
        token = secrets.token_urlsafe(32)
        now = self._clock()
        expires = now + timedelta(hours=self.session_hours)
        self.repository.add_session(db, row["id"], session_token_digest(token), expires, now)
        return AuthSession(internal_user(row), token, expires)

    def register(
        self, username, password, display_name=None, *, client_key="", previous_token=None
    ):
        if not self.registration_enabled:
            raise ServiceError(403, "当前环境已关闭公开注册，请联系管理员开通账号。")
        username = validate_username(username)
        self.limits.consume("register", client_key, username)
        password = validate_password(password)
        display_name = validate_display_name(display_name, username)
        encoded = hash_password(password)
        with self.repository.transaction() as db:
            if self.repository.by_username(username, connection=db) is not None:
                raise ServiceError(409, "该账号已被使用。")
            first = self.repository.count(connection=db) == 0
            identifier = uuid4().hex
            prefix = self.repository.database.schema_prefix if first else "user_" + uuid4().hex[:24]
            row = self.repository.create_user(
                db,
                identifier,
                username,
                display_name,
                encoded,
                "admin" if first else "member",
                prefix,
            )
            return self._issue_session(db, row, previous_token)

    def login(self, username, password, *, client_key="", previous_token=None):
        normalized = normalize_username(username)
        self.limits.consume("login", client_key, normalized or "<invalid>")
        try:
            password = validate_password(password, creating=False)
        except ServiceError:
            raise ServiceError(401, LOGIN_ERROR) from None
        row = (
            self.repository.by_username(normalized)
            if USERNAME_PATTERN.fullmatch(normalized)
            else None
        )
        encoded = row["password_hash"] if row is not None else self._dummy_hash
        valid = verify_password(encoded, password)
        if row is None or not valid or row["disabled"]:
            raise ServiceError(401, LOGIN_ERROR)
        with self.repository.transaction() as db:
            current = self.repository.user(row["id"], connection=db)
            if (
                current is None
                or current["disabled"]
                or current["password_hash"] != row["password_hash"]
            ):
                raise ServiceError(401, LOGIN_ERROR)
            return self._issue_session(db, current, previous_token)

    def logout(self, token):
        digest = session_token_digest(token)
        if digest is not None:
            with self.repository.transaction() as db:
                self.repository.remove_session(db, digest)

    def renew_session(self, actor, *, current_token):
        """Extend a live session's idle deadline while retaining its token."""
        digest = session_token_digest(current_token)
        if digest is None or not actor or not actor.get("id"):
            raise ServiceError(401, "请先登录。")
        with self.repository.transaction() as db:
            now = self._clock()
            expires = now + timedelta(hours=self.session_hours)
            row = self.repository.renew_session(db, digest, actor["id"], now, expires)
            if row is None:
                raise ServiceError(401, "请先登录。")
            return AuthSession(internal_user(row), current_token, expires)

    def _require_session(self, db, actor, current_token):
        digest = session_token_digest(current_token)
        row = (
            self.repository.session_user(digest, self._clock(), connection=db)
            if digest is not None
            else None
        )
        if row is None or actor is None or row["id"] != actor.get("id"):
            raise ServiceError(401, "请先登录。")
        return row

    def users(self, actor, *, current_token):
        return self._accounts.list(actor, current_token=current_token)

    def create_user(
        self, actor, username, password, display_name=None, *, current_token, role="member"
    ):
        return self._accounts.create(
            actor, username, password, display_name, current_token=current_token, role=role
        )

    def update_user(self, actor, identifier, changes, *, current_token):
        return self._accounts.update(actor, identifier, changes, current_token=current_token)

    def change_password(self, actor, current_password, new_password, *, current_token):
        row = self._require_session(None, actor, current_token)
        self.limits.consume("password", row["id"], row["id"])
        try:
            current_password = validate_password(current_password, creating=False)
        except ServiceError:
            raise ServiceError(400, "当前密码不正确。") from None
        if not verify_password(row["password_hash"], current_password):
            raise ServiceError(400, "当前密码不正确。")
        encoded = hash_password(validate_password(new_password))
        digest = session_token_digest(current_token)
        with self.repository.transaction() as db:
            # Revocation and this check share the auth write lock, including the
            # password work above where logout or a role change could have won.
            current = self._require_session(db, actor, current_token)
            if current["password_hash"] != row["password_hash"]:
                raise ServiceError(401, "登录状态已变更，请重新登录。")
            self.repository.change_password(db, row["id"], encoded)
            self.repository.remove_user_sessions(db, row["id"], keep=digest)
