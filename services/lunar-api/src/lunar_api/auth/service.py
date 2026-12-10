"""Authentication policy, account administration and private storage identities."""

import hashlib
import re
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from lunar_api.common.errors import ServiceError
from lunar_api.storage.database import PostgresDatabase

from .limits import AttemptLimits
from .passwords import dummy_password_hash, hash_password, verify_password
from .repository import AuthRepository

SESSION_COOKIE = "lunar_session"
_USERNAME = re.compile(r"[a-z][a-z0-9._-]{2,31}\Z")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")
_LOGIN_ERROR = "账号或密码错误。"
_PUBLIC_FIELDS = ("id", "username", "displayName", "role", "active", "createdAt")


def public_user(user):
    return {key: user[key] for key in _PUBLIC_FIELDS}


def _internal_user(row):
    if row is None:
        return None
    return {
        "id": row["id"],
        "username": row["username"],
        "displayName": row["display_name"],
        "role": row["role"],
        "active": not row["disabled"],
        "createdAt": row["created_at"].astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "storagePrefix": row["storage_prefix"],
    }


def _username(value):
    value = value.strip().lower() if isinstance(value, str) else ""
    if not _USERNAME.fullmatch(value):
        raise ServiceError(400, "账号需为 3—32 位，以英文字母开头，可含字母、数字及 ._-。")
    return value


def _password(value, *, creating=True):
    minimum = 10 if creating else 1
    if not isinstance(value, str) or not minimum <= len(value) <= 128 or "\x00" in value:
        raise ServiceError(400, "密码需为 10—128 个字符。" if creating else _LOGIN_ERROR)
    try:
        if len(value.encode("utf-8")) > 512:
            raise ValueError
    except (UnicodeEncodeError, ValueError):
        raise ServiceError(400, "密码包含不支持的字符。") from None
    return value


def _display_name(value, fallback):
    if value is None:
        return fallback
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80:
        raise ServiceError(400, "显示名称需为 1—80 个字符。")
    if any(ord(character) < 32 for character in value):
        raise ServiceError(400, "显示名称包含不支持的字符。")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ServiceError(400, "显示名称包含不支持的字符。") from None
    return value.strip()


def _role(value):
    if value not in ("admin", "member"):
        raise ServiceError(400, "请选择有效的用户角色。")
    return value


