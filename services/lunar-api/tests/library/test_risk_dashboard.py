"""Risk findings expose only current cited evidence from shared contracts."""

from contextlib import closing
from datetime import date, datetime, timedelta
from io import BytesIO
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from lunar_api.app import create_app
from lunar_api.config import Settings
from lunar_api.services.auth.service import SESSION_COOKIE
from tests.database import TestClient, database_for

ORIGIN = "http://127.0.0.1:5100"
REVIEW = "甲方验收通过后，乙方须提交结算文件，甲方据此支付尾款。"


def risk_app(tmp_path):
    return create_app(
        Settings(data_dir=tmp_path / "data", env_file=None, environ={}),
        overrides={
            "database": database_for(tmp_path / "database"),
            "library_preindex_client": SimpleNamespace(
                call=AsyncMock(return_value={"status": "disabled"})
            ),
        },
    )


def ready_dashboard(client, headers):
    deadline = monotonic() + 10
    while True:
        response = client.get("/api/risks", headers=headers)
        assert response.status_code == 200, response.text
        coverage = response.json()["coverage"]
        if not coverage.get("pending"):
            return response
        assert monotonic() < deadline, coverage
        sleep(0.05)


def trace_contract_reads(app, monkeypatch):
    index = app.state.shared_library.contract_index
    original = index._contract_review_blocks
    reads = []

    def trace(source):
        reads.append(source.contract_review_version)
        return original(source)

    monkeypatch.setattr(index, "_contract_review_blocks", trace)
    return reads


def register(client, username):
    response = client.post(
        "/api/auth/register",
        json={"username": username, "password": "Risk dashboard fixture password 123!"},
        headers={"Origin": ORIGIN},
    )
    assert response.status_code == 201, response.text
    cookie = client.cookies[SESSION_COOKIE]
    client.cookies.clear()
    return {"Origin": ORIGIN, "Cookie": f"{SESSION_COOKIE}={cookie}"}


