"""Risk disposition writes serialize and retain the original audit record."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta, timezone
from threading import Barrier

import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.common.pdf_text import pdf_file_version
from lunar_api.repositories.documents.risk_resolutions import (
    ExpiryState,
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


def test_expiry_assignment_and_outcome_serialize_without_rewriting_the_contract(tmp_path):
    store = Store(tmp_path / "documents")
    body = b"<p>This contract expires on 2030-05-31.</p>"
    document = store.save_html_document(
        "contract.html", body, library_metadata={"document_type": "contract"}
    )
    repository = RiskResolutionRepository(store.database)
    key = (document["id"], document["html_version"], "e" * 32)
    due = date(2030, 5, 31)

    def assign(assignee, expected):
        repository.assign_expiry(
            *key,
            assignee_id=assignee,
            assignee_name=assignee.title(),
            expected_assignee_id=expected,
            actor_id="manager",
            due_date=due.isoformat(),
        )

    def resolve(state: ExpiryState, assignee: str):
        repository.resolve_expiry(
            *key,
            state=state,
            expected_assignee_id=assignee,
            actor_id=assignee,
            actor_name=assignee.title(),
            quote="This contract expires on 2030-05-31.",
            document_title="Contract when resolved",
            due_date=due.isoformat(),
        )

    assert repository.expiry_for((key,)) == {}
    with pytest.raises(ServiceError) as unassigned:
        resolve("renewed", "alice")
    assert unassigned.value.status == 409
    assign("alice", None)
    assign("alice", None)
    assert repository.expiry_for((key,)) == {
        key: {"assignee_id": "alice", "assignee_name": "Alice", "state": None}
    }
    assert repository.processed_expiries_for((key[0],)) == []
    assert repository.expiry_reminder_count("alice", due - timedelta(days=1)) == 0
    assert repository.expiry_reminder_count("alice", due) == 1
    assign("bob", "alice")
    assert repository.expiry_reminder_count("alice", due) == 0
    assert repository.expiry_reminder_count("bob", due + timedelta(days=1)) == 1
    with pytest.raises(ServiceError) as stale_assignment:
        assign("carol", "alice")
    assert stale_assignment.value.status == 409
    with pytest.raises(ServiceError) as stale_resolution:
        resolve("terminated", "alice")
    assert stale_resolution.value.status == 409

    competing = Barrier(2)

    def compete(state: ExpiryState):
        competing.wait(timeout=10)
        try:
            resolve(state, "bob")
        except ServiceError as error:
            return state, error.status
        return state, 204

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = dict(workers.map(compete, ("renewed", "terminated")))
    assert sorted(results.values()) == [204, 409]
    winner = next(state for state, status in results.items() if status == 204)
    (history,) = repository.processed_expiries_for((key[0],))
    assert history["state"] == winner
    assert history["assignee_name"] == history["actor_name"] == "Bob"
    assert history["resolved_at"] is not None
    assert history["document_title"] == "Contract when resolved"
    assert history["due_date"] == due.isoformat()
    assert history["quote"] == "This contract expires on 2030-05-31."
    assert repository.expiry_reminder_count("bob", due) == 0
    assert repository.expiry_for((key,))[key]["state"] == winner
    resolve(winner, "bob")
    with pytest.raises(ServiceError) as closed:
        assign("carol", "bob")
    assert closed.value.status == 409
    assert repository.processed_expiries_for((key[0],)) == [history]
    assert repository.processed_for((key[0],)) == []
    assert store.get_html_document(key[0]) == document
    assert store.file_path(document["html_file_id"]).read_bytes() == body

    saved = store.update_html_document(key[0], "<p>Updated.</p>", expected_version=key[1])
    assert repository.expiry_for(((key[0], saved["html_version"], key[2]),)) == {}
    with pytest.raises(ServiceError) as stale:
        resolve(winner, "bob")
    assert stale.value.status == 409
    assert repository.processed_expiries_for((key[0],)) == [history]


def test_expiry_reminders_require_current_published_html_or_pdf_versions(tmp_path):
    store = Store(tmp_path / "documents")
    metadata = {"document_type": "contract"}
    html = store.save_html_document("a.html", b"<p>Original</p>", library_metadata=metadata)
    pdf, _ = store.save_file(
        "b.pdf", "application/pdf", b"%PDF-1.4", retain=True, library_metadata=metadata
    )
    repository = RiskResolutionRepository(store.database)
    due = date(2030, 5, 31)
    html_key = (html["id"], html["html_version"], "a" * 32)
    pdf_key = (pdf["id"], pdf_file_version(pdf["id"]), "b" * 32)

    def assign(key, file_type):
        repository.assign_expiry(
            *key,
            assignee_id="manager",
            assignee_name="Manager",
            expected_assignee_id=None,
            actor_id="editor",
            due_date=due.isoformat(),
            file_type=file_type,
        )

    assign(html_key, "text/html")
    with pytest.raises(ServiceError) as stale_pdf:
        assign((pdf["id"], "pdf:stale", pdf_key[2]), "application/pdf")
    assert stale_pdf.value.status == 409
    assign(pdf_key, "application/pdf")
    assert repository.expiry_reminder_count("manager", due) == 2
    assert repository.expiry_for((pdf_key,)) == {}
    store.update_html_document(html["id"], "<p>New</p>", expected_version=html_key[1])
    assert repository.expiry_reminder_count("manager", due) == 1
    with pytest.raises(ServiceError) as stale_html:
        assign(html_key, "text/html")
    assert stale_html.value.status == 409
    store.delete_library_file(pdf["id"])
    assert repository.expiry_reminder_count("manager", due) == 0
    assert repository.expiry_for((pdf_key,), file_type="application/pdf") == {}
    with pytest.raises(ServiceError) as removed:
        assign(pdf_key, "application/pdf")
    assert removed.value.status == 404