def _token_hash(token):
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        return None
    return hashlib.sha256(token.encode("ascii")).hexdigest()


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
        session_hours: int = 12,
        cookie_secure: bool = False,
        clock=None,
        limits=None,
    ):
        if type(session_hours) is not int or not 1 <= session_hours <= 168:
            raise ValueError("Session lifetime must be 1-168 hours.")
        self.repository = AuthRepository(database)
        self.session_hours = session_hours
        self.cookie_secure = cookie_secure
        self._clock = clock or (lambda: datetime.now(UTC))
        self.limits = limits or AttemptLimits()
        self._dummy_hash = dummy_password_hash()

    def status(self):
        return {"setupRequired": self.repository.count() == 0, "registrationEnabled": True}

    def ensure_local_admin(self):
        """Seed an empty local development workspace, never reset existing users."""
        if self.repository.count():
            return None
        # This fixed local seed is the only exception to the public password
        # policy. It does not issue a session or expose a password-reset route.
        encoded = hash_password("Abc123")
        with self.repository.transaction() as db:
            if self.repository.count(connection=db):
                return None
            row = self.repository.create_user(
                db,
                uuid4().hex,
                "admin",
                "管理员",
                encoded,
                "admin",
                self.repository.database.schema_prefix,
            )
            return public_user(_internal_user(row))

    def authenticate(self, token):
        digest = _token_hash(token)
        if digest is None:
            return None
        return _internal_user(self.repository.session_user(digest, self._clock()))

    def _issue_session(self, db, row, previous_token=None):
        previous = _token_hash(previous_token)
        if previous is not None:
            self.repository.remove_session(db, previous)
        token = secrets.token_urlsafe(32)
        now = self._clock()
        expires = now + timedelta(hours=self.session_hours)
        self.repository.add_session(db, row["id"], _token_hash(token), expires, now)
        return AuthSession(_internal_user(row), token, expires)

    def register(
        self, username, password, display_name=None, *, client_key="", previous_token=None
    ):
        username = _username(username)
        self.limits.consume("register", client_key, username)
        password = _password(password)
        display_name = _display_name(display_name, username)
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
        normalized = username.strip().lower() if isinstance(username, str) else ""
        self.limits.consume("login", client_key, normalized or "<invalid>")
        try:
            password = _password(password, creating=False)
        except ServiceError:
            raise ServiceError(401, _LOGIN_ERROR) from None
        row = self.repository.by_username(normalized) if _USERNAME.fullmatch(normalized) else None
        encoded = row["password_hash"] if row is not None else self._dummy_hash
        valid = verify_password(encoded, password)
        if row is None or not valid or row["disabled"]:
            raise ServiceError(401, _LOGIN_ERROR)
        with self.repository.transaction() as db:
            current = self.repository.user(row["id"], connection=db)
            if (
                current is None
                or current["disabled"]
                or current["password_hash"] != row["password_hash"]
            ):
                raise ServiceError(401, _LOGIN_ERROR)
            return self._issue_session(db, current, previous_token)

    def logout(self, token):
        digest = _token_hash(token)
        if digest is not None:
            with self.repository.transaction() as db:
                self.repository.remove_session(db, digest)

    def _require_session(self, db, actor, current_token):
        digest = _token_hash(current_token)
        row = (
            self.repository.session_user(digest, self._clock(), connection=db)
            if digest is not None
            else None
        )
        if row is None or actor is None or row["id"] != actor.get("id"):
            raise ServiceError(401, "请先登录。")
        return row

    def _require_admin(self, db, actor, current_token):
        row = self._require_session(db, actor, current_token)
        if row["role"] != "admin":
            raise ServiceError(403, "仅管理员可以管理用户。")
        return row

    def users(self, actor, *, current_token):
        with self.repository.transaction() as db:
            self._require_admin(db, actor, current_token)
            return [public_user(_internal_user(row)) for row in self.repository.users(db)]

    def create_user(
        self, actor, username, password, display_name=None, *, current_token, role="member"
    ):
        username = _username(username)
        display_name = _display_name(display_name, username)
        role = _role(role)
        # Re-check privileges under the write lock after expensive password work.
        self._require_admin(None, actor, current_token)
        encoded = hash_password(_password(password))
        with self.repository.transaction() as db:
            self._require_admin(db, actor, current_token)
            if self.repository.by_username(username, connection=db) is not None:
                raise ServiceError(409, "该账号已被使用。")
            row = self.repository.create_user(
                db,
                uuid4().hex,
                username,
                display_name,
                encoded,
                role,
                "user_" + uuid4().hex[:24],
            )
            return public_user(_internal_user(row))

    def update_user(self, actor, identifier, changes, *, current_token):
        if not changes or set(changes) - {"active", "role", "displayName"}:
            raise ServiceError(400, "请提交有效的用户设置。")
        if "active" in changes and type(changes["active"]) is not bool:
            raise ServiceError(400, "用户状态必须是布尔值。")
        with self.repository.transaction() as db:
            self._require_admin(db, actor, current_token)
            row = self.repository.user(identifier, connection=db)
            if row is None:
                raise ServiceError(404, "用户不存在。")
            active = changes.get("active", not row["disabled"])
            role = _role(changes.get("role", row["role"]))
            display_name = _display_name(changes.get("displayName"), row["display_name"])
            if not active and row["id"] == actor["id"]:
                raise ServiceError(409, "不能停用当前登录账号。")
            if (
                row["role"] == "admin"
                and not row["disabled"]
                and (not active or role != "admin")
                and self.repository.active_admins(db) <= 1
            ):
                raise ServiceError(409, "至少保留一位启用的管理员。")
            updated = self.repository.update_user(
                db, identifier, display_name=display_name, role=role, disabled=not active
            )
            if not active or role != row["role"]:
                self.repository.remove_user_sessions(db, identifier)
            return public_user(_internal_user(updated))

    def change_password(self, actor, current_password, new_password, *, current_token):
        row = self._require_session(None, actor, current_token)
        self.limits.consume("password", row["id"], row["id"])
        try:
            current_password = _password(current_password, creating=False)
        except ServiceError:
            raise ServiceError(400, "当前密码不正确。") from None
        if not verify_password(row["password_hash"], current_password):
            raise ServiceError(400, "当前密码不正确。")
        encoded = hash_password(_password(new_password))
        digest = _token_hash(current_token)
        with self.repository.transaction() as db:
            # Revocation and this check share the auth write lock, including the
            # password work above where logout or a role change could have won.
            current = self._require_session(db, actor, current_token)
            if current["password_hash"] != row["password_hash"]:
                raise ServiceError(401, "登录状态已变更，请重新登录。")
            self.repository.change_password(db, row["id"], encoded)
            self.repository.remove_user_sessions(db, row["id"], keep=digest)
