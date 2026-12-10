"""Recovery identity follows the selected checkpoint engine, not its location."""

from types import SimpleNamespace

import pytest

from lunar_api.search import runtime
from lunar_api.search.services.service import SearchService
from lunar_api.search.storage.checkpoints import PostgresCheckpointTarget


@pytest.fixture
def versions(monkeypatch):
    values = {}
    monkeypatch.setattr(runtime, "version", lambda name: values.get(name, "1.0"))
    return values


@pytest.mark.parametrize(
    ("target", "dependency"),
    [
        (PostgresCheckpointTarget("postgresql://unused.invalid/test"), "psycopg"),
        (PostgresCheckpointTarget("postgresql://unused.invalid/test"), "langgraph-checkpoint-postgres"),
        (None, "langgraph-checkpoint"),
    ],
)
def test_selected_engine_changes_invalidate_saved_runtime(target, dependency, versions):
    before = runtime.implementation_version(checkpoint_target=target)
    versions[dependency] = "2.0"
    assert runtime.implementation_version(checkpoint_target=target) != before


def test_unrelated_dependencies_do_not_invalidate_runtime(versions):
    target = PostgresCheckpointTarget("postgresql://unused.invalid/test")
    before = runtime.implementation_version(checkpoint_target=target)
    versions["unrelated-package"] = "2.0"
    assert runtime.implementation_version(checkpoint_target=target) == before


def test_backend_identity_excludes_credentials_paths_and_schema_names(versions):
    first = PostgresCheckpointTarget("postgresql://one.invalid/first", "first_checkpoints")
    second = PostgresCheckpointTarget("postgresql://two.invalid/second", "second_checkpoints")
    postgres = runtime.implementation_version(checkpoint_target=first)
    assert runtime.implementation_version(checkpoint_target=second) == postgres
    assert postgres != runtime.implementation_version()


def test_search_service_fingerprints_its_actual_checkpoint_target(versions):
    target = PostgresCheckpointTarget("postgresql://unused.invalid/test")
    service = SearchService(
        repository=None,
        provider=None,
        agent=SimpleNamespace(checkpoint_path=target),
        tools_client=None,
        locks=None,
        conversations=None,
        document_reader=None,
        model_capacity=None,
    )
    assert service.local_runtime == runtime.implementation_version(checkpoint_target=target)
    assert service.local_runtime != runtime.implementation_version()
