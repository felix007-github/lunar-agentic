"""Database adapter contracts, plus isolated real PostgreSQL transactions."""

import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event
from uuid import uuid4

import pytest

from lunar_api.storage.database import PostgresDatabase, _bindings


def test_positional_bindings_preserve_quoted_markers_comments_and_percentages():
    statement = (
        "SELECT 'it''s ? 100%', \"column?%\", ? "
        "-- ignored ? and 50%\n"
        "/* ignored ? and 25% */ WHERE value=?"
    )
    adapted, parameters = _bindings(statement, ("first", "second"))
    assert adapted == (
        "SELECT 'it''s ? 100%%', \"column?%%\", %s "
        "-- ignored ? and 50%%\n"
        "/* ignored ? and 25%% */ WHERE value=%s"
    )
    assert parameters == ("first", "second")


def test_named_bindings_preserve_casts_and_quoted_names():
    statement = "SELECT :value::text, ':value 100%', :other -- :ignored ?\n"
    values = {"value": "? :other %", "other": 2}
    adapted, parameters = _bindings(statement, values)
    assert adapted == "SELECT %(value)s::text, ':value 100%%', %(other)s -- :ignored ?\n"
    assert parameters is values


@pytest.mark.parametrize("parameters", [(), ("one", "two")])
def test_positional_binding_count_must_match(parameters):
    with pytest.raises(ValueError, match="binding count"):
        _bindings("SELECT ?", parameters)


def test_no_parameters_leave_percentages_and_markers_unmodified():
    statement = "SELECT '? 100% :name'"
    assert _bindings(statement, None) == (statement, None)


def test_unterminated_comment_is_rejected():
    with pytest.raises(ValueError, match="Unclosed SQL comment"):
        _bindings("SELECT ? /* open", ("value",))


@pytest.mark.parametrize("prefix", ["", "Upper", "two-words", "a.b", "_first", "1first", "x" * 41])
def test_schema_prefix_rejects_untrusted_identifiers(prefix):
    with pytest.raises(ValueError, match="schema prefix"):
        PostgresDatabase("postgresql://unused@127.0.0.1:1/unused", schema_prefix=prefix)


@pytest.mark.parametrize("dsn", ["", "sqlite:///data.db", "https://database.test/db"])
def test_database_url_requires_a_postgresql_scheme(dsn):
    with pytest.raises(ValueError, match="PostgreSQL"):
        PostgresDatabase(dsn)


def test_database_representation_never_discloses_credentials():
    # A zero-minimum pool makes no connection until a repository asks for one.
    secret = "private-test-password"
    database = PostgresDatabase(f"postgresql://test-user:{secret}@127.0.0.1:1/private-db")
    try:
        representation = repr(database)
        assert secret not in representation
        assert "test-user" not in representation
        assert "private-db" not in representation
        assert "schema_prefix='lunar'" in representation
        with pytest.raises(ValueError, match="Unknown database module"):
            database.schema_name("search; DROP SCHEMA public")
    finally:
        database.close()


@pytest.fixture
def postgres_database():
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("TEST_DATABASE_URL is not configured")
    from psycopg import connect, sql

    prefix = "test_adapter_" + uuid4().hex[:16]
    database = PostgresDatabase(dsn, schema_prefix=prefix)
    try:
        yield database
    finally:
        database.close()
        with connect(dsn, autocommit=True) as connection:
            for module in ("documents", "search", "citations"):
                schema = database.schema_name(module)
                assert schema.startswith(prefix + "_")
                connection.execute(
                    sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
                )


def test_postgres_rows_and_bindings_commit_across_connections(postgres_database):
    with closing(postgres_database.connect("documents")) as connection, connection:
        connection.executescript(
            "CREATE TABLE adapter_values (id INTEGER PRIMARY KEY, label TEXT NOT NULL);"
        )
        connection.execute(
            "INSERT INTO adapter_values VALUES (:id,:label)", {"id": 1, "label": "100% ? :label"}
        )
        connection.executemany(
            "INSERT INTO adapter_values VALUES (?,?)", [(2, "second"), (3, "third")]
        )
    with closing(postgres_database.connect("documents", mapping_rows=True)) as connection:
        row = connection.execute("SELECT id,label FROM adapter_values WHERE id=?", (1,)).fetchone()
        assert row[0] == row["id"] == 1
        assert row[1] == row["label"] == "100% ? :label"
        assert dict(row) == {"id": 1, "label": "100% ? :label"}
    with closing(postgres_database.connect("documents")) as connection:
        assert connection.execute("SELECT id FROM adapter_values ORDER BY id").fetchall() == [
            (1,),
            (2,),
            (3,),
        ]


