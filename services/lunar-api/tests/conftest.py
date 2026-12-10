"""Tests select their database explicitly, never a developer's deployment URL."""

import asyncio
import os
import unittest
from urllib.parse import quote, unquote, urlsplit

import pytest


@pytest.fixture(autouse=True)
def isolate_deployment_database(monkeypatch):
    # Real PostgreSQL contracts use TEST_DATABASE_URL and private random schemas.
    # Plain unit tests must not pick up DATABASE_URL from a developer's .env file.
    monkeypatch.setenv("DATABASE_URL", "")

    def setup_runner(self):
        self._asyncioRunner = asyncio.Runner(loop_factory=asyncio.SelectorEventLoop)

    monkeypatch.setattr(unittest.IsolatedAsyncioTestCase, "_setupAsyncioRunner", setup_runner)
    yield
    from tests.database import close_databases

    close_databases()


@pytest.fixture
def anyio_backend():
    return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}


def _database_passwords():
    dsn = os.environ.get("TEST_DATABASE_URL", "")
    if not dsn:
        return ()
    try:
        password = urlsplit(dsn).password
    except ValueError:
        # A malformed URL must not turn a test failure into a reporting error.
        return (dsn,)
    if not password:
        return ()
    raw = unquote(password)
    values = {password, raw, quote(raw, safe="")}
    # Traceback locals can render a raw password through Python's repr().
    values.update(repr(value)[1:-1] for value in tuple(values))
    return tuple(sorted((value for value in values if value), key=len, reverse=True))


def _redact_database_report(report):
    passwords = _database_passwords()
    if not passwords:
        return

    def redact(text):
        for password in passwords:
            text = text.replace(password, "[REDACTED]")
        return text

    if isinstance(report.longrepr, tuple):
        # Skip reports use (filename, line number, reason); keep that contract.
        report.longrepr = tuple(
            redact(value) if isinstance(value, str) else value for value in report.longrepr
        )
    elif report.longrepr is not None:
        original = str(report.longrepr)
        sanitized = redact(original)
        if sanitized != original:
            report.longrepr = sanitized
    report.sections = [(redact(name), redact(content)) for name, content in report.sections]


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    # Run after inner capture/logging wrappers have finished building the report.
    result = yield
    _redact_database_report(result.get_result())


@pytest.hookimpl(tryfirst=True)
def pytest_collectreport(report):
    _redact_database_report(report)
