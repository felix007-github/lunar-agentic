"""PostgreSQL ownership for account and opaque-session records."""

from contextlib import closing, contextmanager

from lunar_api.storage.database import PostgresDatabase
from lunar_api.storage.migrations import apply_migrations, register

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','member')),
    disabled BOOLEAN NOT NULL DEFAULT FALSE,
    storage_prefix TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS sessions_expiration ON sessions(expires_at);
"""

register("auth", 1, _SCHEMA)
register(
    "auth",
    3,
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS document_permission TEXT NOT NULL DEFAULT 'read' "
    "CHECK (document_permission IN ('read','edit'));",
)


class AuthRepository:
    def __init__(self, database: PostgresDatabase):
        self.database = database
        apply_migrations(database, "auth")

    def connect(self):
        return self.database.connect("auth", mapping_rows=True)

    @contextmanager
    def transaction(self):
        with closing(self.connect()) as connection, connection:
            connection.begin_write()
            yield connection

    def user(self, identifier, *, connection=None):
        if connection is not None:
            return connection.execute("SELECT * FROM users WHERE id=?", (identifier,)).fetchone()
        with closing(self.connect()) as db:
            return self.user(identifier, connection=db)

    def by_username(self, username, *, connection=None):
        if connection is not None:
            return connection.execute(
                "SELECT * FROM users WHERE username=?", (username,)
            ).fetchone()
        with closing(self.connect()) as db:
            return self.by_username(username, connection=db)

    def count(self, *, connection=None):
        if connection is not None:
            return connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        with closing(self.connect()) as db:
            return self.count(connection=db)

    def create_user(
        self, db, identifier, username, display_name, password_hash, role, storage_prefix
    ):
        return db.execute(
            "INSERT INTO users (id,username,display_name,password_hash,role,storage_prefix) "
            "VALUES (?,?,?,?,?,?) RETURNING *",
            (identifier, username, display_name, password_hash, role, storage_prefix),
        ).fetchone()

    def users(self, db):
        return db.execute("SELECT * FROM users ORDER BY created_at,id").fetchall()

    def active_admins(self, db):
        return db.execute(
            "SELECT COUNT(*) FROM users WHERE role='admin' AND disabled=FALSE"
        ).fetchone()[0]

    def update_user(
        self,
        db,
        identifier,
        *,
        display_name,
        role,
        disabled,
        document_permission,
        password_hash=None,
    ):
        return db.execute(
            "UPDATE users SET display_name=?,role=?,disabled=?,document_permission=?,"
            "password_hash=COALESCE(?,password_hash),updated_at=CURRENT_TIMESTAMP "
            "WHERE id=? RETURNING *",
            (display_name, role, disabled, document_permission, password_hash, identifier),
        ).fetchone()

    def change_password(self, db, identifier, encoded):
        db.execute(
            "UPDATE users SET password_hash=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (encoded, identifier),
        )

    def add_session(self, db, user_id, token_hash, expires_at, now):
        db.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
        db.execute(
            "INSERT INTO sessions (token_hash,user_id,expires_at) VALUES (?,?,?)",
            (token_hash, user_id, expires_at),
        )
        db.execute(
            "DELETE FROM sessions WHERE user_id=? AND token_hash IN "
            "(SELECT token_hash FROM sessions WHERE user_id=? "
            "ORDER BY created_at DESC,token_hash OFFSET 10)",
            (user_id, user_id),
        )

    def remove_session(self, db, token_hash):
        db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    def renew_session(self, db, token_hash, user_id, now, expires_at):
        return db.execute(
            "UPDATE sessions AS s SET expires_at=? FROM users "
            "WHERE s.token_hash=? AND s.user_id=? AND s.expires_at>? "
            "AND users.id=s.user_id AND users.disabled=FALSE RETURNING users.*",
            (expires_at, token_hash, user_id, now),
        ).fetchone()

    def remove_user_sessions(self, db, identifier, *, keep=None):
        if keep is None:
            db.execute("DELETE FROM sessions WHERE user_id=?", (identifier,))
        else:
            db.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (identifier, keep))

    def session_user(self, token_hash, now, *, connection=None):
        if connection is not None:
            return connection.execute(
                "SELECT users.* FROM sessions JOIN users ON users.id=sessions.user_id "
                "WHERE sessions.token_hash=? AND sessions.expires_at>? AND users.disabled=FALSE",
                (token_hash, now),
            ).fetchone()
        with closing(self.connect()) as db:
            return self.session_user(token_hash, now, connection=db)
