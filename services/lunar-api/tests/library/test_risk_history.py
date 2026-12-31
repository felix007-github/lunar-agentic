"""Test event visibility and assignment changes with isolated accounts and contracts."""

from datetime import date, datetime, timedelta

from tests.database import TestClient
from tests.library.test_risk_dashboard import (
    ORIGIN,
    REVIEW,
    ready_dashboard,
    register,
    risk_app,
    text_pdf,
    trace_contract_reads,
    upload,
)


def _user_id(client, headers):
    return client.get("/api/auth/me", headers=headers).json()["user"]["id"]


def _update(client, admin, user_id, **changes):
    result = client.patch(f"/api/auth/users/{user_id}", json=changes, headers=admin)
    assert result.status_code == 200, result.text


def _lookup(item):
    return {field: item[field] for field in ("itemId", "version", "evidenceId")}


def _endpoint(item, action):
    return f"/api/risks/items/{item['itemId']}/evidence/{item['evidenceId']}/{action}"


def _events(client, headers, **params):
    response = client.get("/api/risks/events", params=params, headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    return response.json()


def _assignment_snapshot(item):
    return {
        "version": item["version"],
        "expectedAssigneeId": item["assigneeId"],
        "expectedAssignedAt": item["assignedAt"],
    }


def test_reassignment_back_to_original_user_rejects_actions_from_the_first_assignment(tmp_path):
    with TestClient(risk_app(tmp_path), base_url="http://127.0.0.1:8000") as client:
        admin = register(client, "admin")
        editor = register(client, "editor")
        admin_id, editor_id = _user_id(client, admin), _user_id(client, editor)
        _update(client, admin, editor_id, documentPermission="edit")
        upload(client, admin, "contract.html", b"<p>This agreement expires on 2027-03-01.</p>")

        def assign_to(assignee_id):
            (item,) = ready_dashboard(client, admin).json()["items"]
            body = {**_assignment_snapshot(item), "assigneeId": assignee_id}
            assert (
                client.post(_endpoint(item, "assign"), headers=admin, json=body).status_code == 204
            )
            return item

        assign_to(editor_id)
        original = assign_to(admin_id)
        assign_to(editor_id)
        (latest,) = ready_dashboard(client, editor).json()["items"]
        assert latest["assignedAt"] != original["assignedAt"]
        assert latest["assigneeId"] == original["assigneeId"] == editor_id
        for action, changes in (
            ("assign", {"assigneeId": admin_id}),
            ("resolve", {"status": "renewed"}),
            ("unassign", {}),
        ):
            stale = {**_assignment_snapshot(original), **changes}
            response = client.post(_endpoint(original, action), headers=editor, json=stale)
            assert response.status_code == 409
        assert _events(client, admin)["total"] == 3
        assert ready_dashboard(client, editor).json()["items"] == [latest]


def test_unassign_checks_actor_evidence_and_assignment_and_clears_reminders(tmp_path):
    with TestClient(risk_app(tmp_path), base_url="http://127.0.0.1:8000") as client:
        admin = register(client, "admin")
        editor = register(client, "editor")
        colleague = register(client, "colleague")
        reader = register(client, "reader")
        editor_id, colleague_id = _user_id(client, editor), _user_id(client, colleague)
        for identifier in (editor_id, colleague_id):
            _update(client, admin, identifier, documentPermission="edit")
        contract = upload(
            client,
            colleague,
            "expiry.pdf",
            text_pdf(f"This agreement expires on {date.today().isoformat()}."),
            mime="application/pdf",
        )
        source = f"/api/library/items/{contract['id']}/download"
        before = client.get(source, headers=admin)
        assert before.status_code == 200

        def pending():
            (item,) = ready_dashboard(client, editor).json()["items"]
            return item

        def reminders(headers):
            return client.get("/api/risks/reminders", headers=headers).json()

        expiry = pending()
        assert expiry["assignedAt"] is None
        assign, cancel = _endpoint(expiry, "assign"), _endpoint(expiry, "unassign")
        assignment = {
            "version": expiry["version"],
            "expectedAssigneeId": None,
            "assigneeId": editor_id,
        }
        assert client.post(assign, headers=admin, json=assignment).status_code == 204
        assigned = pending()
        body = _assignment_snapshot(assigned)
        assert assigned["remindMe"] and reminders(editor)["count"] == 1
        assert client.post(cancel, json=body, headers={"Origin": ORIGIN}).status_code == 401
        for headers in (reader, colleague):
            assert client.post(cancel, headers=headers, json=body).status_code == 403
        forged = {**body, "expectedAssigneeId": colleague_id}
        assert client.post(cancel, headers=colleague, json=forged).status_code == 409
        for changes in ({"expectedAssigneeId": None}, {"expectedAssignedAt": None}):
            assert client.post(cancel, headers=admin, json={**body, **changes}).status_code == 422
        invalid = cancel.replace(expiry["evidenceId"], "0" * 32)
        assert client.post(invalid, headers=admin, json=body).status_code == 404
        assert pending() == assigned
        assert client.post(cancel, headers=editor, json=body).status_code == 204
        assert client.post(cancel, headers=editor, json=body).status_code == 409
        assert pending() == expiry and reminders(editor)["count"] == 0

        # A cancellation from the first detail view must not clear a new
        # assignment to the same person on the exact same contract version.
        assert client.post(assign, headers=admin, json=assignment).status_code == 204
        latest = _assignment_snapshot(pending())
        assert latest["expectedAssignedAt"] != body["expectedAssignedAt"]
        resolve = _endpoint(expiry, "resolve")
        for endpoint, changes in (
            (cancel, {}),
            (assign, {"assigneeId": colleague_id}),
            (resolve, {"status": "renewed"}),
            (resolve, {"status": "terminated"}),
        ):
            stale = {**body, **changes}
            assert client.post(endpoint, headers=admin, json=stale).status_code == 409
            del stale["expectedAssignedAt"]
            assert client.post(endpoint, headers=admin, json=stale).status_code == 422
        assert _assignment_snapshot(pending()) == latest and reminders(editor)["count"] == 1
        _update(client, admin, editor_id, documentPermission="read")
        assert client.post(cancel, headers=editor, json=latest).status_code == 403
        assert reminders(admin)["reassignCount"] == 1
        assert client.post(cancel, headers=admin, json=latest).status_code == 204
        assert reminders(admin)["reassignCount"] == 0
        (restored,) = ready_dashboard(client, admin).json()["items"]
        assert restored == expiry
        assert not client.get("/api/risks/processed", headers=admin).json()["items"]
        events = _events(client, reader, **_lookup(expiry))["items"]
        assert [event["action"] for event in events] == [
            "unassigned",
            "assigned",
            "unassigned",
            "assigned",
        ]
        for event, actor in zip(events[::2], ("admin", "editor"), strict=True):
            assert event["actorName"] == actor
            assert event["previousAssigneeName"] == "editor" and event["assigneeName"] is None
            assert datetime.fromisoformat(event["occurredAt"]).tzinfo
        assert events[-1]["occurredAt"] == body["expectedAssignedAt"]
        assert client.get(source, headers=admin).content == before.content


def test_reassignment_uses_live_permissions_and_ignores_the_seven_day_window(tmp_path):
    with TestClient(risk_app(tmp_path), base_url="http://127.0.0.1:8000") as client:
        admin = register(client, "admin")
        assignee = register(client, "assignee")
        editor = register(client, "editor")
        reader = register(client, "reader")
        assigned_id, editor_id = _user_id(client, assignee), _user_id(client, editor)
        for identifier in (assigned_id, editor_id):
            _update(client, admin, identifier, documentPermission="edit")

        deadline = date.today() + timedelta(days=90)
        body = f"<p>本协议有效期至{deadline.isoformat()}。</p>".encode()
        contract = upload(client, admin, "future.html", body)
        path = f"/api/library/items/{contract['id']}"
        before = client.get(path, headers=admin).json()

        def pending(headers):
            (item,) = ready_dashboard(client, headers).json()["items"]
            return item

        def reminders(headers):
            return client.get("/api/risks/reminders", headers=headers).json()

        expiry = pending(admin)
        assign = _endpoint(expiry, "assign")
        initial = {
            "version": expiry["version"],
            "assigneeId": assigned_id,
            "expectedAssigneeId": None,
        }
        for _ in range(2):
            assert client.post(assign, json=initial, headers=admin).status_code == 204
        assert reminders(assignee) == {"count": 0}
        assert reminders(admin) == {"count": 0, "reassignCount": 0}
        _update(client, admin, assigned_id, documentPermission="read")
        assert pending(admin)["reassignmentReason"] == "read_only"
        assert reminders(admin) == {"count": 0, "reassignCount": 1}
        transfer = {**_assignment_snapshot(pending(admin)), "assigneeId": editor_id}
        for headers in (assignee, editor, reader):
            item = pending(headers)
            assert "reassignmentReason" not in item
            assert not item["canResolve"] and not item["canAssign"]
            assert "reassignCount" not in reminders(headers)
            assert client.post(assign, headers=headers, json=transfer).status_code == 403
        _update(client, admin, assigned_id, documentPermission="edit")
        assert "reassignmentReason" not in pending(admin)
        assert reminders(admin)["reassignCount"] == 0
        _update(client, admin, assigned_id, active=False)
        assert client.get("/api/risks/events", headers=assignee).status_code == 401
        assert pending(admin)["reassignmentReason"] == "disabled"
        assert reminders(admin)["reassignCount"] == 1
        assert client.post(assign, headers=admin, json=initial).status_code == 409
        assert client.post(assign, headers=admin, json=transfer).status_code == 204
        assert "reassignmentReason" not in pending(admin)
        assert reminders(admin)["reassignCount"] == 0
        assert pending(editor)["canResolve"]
        stale_cancel = _assignment_snapshot(pending(editor))
        assert client.post(assign, headers=admin, json=initial).status_code == 409
        outcome = {**stale_cancel, "status": "renewed"}
        for _ in range(2):
            assert (
                client.post(_endpoint(expiry, "resolve"), headers=editor, json=outcome).status_code
                == 204
            )
        assert (
            client.post(_endpoint(expiry, "unassign"), json=stale_cancel, headers=admin).status_code
            == 409
        )
        _update(client, admin, editor_id, active=False, displayName="After completion")
        assert reminders(admin)["reassignCount"] == 0
        (processed,) = client.get("/api/risks/processed", headers=reader).json()["items"]
        events = _events(client, reader, **_lookup(expiry))
        assert events["total"] == 3
        renewed, reassigned, assigned = events["items"]
        assert [event["action"] for event in events["items"]] == [
            "renewed",
            "reassigned",
            "assigned",
        ]
        assert renewed["occurredAt"] == processed["processedAt"]
        assert renewed["actorName"] == renewed["assigneeName"] == "editor"
        assert reassigned["actorName"] == assigned["actorName"] == "admin"
        assert reassigned["previousAssigneeName"] == assigned["assigneeName"] == "assignee"
        assert reassigned["assigneeName"] == "editor"
        assert all(datetime.fromisoformat(row["occurredAt"]).tzinfo for row in events["items"])
        assert client.get(path, headers=admin).json() == before


def test_event_pagination_across_owners_undo_and_retired_contracts(tmp_path, monkeypatch):
    app = risk_app(tmp_path)
    reads = trace_contract_reads(app, monkeypatch)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        admin = register(client, "admin")
        editor = register(client, "editor")
        reader = register(client, "reader")
        _update(client, admin, _user_id(client, editor), documentPermission="edit")
        assert client.get("/api/risks/events").status_code == 401
        assert _events(client, reader)["total"] == 0
        html = upload(client, admin, "service.html", f"<p>{REVIEW}</p>".encode())
        pdf = upload(
            client,
            editor,
            "service.pdf",
            text_pdf("Payment is due after acceptance."),
            mime="application/pdf",
        )
        risks = {item["itemId"]: item for item in ready_dashboard(client, reader).json()["items"]}
        a, b = risks[html["id"]], risks[pdf["id"]]
        for item, status in ((a, "reviewed"), (b, "false_positive")):
            request = {"version": item["version"], "status": status}
            assert (
                client.post(_endpoint(item, "resolve"), json=request, headers=reader).status_code
                == 403
            )
            assert (
                client.post(_endpoint(item, "resolve"), json=request, headers=editor).status_code
                == 204
            )

        record, _ = client.get("/api/risks/processed", headers=reader).json()["items"]
        assert record["itemId"] == b["itemId"]
        undo = {"version": b["version"], "processedAt": record["processedAt"]}
        assert client.post(_endpoint(b, "undo"), json=undo, headers=reader).status_code == 403
        for _ in range(2):
            assert client.post(_endpoint(b, "undo"), json=undo, headers=admin).status_code == 204
        reads.clear()
        history = _events(client, reader)
        assert history["total"] == 3
        undone, rejected, checked = history["items"]
        assert [row["action"] for row in history["items"]] == [
            "undone",
            "false_positive",
            "reviewed",
        ]
        assert undone["previousStatus"] == "false_positive"
        assert undone["actorName"] == "admin" and rejected["actorName"] == "editor"
        assert checked["itemId"] == a["itemId"]
        assert all(row["currentVersion"] for row in history["items"])
        assert all("quote" not in row and "sourceUrl" not in row for row in history["items"])
        for index, row in enumerate(history["items"], 1):
            assert _events(client, admin, page=index, size=1) == {
                "items": [row],
                "total": 3,
                "page": index,
                "size": 1,
            }
        assert _events(client, reader, **_lookup(b))["items"] == [undone, rejected]
        wrong = {**_lookup(b), "version": a["version"]}
        assert _events(client, reader, **wrong)["items"] == []
        for params in ({"size": 101}, {"page": 0}, {"itemId": b["itemId"]}):
            assert client.get("/api/risks/events", headers=reader, params=params).status_code == 422
        assert reads == []
        assert client.delete(f"/api/library/items/{pdf['id']}", headers=editor).status_code == 204
        assert _events(client, reader)["items"] == [checked]
        assert not _events(client, reader, **_lookup(b))["items"]


def test_superseded_assignment_stays_in_history_without_an_admin_alert(tmp_path):
    with TestClient(risk_app(tmp_path), base_url="http://127.0.0.1:8000") as client:
        admin = register(client, "admin")
        editor = register(client, "editor")
        editor_id = _user_id(client, editor)
        _update(client, admin, editor_id, documentPermission="edit")
        source = "<p>本协议有效期至2035-06-30。</p>"
        contract = upload(client, admin, "renewal.html", source.encode())
        (expiry,) = ready_dashboard(client, admin).json()["items"]
        assignment = {
            "version": expiry["version"],
            "assigneeId": editor_id,
            "expectedAssigneeId": None,
        }
        path = _endpoint(expiry, "assign")
        assert client.post(path, json=assignment, headers=admin).status_code == 204
        (assigned,) = ready_dashboard(client, admin).json()["items"]
        _update(client, admin, editor_id, active=False)
        assert client.get("/api/risks/reminders", headers=admin).json()["reassignCount"] == 1
        updated = client.put(
            f"/api/library/items/{contract['id']}/html",
            headers=admin,
            json={"html": source + "<p>新版</p>", "expected_version": expiry["version"]},
        )
        assert updated.status_code == 200
        assert client.get("/api/risks/reminders", headers=admin).json()["reassignCount"] == 0
        (current,) = ready_dashboard(client, admin).json()["items"]
        assert current["assigneeId"] is None and "reassignmentReason" not in current
        assert client.post(path, json=assignment, headers=admin).status_code == 409
        cancel = _endpoint(expiry, "unassign")
        assert (
            client.post(cancel, json=_assignment_snapshot(assigned), headers=admin).status_code
            == 409
        )
        assert _events(client, admin, **_lookup(current))["total"] == 0
        (row,) = _events(client, admin, **_lookup(expiry))["items"]
        assert not row["currentVersion"]
        assert row["action"] == "assigned" and row["version"] == expiry["version"]
