"""Failure reports retain their outcome without exposing test DB credentials."""

from types import SimpleNamespace
from urllib.parse import quote

import pytest

from tests.conftest import (
    _redact_database_report,
    pytest_collectreport,
    pytest_runtest_makereport,
)


def connection(monkeypatch, password="fake:p@ss/word%"):
    encoded = quote(password, safe="")
    dsn = f"postgresql://test-user:{encoded}@database.test:55432/test_db"
    monkeypatch.setenv("TEST_DATABASE_URL", dsn)
    return password, encoded, dsn


def failed_report(longrepr, sections=()):
    return pytest.TestReport(
        nodeid="tests/test_example.py::test_connection",
        location=("tests/test_example.py", 1, "test_connection"),
        keywords={},
        outcome="failed",
        longrepr=longrepr,
        when="call",
        sections=sections,
    )


def test_runtest_hook_redacts_long_trace_and_captured_output(monkeypatch):
    raw, encoded, dsn = connection(monkeypatch)

    class Trace:
        def __str__(self):
            return f"OperationalError: connection refused\nconninfo = {dsn!r}\npassword={raw}"

    report = failed_report(
        Trace(),
        [("Captured stdout call", f"Connecting to {dsn}"), ("Captured log call", f"raw={raw}")],
    )
    hook = pytest_runtest_makereport(None, None)
    next(hook)
    with pytest.raises(StopIteration):
        hook.send(SimpleNamespace(get_result=lambda: report))

    assert report.failed and report.outcome == "failed"
    assert report.when == "call"
    assert "OperationalError: connection refused" in report.longreprtext
    rendered = report.longreprtext + "\n" + "\n".join(text for _, text in report.sections)
    assert raw not in rendered and encoded not in rendered and dsn not in rendered
    assert "[REDACTED]" in rendered
    assert "database.test:55432/test_db" in rendered
    assert [name for name, _ in report.sections] == ["Captured stdout call", "Captured log call"]


def test_collection_hook_redacts_trace_and_sections_without_swallowing_failure(monkeypatch):
    raw, encoded, dsn = connection(monkeypatch)
    report = pytest.CollectReport(
        nodeid="tests/test_collection.py",
        outcome="failed",
        longrepr=f"ImportError: test dependency failed\nconninfo={dsn}",
        result=[],
        sections=[("Captured stderr collect", f"password={raw}; encoded={encoded}")],
    )
    pytest_collectreport(report)
    assert report.failed and report.outcome == "failed"
    assert "ImportError: test dependency failed" in report.longreprtext
    assert "[REDACTED]" in report.longreprtext
    assert raw not in report.sections[0][1]
    assert encoded not in report.sections[0][1]
    assert encoded not in report.longreprtext


def test_report_redacts_python_repr_escaped_password(monkeypatch):
    raw, encoded, _ = connection(monkeypatch, "fake'password\\with\\slashes")
    report = failed_report(f"OperationalError\nraw={raw!r}\nencoded={encoded}")
    _redact_database_report(report)
    assert report.failed
    assert repr(raw)[1:-1] not in report.longreprtext
    assert encoded not in report.longreprtext
    assert "OperationalError" in report.longreprtext


def test_unaffected_structured_trace_keeps_its_original_representation(monkeypatch):
    connection(monkeypatch)

    class Trace:
        def __str__(self):
            return "AssertionError: expected saved history"

    trace = Trace()
    report = failed_report(trace, [("Captured stdout call", "Normal test output")])
    _redact_database_report(report)
    assert report.longrepr is trace
    assert report.failed
    assert report.sections == [("Captured stdout call", "Normal test output")]


def test_skip_report_keeps_tuple_shape_and_outcome(monkeypatch):
    raw, _, _ = connection(monkeypatch)
    report = pytest.TestReport(
        nodeid="tests/test_example.py::test_skip",
        location=("tests/test_example.py", 1, "test_skip"),
        keywords={},
        outcome="skipped",
        longrepr=("tests/test_example.py", 2, f"Skipped: unavailable {raw}"),
        when="setup",
    )
    _redact_database_report(report)
    assert report.skipped
    assert report.longrepr == ("tests/test_example.py", 2, "Skipped: unavailable [REDACTED]")


def test_no_test_database_url_does_not_rewrite_reports(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    report = failed_report("AssertionError: ordinary failure", [("Captured stdout", "details")])
    _redact_database_report(report)
    assert report.failed
    assert report.longrepr == "AssertionError: ordinary failure"
    assert report.sections == [("Captured stdout", "details")]
