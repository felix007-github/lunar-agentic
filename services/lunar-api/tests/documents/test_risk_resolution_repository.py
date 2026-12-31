"""Risk disposition writes serialize and retain the original audit record."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, date, datetime, timedelta, timezone
from threading import Barrier

import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.common.pdf_text import pdf_file_version
from lunar_api.common.risk_evidence import evidence_id
from lunar_api.repositories.documents.risk_events import RISK_EVENTS_SCHEMA
from lunar_api.repositories.documents.risk_resolutions import (
    ExpiryState,
    ResolutionState,
    RiskResolutionRepository,
)
from lunar_api.repositories.documents.risk_scans import RiskScanRepository, ScanTarget
from lunar_api.storage.database import PostgresDatabase
from lunar_api.storage.migrations import apply_migrations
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
    count, events = repository.events(limit=10)
    assert count == 1
    assert events[0]["action"] == events[0]["actor_id"] == winner
    assert events[0]["occurred_at"] == original_record[2]
    assert events[0]["document_title"] == "Contract when reviewed"
    assert "quote" not in events[0]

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
    count, events = repository.events(limit=1)
    assert count == 2 and events[0]["document_version"] == updated["html_version"]
    count, (event,) = repository.events(
        limit=10, local_id="html:" + key[0], version=key[1], evidence_id=key[2]
    )
    assert count == 1 and event["action"] == winner
    assert repository.events(limit=10, local_id="file:" + key[0]) == (0, [])
    assert repository.events(limit=10, version=key[1], evidence_id="b" * 32) == (0, [])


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
    repository.undo(*key, processed_at=first_time, actor_id="manager", actor_name="Manager")
    repository.undo(*key, processed_at=first_time, actor_id="retry")
    total, (undo, review) = repository.events(limit=10)
    assert total == 2
    assert (undo["action"], undo["previous_status"]) == ("undone", "reviewed")
    assert (undo["actor_id"], undo["actor_name"]) == ("manager", "Manager")
    assert undo["occurred_at"] >= review["occurred_at"] == first_time
    assert undo["event_id"] > review["event_id"]
    assert repository.resolved_keys((key,)) == set()
    assert repository.processed_for((key[0],)) == []
    assert store.get_html_document(key[0]) == document
    assert store.file_path(document["html_file_id"]).read_bytes() == body

    repository.resolve(*key, state="false_positive", actor_id="another-reviewer")
    (replacement,) = repository.processed_for((key[0],))
    assert replacement["resolved_at"] != first_time
    with pytest.raises(ServiceError) as stale_request:
        repository.undo(*key, processed_at=first_time, actor_id="manager")
    assert stale_request.value.status == 409
    assert repository.processed_for((key[0],)) == [replacement]

    store.update_html_document(key[0], "<p>Replacement version.</p>", expected_version=key[1])
    with pytest.raises(ServiceError) as stale_contract:
        repository.undo(*key, processed_at=replacement["resolved_at"], actor_id="manager")
    assert stale_contract.value.status == 409
    assert repository.processed_for((key[0],)) == [replacement]
    total, (latest, *older) = repository.events(limit=10)
    assert total == 3 and latest["action"] == "false_positive" and older == [undo, review]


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
            expected_assigned_at=repository.expiry_for([key])[key]["assigned_at"]
            if expected
            else None,
            actor_id="manager",
            actor_name="Manager",
            document_title="Assigned contract",
            due_date=due.isoformat(),
        )

    def resolve(state: ExpiryState, assignee: str):
        repository.resolve_expiry(
            *key,
            state=state,
            expected_assignee_id=assignee,
            expected_assigned_at=repository.expiry_for([key])
            .get(key, {})
            .get("assigned_at", datetime.now(UTC)),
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
    _, (initial,) = repository.events(limit=1)
    assert repository.expiry_for((key,)) == {
        key: {
            "assignee_id": "alice",
            "assignee_name": "Alice",
            "assigned_at": initial["occurred_at"],
            "state": None,
        }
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
    with pytest.raises(ServiceError) as already_handled:
        repository.unassign_expiry(
            *key,
            expected_assignee_id="bob",
            expected_assigned_at=repository.expiry_for([key])[key]["assigned_at"],
            actor_id="manager",
            actor_name="Manager",
            document_title="Contract",
        )
    assert already_handled.value.status == 409
    assert repository.processed_expiries_for((key[0],)) == [history]
    count, (last, changed, assigned) = repository.events(limit=20)
    assert count == 3
    assert assigned["action"] == "assigned" and assigned["previous_assignee_id"] is None
    assert assigned["actor_name"] == "Manager" and assigned["assignee_name"] == "Alice"
    assert changed["action"] == "reassigned" and changed["previous_assignee_name"] == "Alice"
    assert changed["assignee_name"] == "Bob" and changed["previous_assignee_id"] == "alice"
    assert changed["document_title"] == "Assigned contract"
    assert last["action"] == winner and last["occurred_at"] == history["resolved_at"]
    assert last["assignee_name"] == "Bob" and last["actor_name"] == "Bob"
    with closing(store.database.connect("documents")) as db:
        stored = db.execute("SELECT assigned_at FROM risk_html_expiries").fetchone()
        assert changed["occurred_at"] == stored[0]
    assert repository.processed_for((key[0],)) == []
    assert store.get_html_document(key[0]) == document
    assert store.file_path(document["html_file_id"]).read_bytes() == body

    saved = store.update_html_document(key[0], "<p>Updated.</p>", expected_version=key[1])
    assert repository.expiry_for(((key[0], saved["html_version"], key[2]),)) == {}
    with pytest.raises(ServiceError) as stale:
        resolve(winner, "bob")
    assert stale.value.status == 409
    assert repository.processed_expiries_for((key[0],)) == [history]


def test_unassign_checks_the_exact_assignment_and_commits_history_atomically(tmp_path, monkeypatch):
    from lunar_api.repositories.documents import risk_resolutions

    store = Store(tmp_path / "documents")
    document = store.save_html_document(
        "contract.html", b"<p>Original</p>", library_metadata={"document_type": "contract"}
    )
    repository = RiskResolutionRepository(store.database)
    key = (document["id"], document["html_version"], "a" * 32)
    due = date(2030, 5, 31)

    def assign():
        repository.assign_expiry(
            *key,
            assignee_id="alice",
            assignee_name="Alice",
            expected_assignee_id=None,
            actor_id="editor",
            due_date=due.isoformat(),
        )
        return repository.expiry_for([key])[key]["assigned_at"]

    def cancel(assigned_at, expected="alice"):
        repository.unassign_expiry(
            *key,
            expected_assignee_id=expected,
            expected_assigned_at=assigned_at,
            actor_id="manager",
            actor_name="Manager",
            document_title="Contract",
        )

    def fail(*args, **kwargs):
        raise RuntimeError("simulated audit write failure")

    first = assign().astimezone(timezone(timedelta(hours=8)))
    with monkeypatch.context() as patch:
        patch.setattr(risk_resolutions, "append_event", fail)
        with pytest.raises(RuntimeError, match="audit write failure"):
            cancel(first)
    with pytest.raises(ServiceError) as wrong_person:
        cancel(first, "bob")
    assert wrong_person.value.status == 409
    assert repository.expiry_reminder_count("alice", due) == 1
    cancel(first)
    with pytest.raises(ServiceError) as replay:
        cancel(first)
    assert replay.value.status == 409
    assert repository.expiry_for([key]) == {}
    assert repository.expiry_reminder_count("alice", due) == 0
    assert repository.pending_expiry_assignees() == []
    assert repository.processed_expiries_for([key[0]]) == []
    total, (cancelled, assigned) = repository.events(limit=10)
    assert total == 2 and cancelled["action"] == "unassigned"
    assert cancelled["occurred_at"] >= assigned["occurred_at"] == first
    assert (cancelled["actor_id"], cancelled["actor_name"]) == ("manager", "Manager")
    assert cancelled["previous_assignee_id"] == "alice"
    assert cancelled["previous_assignee_name"] == "Alice"
    assert cancelled["assignee_id"] is None and cancelled["assignee_name"] is None
    assert store.get_html_document(key[0]) == document

    second = assign()
    with pytest.raises(ServiceError) as stale_assignment:
        cancel(first)
    assert stale_assignment.value.status == 409
    store.update_html_document(key[0], "<p>New</p>", expected_version=key[1])
    with pytest.raises(ServiceError) as stale_contract:
        cancel(second)
    assert stale_contract.value.status == 409
    assert repository.expiry_for([key])[key]["assigned_at"] == second
    assert repository.events(limit=10)[0] == 3


def test_pdf_unassign_and_reassign_serialize_across_history_upgrade(tmp_path):
    store = Store(tmp_path / "documents")
    pdf, _ = store.save_file(
        "contract.pdf",
        "application/pdf",
        b"%PDF-1.4",
        retain=True,
        library_metadata={"document_type": "contract"},
    )
    repository = RiskResolutionRepository(store.database)
    key = (pdf["id"], pdf_file_version(pdf["id"]), "b" * 32)

    def assign(assignee, expected):
        repository.assign_expiry(
            *key,
            file_type="application/pdf",
            assignee_id=assignee,
            assignee_name=assignee.title(),
            expected_assignee_id=expected,
            expected_assigned_at=assigned_at if expected else None,
            actor_id="editor",
            due_date="2030-05-31",
        )

    # Simulate a v17 deployment with an existing event before running the upgrade.
    with closing(store.database.connect("documents")) as db, db:
        db.execute("DROP TABLE risk_events")
        db.execute("DELETE FROM schema_migrations WHERE version=18")
        db.executescript(RISK_EVENTS_SCHEMA)
    assign("alice", None)
    before = repository.events(limit=10)
    with closing(PostgresDatabase(store.database.dsn, store.database.schema_prefix)) as migrated:
        apply_migrations(migrated, "documents")
    assert repository.events(limit=10) == before
    assigned_at = repository.expiry_for([key], file_type="application/pdf")[key]["assigned_at"]
    competing = Barrier(2)

    def compete(action):
        competing.wait(timeout=10)
        try:
            if action == "unassigned":
                repository.unassign_expiry(
                    *key,
                    file_type="application/pdf",
                    expected_assignee_id="alice",
                    expected_assigned_at=assigned_at,
                    actor_id="manager",
                    actor_name="Manager",
                    document_title="contract.pdf",
                )
            else:
                assign("bob", "alice")
        except ServiceError as error:
            return action, error.status
        return action, 204

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = dict(workers.map(compete, ("unassigned", "reassigned")))
    assert sorted(results.values()) == [204, 409]
    total, (winner, initial) = repository.events(limit=10)
    assert total == 2 and initial == before[1][0]
    assert results[winner["action"]] == 204
    assert winner["previous_assignee_name"] == "Alice"
    expected = [] if winner["action"] == "unassigned" else ["bob"]
    assert repository.pending_expiry_assignees() == expected
    assert store.file_path(pdf["id"]).read_bytes() == b"%PDF-1.4"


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
    assert repository.pending_expiry_assignees() == ["manager", "manager"]
    assert repository.pending_expiry_assignees(rules_version=1) == []
    assert repository.events(limit=10)[0] == 2
    assert repository.expiry_for((pdf_key,)) == {}
    store.update_html_document(html["id"], "<p>New</p>", expected_version=html_key[1])
    assert repository.expiry_reminder_count("manager", due) == 1
    assert repository.pending_expiry_assignees() == ["manager"]
    with pytest.raises(ServiceError) as stale_html:
        assign(html_key, "text/html")
    assert stale_html.value.status == 409
    store.delete_library_file(pdf["id"])
    assert repository.expiry_reminder_count("manager", due) == 0
    assert not repository.pending_expiry_assignees()
    assert repository.events(limit=10)[0] == 1
    assert repository.expiry_for((pdf_key,), file_type="application/pdf") == {}
    with pytest.raises(ServiceError) as removed:
        assign(pdf_key, "application/pdf")
    assert removed.value.status == 404
    restored, _ = store.save_file(
        "restored.pdf", "application/pdf", b"%PDF-1.4", retain=True, library_metadata=metadata
    )
    assert restored["id"] == pdf["id"]
    assert repository.events(limit=10, local_id="file:" + restored["id"]) == (0, [])


def test_pending_assignees_filter_by_current_rule_and_evidence_without_an_expiry_window(tmp_path):
    store = Store(tmp_path / "documents")
    metadata = {"document_type": "contract"}
    html = store.save_html_document("a.html", b"<p>Original</p>", library_metadata=metadata)
    pdf, _ = store.save_file(
        "a.pdf", "application/pdf", b"%PDF-1", retain=True, library_metadata=metadata
    )
    repository = RiskResolutionRepository(store.database)
    scans = RiskScanRepository(store.database, rules_version=2)
    finding = {
        "kind": "contract_expiry",
        "blockId": "b001",
        "quote": "Valid until 2080-06-30.",
        "dueDate": "2080-06-30",
    }
    identifier = evidence_id(finding["kind"], finding["blockId"], finding["quote"])
    for target in (
        ScanTarget("text/html", html["id"], html["html_version"]),
        ScanTarget("application/pdf", pdf["id"], pdf["id"]),
    ):
        assert scans.publish(target, readable=True, findings=[finding])
        repository.assign_expiry(
            target.document_id,
            target.version,
            identifier,
            assignee_id="owner",
            assignee_name="Owner",
            expected_assignee_id=None,
            actor_id="editor",
            due_date=finding["dueDate"],
            file_type=target.file_type,
        )
    assert repository.pending_expiry_assignees(rules_version=1) == []
    assert repository.pending_expiry_assignees(rules_version=2) == ["owner", "owner"]
    assert repository.expiry_reminder_count("owner", date.max, rules_version=1) == 0
    assert repository.expiry_reminder_count("owner", date.max, rules_version=2) == 2
    assert scans.publish(
        ScanTarget("text/html", html["id"], html["html_version"]),
        readable=True,
        findings=[{**finding, "quote": "A different clause"}],
    )
    assert repository.pending_expiry_assignees(rules_version=2) == ["owner"]
    assert repository.expiry_reminder_count("owner", date.max, rules_version=2) == 1
    key = (pdf["id"], pdf_file_version(pdf["id"]), identifier)
    repository.resolve_expiry(
        *key,
        file_type="application/pdf",
        state="terminated",
        expected_assignee_id="owner",
        expected_assigned_at=repository.expiry_for([key], file_type="application/pdf")[key][
            "assigned_at"
        ],
        actor_id="manager",
        actor_name="Manager",
        quote=finding["quote"],
        document_title="a.pdf",
        due_date=finding["dueDate"],
    )
    assert repository.pending_expiry_assignees(rules_version=2) == []


def test_event_failure_rolls_back_the_disposition_and_undo(tmp_path, monkeypatch):
    from lunar_api.repositories.documents import risk_resolutions

    store = Store(tmp_path / "documents")
    document = store.save_html_document(
        "a.html", b"<p>Original</p>", library_metadata={"document_type": "contract"}
    )
    repository = RiskResolutionRepository(store.database)
    key = (document["id"], document["html_version"], "b" * 32)
    repository.resolve(*key, actor_id="alice", state="reviewed")
    _, (event,) = repository.events(limit=10)

    def fail(*args, **kwargs):
        raise RuntimeError("simulated audit write failure")

    monkeypatch.setattr(risk_resolutions, "append_event", fail)
    with pytest.raises(RuntimeError, match="audit write failure"):
        repository.undo(*key, processed_at=event["occurred_at"], actor_id="manager")
    assert repository.resolved_keys([key]) == {key}
    with pytest.raises(RuntimeError, match="audit write failure"):
        repository.assign_expiry(
            *key,
            assignee_id="alice",
            assignee_name="Alice",
            expected_assignee_id=None,
            actor_id="manager",
            due_date="2029-11-30",
        )
    assert repository.expiry_for([key]) == {}
    assert repository.events(limit=10) == (1, [event])


def test_migration_backfills_only_known_assignment_and_resolution_facts(tmp_path):
    store = Store(tmp_path / "documents")
    metadata = {"document_type": "contract"}
    html = store.save_html_document("a.html", b"<p>Original</p>", library_metadata=metadata)
    pdf, _ = store.save_file(
        "a.pdf", "application/pdf", b"%PDF-1", retain=True, library_metadata=metadata
    )
    repository = RiskResolutionRepository(store.database)
    key = (pdf["id"], pdf_file_version(pdf["id"]), "b" * 32)
    repository.resolve(
        html["id"], html["html_version"], "a" * 32, actor_id="original", state="false_positive"
    )
    repository.assign_expiry(
        *key,
        file_type="application/pdf",
        assignee_id="owner",
        assignee_name="Owner",
        expected_assignee_id=None,
        actor_id="manager",
        due_date="2032-01-01",
    )
    repository.resolve_expiry(
        *key,
        file_type="application/pdf",
        state="renewed",
        expected_assignee_id="owner",
        expected_assigned_at=repository.expiry_for([key], file_type="application/pdf")[key][
            "assigned_at"
        ],
        actor_id="owner",
        actor_name="Owner",
        quote="Private evidence",
        document_title="a.pdf",
        due_date="2032-01-01",
    )
    with closing(store.database.connect("documents")) as db, db:
        db.execute("DROP TABLE risk_events")
        db.execute("DELETE FROM schema_migrations WHERE version IN (17, 18)")
        assigned_at, resolved_at = db.execute(
            "SELECT assigned_at, resolved_at FROM risk_pdf_expiries"
        ).fetchone()
    with closing(PostgresDatabase(store.database.dsn, store.database.schema_prefix)) as migrated:
        apply_migrations(migrated, "documents")
        with closing(migrated.connect("documents")) as db, db:
            db.executescript(RISK_EVENTS_SCHEMA)
    total, (resolution, assignment, review) = repository.events(limit=10)
    assert total == 3
    assert resolution["action"] == "renewed" and resolution["occurred_at"] == resolved_at
    assert resolution["actor_name"] == "Owner"
    assert assignment["action"] == "assignment_snapshot" and assignment["actor_id"] == "manager"
    assert assignment["previous_assignee_name"] is None and assignment["actor_name"] is None
    assert assignment["occurred_at"] == assigned_at and assignment["assignee_name"] == "Owner"
    assert review["action"] == "false_positive" and review["actor_id"] == "original"
    assert "Private evidence" not in str(resolution)
