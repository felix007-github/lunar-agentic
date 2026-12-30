"""Account profiles and administrator operations in the auth database."""

import re
from collections.abc import Callable, Mapping
from datetime import UTC
from uuid import uuid4

from lunar_api.common.auth.passwords import hash_password, validate_password
from lunar_api.common.auth.tokens import session_token_digest
from lunar_api.common.errors import ServiceError
from lunar_api.repositories.auth.repository import AuthRepository
from lunar_api.storage.risk_reminders import publish_reminder_change

USERNAME_PATTERN = re.compile(r"[a-z][a-z0-9._-]{2,31}\Z")
_PUBLIC_FIELDS = (
    "id",
    "username",
    "displayName",
    "role",
    "documentPermission",
    "active",
    "createdAt",
)


def can_edit_documents(user: Mapping[str, object] | None) -> bool:
    return user is not None and (
        user.get("role") == "admin" or user.get("documentPermission") == "edit"
    )


def public_user(user):
    return {key: user[key] for key in _PUBLIC_FIELDS}


def internal_user(row):
    if row is None:
        return None
    return {
        "id": row["id"],
        "username": row["username"],
        "displayName": row["display_name"],
        "role": row["role"],
        "documentPermission": "edit" if row["role"] == "admin" else row["document_permission"],
        "active": not row["disabled"],
        "createdAt": row["created_at"].astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "storagePrefix": row["storage_prefix"],
    }


def normalize_username(value):
    return value.strip().lower() if isinstance(value, str) else ""


def validate_username(value):
    value = normalize_username(value)
    if not USERNAME_PATTERN.fullmatch(value):
        raise ServiceError(400, "账号需为 3—32 位，以英文字母开头，可含字母、数字及 ._-。")
    return value


def validate_display_name(value, fallback):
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


class UserAccounts:
    def __init__(self, repository: AuthRepository, require_session: Callable[..., dict]):
        self.repository = repository
        self._require_session = require_session

    def _require_admin(self, db, actor, current_token):
        row = self._require_session(db, actor, current_token)
        if row["role"] != "admin":
            raise ServiceError(403, "仅管理员可以管理用户。")

    def list(self, actor, *, current_token):
        with self.repository.transaction() as db:
            self._require_session(db, actor, current_token)
            return [public_user(internal_user(row)) for row in self.repository.users(db)]

    def create(self, actor, username, password, display_name=None, *, current_token, role="member"):
        username = validate_username(username)
        display_name = validate_display_name(display_name, username)
        role = _role(role)
        # Re-check privileges under the write lock after expensive password work.
        self._require_admin(None, actor, current_token)
        encoded = hash_password(validate_password(password))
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
            return public_user(internal_user(row))

    def update(self, actor, identifier, changes, *, current_token):
        if not changes or set(changes) - {
            "active",
            "role",
            "displayName",
            "documentPermission",
            "newPassword",
        }:
            raise ServiceError(400, "请提交有效的用户设置。")
        if "active" in changes and type(changes["active"]) is not bool:
            raise ServiceError(400, "用户状态必须是布尔值。")
        encoded = None
        if "newPassword" in changes:
            self._require_admin(None, actor, current_token)
            encoded = hash_password(validate_password(changes["newPassword"]))
        with self.repository.transaction() as db:
            self._require_admin(db, actor, current_token)
            row = self.repository.user(identifier, connection=db)
            if row is None:
                raise ServiceError(404, "用户不存在。")
            active = changes.get("active", not row["disabled"])
            role = _role(changes.get("role", row["role"]))
            display_name = validate_display_name(changes.get("displayName"), row["display_name"])
            document_permission = row["document_permission"]
            if "documentPermission" in changes:
                if role == "admin":
                    raise ServiceError(400, "管理员始终拥有文档编辑权限。")
                document_permission = changes["documentPermission"]
                if not isinstance(document_permission, str) or document_permission not in (
                    "read",
                    "edit",
                ):
                    raise ServiceError(400, "请选择有效的文档权限。")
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
                db,
                identifier,
                display_name=display_name,
                role=role,
                disabled=not active,
                document_permission=document_permission,
                password_hash=encoded,
            )
            if not active or role != row["role"]:
                self.repository.remove_user_sessions(db, identifier)
            elif encoded is not None:
                keep = session_token_digest(current_token) if identifier == actor["id"] else None
                self.repository.remove_user_sessions(db, identifier, keep=keep)
            if any(row[key] != updated[key] for key in ("disabled", "role", "document_permission")):
                publish_reminder_change(db, db.database.schema_prefix, "access")
            return public_user(internal_user(updated))