def upload(client, headers, filename, body, kind="contract", mime="text/html"):
    response = client.post(
        "/api/library/files",
        files={"files": (filename, body, mime)},
        data={"document_type": kind},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    (item,) = response.json()["items"]
    return item


def text_pdf(*pages):
    writer = PdfWriter()
    for text in pages:
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject(
                    {
                        NameObject("/F1"): DictionaryObject(
                            {
                                NameObject("/Type"): NameObject("/Font"),
                                NameObject("/Subtype"): NameObject("/Type1"),
                                NameObject("/BaseFont"): NameObject("/Helvetica"),
                            }
                        ),
                    }
                ),
            }
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 50 700 Td ({text}) Tj ET".encode("ascii"))
        page.replace_contents(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_uncertain_terms_link_to_evidence_without_creating_expiry_tasks(tmp_path):
    app = risk_app(tmp_path)
    clause = "本合同于2026年12月1日生效，有效期为一年。"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        admin = register(client, "admin")
        contract = upload(client, admin, "relative.html", f"<p>{clause}</p>".encode())
        result = ready_dashboard(client, admin).json()
        assert result["items"] == []
        (review,) = result["dateReviews"]
        assert review["quote"] == clause
        fragment = parse_qs(urlsplit(review["sourceUrl"]).fragment)
        path = f"/api/risks/items/{contract['id']}/evidence/{fragment['riskEvidence'][0]}"
        version = fragment["version"][0]
        evidence = client.get(path, headers=admin, params={"version": version})
        assert evidence.json()["quote"] == clause and evidence.json()["location"]
        body = {"version": version, "assigneeId": "0" * 32, "expectedAssigneeId": None}
        assert client.post(path + "/assign", headers=admin, json=body).status_code == 404


def test_dashboard_and_version_bound_evidence(tmp_path):
    app = risk_app(tmp_path)
    due = date.today() + timedelta(days=3)
    term = f"本协议有效期至{due.isoformat()}。"
    original = f"<h2>合同期限</h2><p>{term}</p><h2>验收与付款</h2><p>{REVIEW}</p>"

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/api/risks").status_code == 401
        owner = register(client, "owner")
        reader = register(client, "reader")
        contract = upload(client, owner, "shared.html", original.encode())
        upload(client, owner, "other.html", f"<p>{term}</p>".encode(), kind="report")
        upload(client, owner, "unreadable.pdf", b"%PDF-1.4\n%%EOF", mime="application/pdf")
        owner_id = client.get("/api/auth/me", headers=owner).json()["user"]["id"]
        catalog = app.state.shared_library
        store = catalog._owner_library(owner_id).documents
        raw_file, _ = store.save_file("private.html", "text/html", (original + "私有资料").encode())
        private = store.create_html_document(
            raw_file["id"], library_metadata={"document_type": "contract"}
        )
        key = f"html:{private['id']}"
        private_public_id = catalog.ids.ids_for(owner_id, [key])[key]

        response = ready_dashboard(client, reader)
        assert response.headers["cache-control"] == "private, no-store"
        result = response.json()
        assert result["coverage"] == {"scanned": 1, "unavailable": 1}
        expiry, review = result["items"]
        assert (expiry["kind"], expiry["dueDate"], expiry["urgency"]) == (
            "contract_expiry",
            due.isoformat(),
            "due_soon",
        )
        assert (review["kind"], review["dueDate"], review["urgency"]) == (
            "acceptance_payment_review",
            None,
            "review",
        )

        evidence_paths = []
        for risk, quote, section in ((expiry, term, "合同期限"), (review, REVIEW, "验收与付款")):
            (source,) = risk["evidence"]
            assert source["quote"] == quote
            source_url = urlsplit(source["sourceUrl"])
            assert source_url.path == f"/human-loop/{contract['id']}"
            assert quote not in source_url.fragment
            fragment = parse_qs(source_url.fragment)
            (evidence_id,) = fragment["riskEvidence"]
            (version,) = fragment["version"]
            assert version == contract["htmlVersion"]
            path = f"/api/risks/items/{contract['id']}/evidence/{evidence_id}"
            evidence_paths.append(path)
            assert client.get(path, params={"version": version}).status_code == 401
            response = client.get(path, params={"version": version}, headers=reader)
            assert response.status_code == 200, response.text
            citation = response.json()
            assert (citation["quote"], citation["section"], citation["version"]) == (
                quote,
                section,
                version,
            )
            assert citation["location"]["quote"] == quote
            assert citation["location"]["matchCount"] == 1

        missing = f"/api/risks/items/{contract['id']}/evidence/" + "0" * 32
        params = {"version": contract["htmlVersion"]}
        assert client.get(missing, params=params, headers=reader).status_code == 404
        private_path = evidence_paths[0].replace(contract["id"], private_public_id, 1)
        assert (
            client.get(
                private_path, params={"version": private["html_version"]}, headers=reader
            ).status_code
            == 404
        )
        update = client.put(
            f"/api/library/items/{contract['id']}/html",
            json={
                "html": "<p>新版协议不包含此前核对条款。</p>",
                "expected_version": params["version"],
            },
            headers=owner,
        )
        assert update.status_code == 200, update.text
        for path in evidence_paths:
            assert client.get(path, params=params, headers=reader).status_code == 409
        updated = ready_dashboard(client, reader).json()
        assert updated["coverage"] == result["coverage"]
        assert updated["items"] == []


def test_review_disposition_is_shared_and_applies_only_to_its_saved_version(tmp_path):
    app = risk_app(tmp_path)
    original = f"<h2>合同期限</h2><p>本协议有效期至2023-12-31。</p><p>{REVIEW}</p>"

    def resolve_path(item):
        return f"/api/risks/items/{item['itemId']}/evidence/{item['evidenceId']}/resolve"

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/api/risks/processed").status_code == 401
        admin = register(client, "admin")
        reader = register(client, "reader")
        assert client.get("/api/risks/processed", headers=reader).json() == {"items": []}
        contract = upload(client, admin, "shared.html", original.encode())
        contract_path = f"/api/library/items/{contract['id']}"
        before = client.get(contract_path, headers=admin).json()

        expiry, review = ready_dashboard(client, reader).json()["items"]
        assert expiry["kind"] == "contract_expiry" and not expiry["canResolve"]
        assert review["kind"] == "acceptance_payment_review" and not review["canResolve"]
        assert review["itemId"] == contract["id"] and review["version"] == contract["htmlVersion"]
        path = resolve_path(review)
        reviewed = {"version": review["version"], "status": "reviewed"}
        assert client.post(path, json=reviewed, headers={"Origin": ORIGIN}).status_code == 401
        assert client.post(path, json=reviewed, headers=reader).status_code == 403
        assert client.post(resolve_path(expiry), json=reviewed, headers=admin).status_code == 404
        forged = resolve_path({**review, "evidenceId": "0" * 32})
        assert client.post(forged, json=reviewed, headers=admin).status_code == 404
        assert (
            client.post(path, json={**reviewed, "status": "dropped"}, headers=admin).status_code
            == 422
        )

        reader_id = client.get("/api/auth/me", headers=reader).json()["user"]["id"]
        permission_path = f"/api/auth/users/{reader_id}"
        granted = client.patch(permission_path, json={"documentPermission": "edit"}, headers=admin)
        assert granted.status_code == 200, granted.text
        assert client.get("/api/risks", headers=reader).json()["items"][1]["canResolve"]
        assert client.post(path, json=reviewed, headers=reader).status_code == 204
        assert client.post(path, json=reviewed, headers=admin).status_code == 204
        disputed = client.post(path, json={**reviewed, "status": "false_positive"}, headers=admin)
        assert disputed.status_code == 409
        for headers in (admin, reader):
            (remaining,) = client.get("/api/risks", headers=headers).json()["items"]
            assert remaining["kind"] == "contract_expiry" and not remaining["canResolve"]
        still_citable = client.get(
            path.removesuffix("/resolve"), params={"version": review["version"]}, headers=reader
        )
        assert still_citable.status_code == 200, still_citable.text
        assert still_citable.json()["quote"] == REVIEW
        assert client.get(contract_path, headers=admin).json() == before
        (record,) = client.get("/api/risks/processed", headers=reader).json()["items"]
        assert record["status"] == "reviewed" and record["actorName"] == "reader"
        assert record["canUndo"]
        assert datetime.fromisoformat(record["processedAt"]).utcoffset() == timedelta(0)
        assert record["version"] == review["version"]
        assert record["evidence"] == review["evidence"]

        # The same quote in a newly saved version requires a new review.
        changed = client.put(
            f"{contract_path}/html",
            json={"html": original + "<p>新版附注。</p>", "expected_version": review["version"]},
            headers=admin,
        )
        assert changed.status_code == 200, changed.text
        _, new_review = ready_dashboard(client, admin).json()["items"]
        assert new_review["evidenceId"] == review["evidenceId"]
        assert new_review["version"] != review["version"]
        assert client.post(path, json=reviewed, headers=admin).status_code == 409
        revoked = client.patch(
            permission_path,
            json={"documentPermission": "read", "displayName": "Renamed reader"},
            headers=admin,
        )
        assert revoked.status_code == 200, revoked.text
        false_positive = {"version": new_review["version"], "status": "false_positive"}
        assert client.post(path, json=false_positive, headers=reader).status_code == 403
        before_false_positive = client.get(contract_path, headers=admin).json()
        assert client.post(path, json=false_positive, headers=admin).status_code == 204
        (remaining,) = client.get("/api/risks", headers=reader).json()["items"]
        assert remaining["kind"] == "contract_expiry"
        assert client.get(contract_path, headers=admin).json() == before_false_positive
        recent, historical = client.get("/api/risks/processed", headers=reader).json()["items"]
        assert recent["status"] == "false_positive" and recent["actorName"] == "admin"
        assert recent["evidence"] == new_review["evidence"]
        assert recent["processedAt"] >= historical["processedAt"]
        assert not recent["canUndo"]
        assert historical == {
            **record,
            "canUndo": False,
            "evidence": [{"quote": REVIEW, "sourceUrl": None}],
        }

        undo_path = resolve_path(new_review).removesuffix("/resolve") + "/undo"
        current_undo = {"version": recent["version"], "processedAt": recent["processedAt"]}
        (admin_recent, admin_history) = client.get("/api/risks/processed", headers=admin).json()[
            "items"
        ]
        assert admin_recent["canUndo"] and not admin_history["canUndo"]
        assert (
            client.post(undo_path, json=current_undo, headers={"Origin": ORIGIN}).status_code == 401
        )
        assert client.post(undo_path, json=current_undo, headers=reader).status_code == 403
        old_undo = {"version": historical["version"], "processedAt": historical["processedAt"]}
        assert client.post(undo_path, json=old_undo, headers=admin).status_code == 409
        different_time = datetime.fromisoformat(recent["processedAt"]) + timedelta(seconds=1)
        forged_undo = {**current_undo, "processedAt": different_time.isoformat()}
        assert client.post(undo_path, json=forged_undo, headers=admin).status_code == 409
        assert client.post(undo_path, json=current_undo, headers=admin).status_code == 204
        assert client.post(undo_path, json=current_undo, headers=admin).status_code == 204
        assert client.get("/api/risks/processed", headers=reader).json()["items"] == [historical]
        expiry, returned = client.get("/api/risks", headers=admin).json()["items"]
        assert expiry["kind"] == "contract_expiry"
        assert returned == new_review
        assert client.get(contract_path, headers=admin).json() == before_false_positive


def test_expiry_assignment_reminder_and_resolution_are_scoped_to_user_and_version(
    tmp_path, monkeypatch
):
    from lunar_api.api import risks

    app = risk_app(tmp_path)
    today = date.today()
    deadline = today + timedelta(days=8)
    quote = f"本协议有效期至{deadline.isoformat()}。"
    original = f"<p>{quote}</p><p>{REVIEW}</p>"

    class Tomorrow(date):
        @classmethod
        def today(cls):
            return today + timedelta(days=1)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:

        def user_id(headers):
            return client.get("/api/auth/me", headers=headers).json()["user"]["id"]

        def reminder_count(headers):
            return client.get("/api/risks/reminders", headers=headers).json()["count"]

        def expiry_for(headers):
            items = ready_dashboard(client, headers).json()["items"]
            return next(item for item in items if item["kind"] == "contract_expiry")

        admin = register(client, "admin")
        editor = register(client, "editor")
        reader = register(client, "reader")
        colleague = register(client, "colleague")
        editor_id, colleague_id = user_id(editor), user_id(colleague)
        for identifier in (editor_id, colleague_id):
            grant = client.patch(
                f"/api/auth/users/{identifier}", json={"documentPermission": "edit"}, headers=admin
            )
            assert grant.status_code == 200

        assert client.get("/api/risks/assignees").status_code == 401
        assert client.get("/api/risks/reminders").status_code == 401
        assert client.get("/api/risks/assignees", headers=reader).status_code == 403
        people = client.get("/api/risks/assignees", headers=editor).json()["items"]
        assert {person["username"] for person in people} == {"admin", "editor", "colleague"}
        assert all(set(person) == {"id", "displayName", "username"} for person in people)

        contract = upload(client, admin, "expiry.html", original.encode())
        item_path = f"/api/library/items/{contract['id']}"
        before = client.get(item_path, headers=admin).json()
        expiry = expiry_for(editor)
        path = f"/api/risks/items/{contract['id']}/evidence/{expiry['evidenceId']}"
        assign, resolve = f"{path}/assign", f"{path}/resolve"
        version = expiry["version"]
        assignment = {"version": version, "assigneeId": editor_id, "expectedAssigneeId": None}
        renewal = {
            "version": version,
            "status": "renewed",
            "expectedAssigneeId": editor_id,
            "expectedAssignedAt": "2026-01-01T00:00:00Z",
        }
        assert expiry["canAssign"] and not expiry["canResolve"] and not expiry["remindMe"]
        assert client.post(assign, json=assignment, headers=reader).status_code == 403
        assert client.post(resolve, json=renewal, headers=editor).status_code == 409
        invalid = {**assignment, "assigneeId": user_id(reader)}
        assert client.post(assign, json=invalid, headers=admin).status_code == 409
        forged = assign.replace(expiry["evidenceId"], "0" * 32)
        assert client.post(forged, json=assignment, headers=admin).status_code == 404
        assert client.post(assign, json=assignment, headers=admin).status_code == 204
        assert not expiry_for(editor)["remindMe"] and reminder_count(editor) == 0

        monkeypatch.setattr(risks, "date", Tomorrow)
        assigned = expiry_for(editor)
        renewal["expectedAssignedAt"] = assigned["assignedAt"]
        assert assigned["urgency"] == "due_soon" and assigned["assigneeName"] == "editor"
        assert assigned["remindMe"] and assigned["canResolve"] and reminder_count(editor) == 1
        assert not expiry_for(admin)["remindMe"] and reminder_count(admin) == 0
        assert not expiry_for(colleague)["canAssign"] and not expiry_for(colleague)["canResolve"]
        assert client.post(resolve, json=renewal, headers=reader).status_code == 403
        assert client.post(resolve, json=renewal, headers=colleague).status_code == 403
        forged_owner = {**renewal, "expectedAssigneeId": colleague_id}
        assert client.post(resolve, json=forged_owner, headers=colleague).status_code == 409
        transfer = {
            **assignment,
            "assigneeId": colleague_id,
            "expectedAssigneeId": editor_id,
            "expectedAssignedAt": assigned["assignedAt"],
        }
        assert client.post(assign, json=transfer, headers=colleague).status_code == 403
        assert client.post(assign, json=transfer, headers=editor).status_code == 204
        assert reminder_count(editor) == 0 and reminder_count(colleague) == 1
        assert client.post(resolve, json=renewal, headers=editor).status_code == 409
        renewed = {
            **renewal,
            "expectedAssigneeId": colleague_id,
            "expectedAssignedAt": expiry_for(colleague)["assignedAt"],
        }
        assert client.post(resolve, json=renewed, headers=admin).status_code == 204
        assert reminder_count(colleague) == 0
        (pending,) = client.get("/api/risks", headers=reader).json()["items"]
        assert pending["kind"] == "acceptance_payment_review"
        (record,) = client.get("/api/risks/processed", headers=reader).json()["items"]
        assert record["status"] == "renewed" and record["kind"] == "contract_expiry"
        assert record["dueDate"] == deadline.isoformat() and record["assigneeName"] == "colleague"
        assert record["actorName"] == "admin" and record["evidence"] == expiry["evidence"]
        assert not record["canUndo"]
        assert client.get(item_path, headers=admin).json() == before

        changed = client.put(
            item_path + "/html",
            json={"html": original + "<p>新版</p>", "expected_version": version},
            headers=admin,
        )
        assert changed.status_code == 200
        assert client.post(assign, json=assignment, headers=admin).status_code == 409
        assert client.post(resolve, json=renewed, headers=admin).status_code == 409
        current = expiry_for(editor)
        assert current["version"] != version and current["assigneeId"] is None
        (historical,) = client.get("/api/risks/processed", headers=admin).json()["items"]
        assert historical["evidence"] == [{"quote": quote, "sourceUrl": None}]
        assert not historical["canUndo"]


def test_processed_hydrates_legacy_evidence_only_at_its_original_version(tmp_path):
    app = risk_app(tmp_path)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        admin = register(client, "admin")
        contract = upload(client, admin, "legacy.html", f"<p>{REVIEW}</p>".encode())
        (review,) = ready_dashboard(client, admin).json()["items"]
        actor_id = client.get("/api/auth/me", headers=admin).json()["user"]["id"]
        catalog = app.state.shared_library
        owner_id, local_id = catalog.resolve_identity(contract["id"])
        catalog.risk_resolutions(owner_id).resolve(
            local_id.removeprefix("html:"),
            review["version"],
            review["evidenceId"],
            state="reviewed",
            actor_id=actor_id,
        )
        (current,) = client.get("/api/risks/processed", headers=admin).json()["items"]
        assert current["actorName"] == "admin" and current["evidence"] == review["evidence"]
        assert client.get("/api/risks", headers=admin).json()["items"] == []

        changed = client.put(
            f"/api/library/items/{contract['id']}/html",
            json={
                "html": f"<p>{REVIEW}</p><p>新版附注。</p>",
                "expected_version": review["version"],
            },
            headers=admin,
        )
        assert changed.status_code == 200, changed.text
        (historical,) = client.get("/api/risks/processed", headers=admin).json()["items"]
        assert historical == {**current, "canUndo": False, "evidence": []}


def test_published_pdf_contract_reports_exact_pages_and_supports_review_undo(tmp_path):
    app = risk_app(tmp_path)
    deadline = date.today() - timedelta(days=5)
    expiry_quote = f"This agreement expires on {deadline.isoformat()}."
    review_quote = "Payment is due after acceptance."
    pdf = text_pdf(expiry_quote, review_quote)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        admin = register(client, "admin")
        reader = register(client, "reader")
        contract = upload(client, admin, "maintenance.pdf", pdf, mime="application/pdf")
        scope = f"/api/library/items/{contract['id']}"
        detail = client.get(scope, headers=reader).json()
        version = detail["item"]["pdfVersion"]
        assert version.startswith("pdf:") and detail["content"] is None
        assert client.get(f"{scope}/download", headers=reader).content == pdf

        dashboard = ready_dashboard(client, reader)
        assert dashboard.json()["coverage"] == {"scanned": 1, "unavailable": 0}
        expiry, review = dashboard.json()["items"]
        assert (expiry["urgency"], expiry["dueDate"]) == ("overdue", deadline.isoformat())
        assert review["kind"] == "acceptance_payment_review"
        assert review["version"] == expiry["version"] == version
        for finding, expected_page, quote in ((expiry, 1, expiry_quote), (review, 2, review_quote)):
            evidence = finding["evidence"][0]
            assert evidence["quote"] == quote
            path = f"/api/risks/items/{contract['id']}/evidence/{finding['evidenceId']}"
            assert client.get(path, params={"version": version}).status_code == 401
            located = client.get(path, params={"version": version}, headers=reader)
            assert located.status_code == 200, located.text
            assert located.json()["quote"] == quote and located.json()["page"] == expected_page
            assert "location" not in located.json()

        review_path = f"/api/risks/items/{contract['id']}/evidence/{review['evidenceId']}"
        resolve = {"version": version, "status": "reviewed"}
        stale = {**resolve, "version": "pdf:" + "0" * 64}
        assert client.post(f"{review_path}/resolve", json=stale, headers=admin).status_code == 409
        assert (
            client.post(f"{review_path}/resolve", json=resolve, headers=reader).status_code == 403
        )
        assert client.post(f"{review_path}/resolve", json=resolve, headers=admin).status_code == 204
        assert client.get("/api/risks", headers=reader).json()["items"] == [expiry]
        (history,) = client.get("/api/risks/processed", headers=admin).json()["items"]
        assert history["canUndo"] and history["evidence"] == review["evidence"]
        undo = {"version": version, "processedAt": history["processedAt"]}
        assert client.post(f"{review_path}/undo", json=undo, headers=reader).status_code == 403
        assert client.post(f"{review_path}/undo", json=undo, headers=admin).status_code == 204
        assert client.get("/api/risks/processed", headers=admin).json()["items"] == []
        assert client.get("/api/risks", headers=reader).json()["items"] == [expiry, review]
        assert client.get(scope, headers=reader).json() == detail
        assert client.get(f"{scope}/download", headers=reader).content == pdf


def test_dashboard_and_history_use_incremental_results_without_reading_contracts(
    tmp_path, monkeypatch
):
    app = risk_app(tmp_path)
    reads = trace_contract_reads(app, monkeypatch)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        admin = register(client, "admin")
        upload(client, admin, "report.html", f"<p>{REVIEW}</p>".encode(), kind="report")
        contract = upload(client, admin, "review.html", f"<p>{REVIEW}</p><p>合同</p>".encode())
        pdf = upload(
            client,
            admin,
            "term.pdf",
            text_pdf("This agreement expires on 2020-12-01."),
            mime="application/pdf",
        )
        first = ready_dashboard(client, admin).json()
        assert first["coverage"] == {"scanned": 2, "unavailable": 0}
        expiry, review = first["items"]
        assert expiry["itemId"] == pdf["id"] and review["itemId"] == contract["id"]
        assert sorted(reads) == sorted([expiry["version"], review["version"]])

        path = f"/api/risks/items/{contract['id']}/evidence/{review['evidenceId']}"
        reads.clear()
        resolved = client.post(
            path + "/resolve",
            json={"version": review["version"], "status": "reviewed"},
            headers=admin,
        )
        assert resolved.status_code == 204
        assert reads == [review["version"]]
        reads.clear()
        for _ in range(3):
            assert client.get("/api/risks", headers=admin).json()["items"] == [expiry]
            (record,) = client.get("/api/risks/processed", headers=admin).json()["items"]
            assert record["evidence"] == review["evidence"] and record["canUndo"]
        assert reads == []

        item_path = f"/api/library/items/{pdf['id']}"
        renamed = client.patch(item_path, json={"title": "服务合同"}, headers=admin)
        assert renamed.status_code == 200, renamed.text
        assert ready_dashboard(client, admin).json()["items"] == [
            {**expiry, "documentTitle": "服务合同"}
        ]
        assert client.delete(item_path, headers=admin).status_code == 204
        assert client.get("/api/risks", headers=admin).json() == {
            "coverage": {"scanned": 1, "unavailable": 0},
            "items": [],
        }
        assert reads == []

        # A direct source request still revalidates the actual saved text.
        located = client.get(path, params={"version": review["version"]}, headers=admin)
        assert located.json()["quote"] == REVIEW
        assert reads == [review["version"]]


def test_dashboard_hides_superseded_scans_during_concurrent_saves(tmp_path, monkeypatch):
    app = risk_app(tmp_path)
    index = app.state.shared_library.contract_index
    original = index._contract_review_blocks
    entered = [Event(), Event()]
    release = [Event(), Event()]
    scanned = []

    def pause_after_read(source):
        blocks = original(source)
        attempt = len(scanned)
        scanned.append(source.contract_review_version)
        if attempt < len(entered):
            entered[attempt].set()
            assert release[attempt].wait(15)
        return blocks

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        admin = register(client, "admin")
        contract = upload(client, admin, "saved.html", f"<p>{REVIEW}</p>".encode())
        (previous,) = ready_dashboard(client, admin).json()["items"]
        path = f"/api/library/items/{contract['id']}/html"

        def save(version, date_text):
            response = client.put(
                path,
                json={"html": f"<p>本协议有效期至{date_text}。</p>", "expected_version": version},
                headers=admin,
            )
            assert response.status_code == 200, response.text
            return response.json()["item"]["htmlVersion"]

        monkeypatch.setattr(index, "_contract_review_blocks", pause_after_read)
        try:
            intermediate = save(previous["version"], "2029-01-01")
            assert entered[0].wait(10), "Saving should dispatch a scan without a Dashboard request"
            waiting = client.get("/api/risks", headers=admin).json()
            assert waiting["items"] == [] and waiting["coverage"]["pending"] == 1
            latest = save(intermediate, "2030-12-31")
            release[0].set()
            assert entered[1].wait(10)
            waiting = client.get("/api/risks", headers=admin).json()
            assert waiting["items"] == [] and waiting["coverage"]["pending"] == 1
        finally:
            for event in release:
                event.set()
        (current,) = ready_dashboard(client, admin).json()["items"]
        assert current["version"] == latest and current["dueDate"] == "2030-12-31"
        assert scanned == [intermediate, latest]


def test_restart_backfills_only_outdated_contract_or_rule_versions(tmp_path, monkeypatch):
    app = risk_app(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        admin = register(client, "admin")
        kept = upload(client, admin, "unchanged.html", f"<p>{REVIEW}</p>".encode())
        changed = upload(client, admin, "changed.html", b"<p>Original</p>")
        old_rules = upload(client, admin, "rules.html", f"<p>条款</p><p>{REVIEW}</p>".encode())
        assert ready_dashboard(client, admin).json()["coverage"]["scanned"] == 3
        catalog = app.state.shared_library
        owner_id, local_id = catalog.resolve_identity(changed["id"])
        store = catalog._owner_library(owner_id).documents

    # Simulate a committed document save followed by a crash before the wake-up.
    updated = store.update_html_document(
        local_id.removeprefix("html:"),
        "<p>本协议有效期至2029-01-01。</p>",
        expected_version=changed["htmlVersion"],
    )
    with closing(store.database.connect("documents")) as db, db:
        stale = db.execute(
            "UPDATE risk_html_scans SET rules_version=rules_version-1, findings='[]' "
            "WHERE source_version=?",
            (old_rules["htmlVersion"],),
        )
        assert stale.rowcount == 1
    restarted = risk_app(tmp_path)
    reads = trace_contract_reads(restarted, monkeypatch)
    with TestClient(restarted, base_url="http://127.0.0.1:8000") as client:
        result = ready_dashboard(client, admin).json()
        assert {risk["itemId"] for risk in result["items"]} == {
            kept["id"],
            changed["id"],
            old_rules["id"],
        }
        assert sorted(reads) == sorted([updated["html_version"], old_rules["htmlVersion"]])
