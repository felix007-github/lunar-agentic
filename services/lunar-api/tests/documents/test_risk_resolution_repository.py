"""Risk disposition writes serialize and retain the original audit record."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta, timezone
from threading import Barrier

import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.repositories.documents.risk_resolutions import (
    ResolutionState,
    RiskResolutionRepository,
)
from tests.database import Store


def test_concurrent_resolutions_keep_the_first_state_without_changing_the_contract(tmp_path):
    store = Store(tmp_path / "documents")
    body = b"<p>Payment follows acceptance.</p>"
    document = store.save_html_document(
        "contract.html", body, library_metadata={"document_type": "contract"}
    )
    repository = RiskResolutionRepository(store.database)
    key = (document["id"], document["html_version"], "a" * 32)
    competing = Barrier(2)

    def resolve(state: ResolutionState):
        competing.wait(timeout=10)
        try:
            repository.resolve(
                *key,
                state=state,
                actor_id=state,
                quote="Payment follows acceptance.",
                document_title="Contract when reviewed",
                actor_name=f"Actor {state}",
            )
        except ServiceError as error:
            return state, error.status
        return state, 204

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = dict(workers.map(resolve, ("reviewed", "false_positive")))
    assert sorted(results.values()) == [204, 409]
    winner = next(state for state, status in results.items() if status == 204)

    def audit_record():
        with closing(store.database.connect("documents")) as db:
            return db.execute(
                "SELECT state, actor_id, resolved_at FROM risk_evidence_resolutions"
            ).fetchone()

    original_record = audit_record()
    assert original_record[:2] == (winner, winner)
    assert original_record[2] is not None
    repository.resolve(
        *key,
        state=winner,
        actor_id="retrying-actor",
        quote="Retry must not overwrite the evidence.",
        document_title="Retried title",
        actor_name="Retrying actor",
    )
    assert audit_record() == original_record

    assert repository.resolved_keys((key, (key[0], "new-version", key[2]))) == {key}
    assert store.get_html_document(document["id"]) == document
    assert store.file_path(document["html_file_id"]).read_bytes() == body

    updated = store.update_html_document(
        key[0], "<p>Replacement version.</p>", expected_version=key[1]
    )
    repository.resolve(
        key[0], updated["html_version"], "b" * 32, state="reviewed", actor_id="legacy-actor"
    )
    current, historical = repository.processed_for((key[0], key[0]))
    assert current["html_version"] == updated["html_version"]
    assert current["quote"] is None and current["actor_name"] is None
    assert historical == {
        "document_id": key[0],
        "html_version": key[1],
        "evidence_id": key[2],
        "state": winner,
        "actor_id": winner,
        "resolved_at": original_record[2],
        "quote": "Payment follows acceptance.",
        "document_title": "Contract when reviewed",
        "actor_name": f"Actor {winner}",
    }
    assert repository.processed_for(()) == []
    assert repository.processed_for(("unrelated",)) == []


def test_undo_reopens_only_the_matching_current_resolution_without_changing_the_contract(tmp_path):
    store = Store(tmp_path / "documents")
    body = b"<p>Payment follows acceptance.</p>"
    document = store.save_html_document(
        "contract.html", body, library_metadata={"document_type": "contract"}
    )
    repository = RiskResolutionRepository(store.database)
    key = (document["id"], document["html_version"], "a" * 32)

    repository.resolve(*key, state="reviewed", actor_id="reviewer")
    (first,) = repository.processed_for((key[0],))
    first_time = first["resolved_at"].astimezone(timezone(timedelta(hours=8)))
    repository.undo(*key, processed_at=first_time)
    repository.undo(*key, processed_at=first_time)
    assert repository.resolved_keys((key,)) == set()
    assert repository.processed_for((key[0],)) == []
    assert store.get_html_document(key[0]) == document
    assert store.file_path(document["html_file_id"]).read_bytes() == body

    repository.resolve(*key, state="false_positive", actor_id="another-reviewer")
    (replacement,) = repository.processed_for((key[0],))
    assert replacement["resolved_at"] != first_time
    with pytest.raises(ServiceError) as stale_request:
        repository.undo(*key, processed_at=first_time)
    assert stale_request.value.status == 409
    assert repository.processed_for((key[0],)) == [replacement]

    store.update_html_document(key[0], "<p>Replacement version.</p>", expected_version=key[1])
    with pytest.raises(ServiceError) as stale_contract:
        repository.undo(*key, processed_at=replacement["resolved_at"])
    assert stale_contract.value.status == 409
    assert repository.processed_for((key[0],)) == [replacement]