def test_qualified_reads_keep_schema_and_transaction_state_isolated(postgres_database):
    from psycopg import errors, sql

    for module, value in (("documents", "published"), ("search", "private")):
        with closing(postgres_database.connect(module)) as connection, connection:
            connection.execute("CREATE TABLE adapter_values (label TEXT)")
            connection.execute("INSERT INTO adapter_values VALUES (?)", (value,))

    table = sql.Identifier(postgres_database.schema_name("documents"), "adapter_values")
    with pytest.raises(errors.UndefinedColumn):
        postgres_database.read_rows(sql.SQL("SELECT missing FROM {}").format(table), ())
    rows = postgres_database.read_rows(
        sql.SQL("SELECT label FROM {} WHERE label=%s").format(table),
        ("published",),
        mapping_rows=True,
    )
    assert rows == [{"label": "published"}]
    assert postgres_database.read_rows(sql.SQL("SELECT label FROM {}").format(table), ()) == [
        ("published",)
    ]

    with closing(postgres_database.connect("search")) as connection:
        connection.execute("INSERT INTO adapter_values VALUES ('temporary')")
        connection.rollback()
        assert connection.execute("SELECT label FROM adapter_values").fetchall() == [("private",)]


def test_postgres_exception_rolls_back_ddl_and_data_together(postgres_database):
    with closing(postgres_database.connect("search")) as connection, connection:
        connection.execute("CREATE TABLE adapter_original (id INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO adapter_original VALUES (?)", (1,))
    with pytest.raises(RuntimeError, match="abort transaction"):
        with closing(postgres_database.connect("search")) as connection, connection:
            connection.execute("DELETE FROM adapter_original")
            connection.executescript("CREATE TABLE adapter_rolled_back (id INTEGER);")
            raise RuntimeError("abort transaction")
    with closing(postgres_database.connect("search")) as connection:
        assert connection.execute("SELECT id FROM adapter_original").fetchall() == [(1,)]
        table = postgres_database.schema_name("search") + ".adapter_rolled_back"
        assert connection.execute("SELECT to_regclass(?)", (table,)).fetchone() == (None,)


def test_postgres_cross_module_changes_share_one_rollback(postgres_database):
    for module in ("search", "citations"):
        with closing(postgres_database.connect(module)) as connection, connection:
            connection.execute("CREATE TABLE adapter_atomic (id INTEGER PRIMARY KEY)")
    citation_table = postgres_database.schema_name("citations") + ".adapter_atomic"
    with pytest.raises(RuntimeError, match="both modules"):
        with closing(postgres_database.connect("search")) as connection, connection:
            connection.begin_write()
            connection.execute("INSERT INTO adapter_atomic VALUES (?)", (1,))
            connection.execute(f"INSERT INTO {citation_table} VALUES (?)", (1,))
            raise RuntimeError("both modules")
    for module in ("search", "citations"):
        with closing(postgres_database.connect(module)) as connection:
            assert connection.execute("SELECT COUNT(*) FROM adapter_atomic").fetchone() == (0,)


def test_postgres_search_and_citation_writes_use_the_same_lock(postgres_database):
    started, acquired = Event(), Event()
    with (
        closing(postgres_database.connect("search")) as first,
        closing(postgres_database.connect("citations")) as second,
    ):
        first.begin_write()
        second_pid = second.execute("SELECT pg_backend_pid()").fetchone()[0]

        def reserve_second():
            started.set()
            try:
                second.begin_write()
                acquired.set()
                second.commit()
            finally:
                second.rollback()

        with ThreadPoolExecutor(max_workers=1) as workers:
            pending = workers.submit(reserve_second)
            try:
                assert started.wait(timeout=5)
                deadline = time.monotonic() + 5
                blocked = False
                while time.monotonic() < deadline:
                    first.execute("SELECT pg_stat_clear_snapshot()")
                    state = first.execute(
                        "SELECT wait_event_type,wait_event FROM pg_stat_activity WHERE pid=?",
                        (second_pid,),
                    ).fetchone()
                    if state == ("Lock", "advisory"):
                        blocked = True
                        break
                    time.sleep(0.01)
                assert blocked, "The second module must wait on the first transaction's lock"
                assert not acquired.is_set()
            finally:
                first.commit()
            pending.result(timeout=5)
            assert acquired.is_set()
