from lunar_api.services.search.material_context import (
    choose_material,
    legacy_attachment_clarification,
    material_clarification,
    material_clarification_text,
    materials_for,
    previous_material,
    relevant_materials,
    resume_material_question,
)


ATTACHMENT = {"kind": "attachment", "id": "attachment-1", "title": "会议纪要.html"}
CASE = {"kind": "library", "id": "e05bc8622411", "title": "软件实施交付纠纷案例文书"}
REPORT = {"kind": "library", "id": "cc73646d0132", "title": "交付报告"}


def upload(material):
    return {
        "role": "user",
        "status": "complete",
        "kind": "citation_upload",
        "citationDocumentId": material["id"],
        "citationFilename": material["title"],
    }


def lookup(*materials, kind="library_lookup", status="complete"):
    return {
        "role": "assistant",
        "status": status,
        "kind": kind,
        "sources": [{"itemId": material["id"], "title": material["title"]} for material in materials],
    }


def test_lookup_batch_guides_next_followup_and_older_items_remain_selectable():
    chat = {
        "messages": [
            upload(ATTACHMENT),
            lookup(REPORT, kind="library_contract"),
            lookup(CASE, CASE),
            lookup(REPORT, status="error"),
        ]
    }
    materials = materials_for(chat)
    candidates = relevant_materials(chat, materials)
    assert materials == [ATTACHMENT, REPORT, CASE]
    assert candidates == [CASE]
    assert choose_material(materials, "具体是啥纠纷啊", candidates=candidates) == CASE
    assert choose_material(materials, "再读交付报告", candidates=candidates) == REPORT
    assert choose_material(materials, "概括 e05bc8622411", candidates=candidates) == CASE
    assert materials_for(chat, include_library=False) == [ATTACHMENT]


def test_newer_upload_keeps_both_types_eligible_until_question_disambiguates():
    chat = {"messages": [lookup(CASE), upload(ATTACHMENT)]}
    materials = materials_for(chat)
    candidates = relevant_materials(chat, materials)
    assert candidates == [CASE, ATTACHMENT]
    assert choose_material(materials, "具体是什么", candidates=candidates) is None
    assert choose_material(
        materials, "读全文", candidates=candidates, selected_attachment_id=ATTACHMENT["id"]
    ) == ATTACHMENT
    assert choose_material(
        materials,
        "请读软件实施交付纠纷案例文书",
        candidates=candidates,
        selected_attachment_id=ATTACHMENT["id"],
    ) == CASE
    assert choose_material(
        materials, "继续", material_id="not-in-conversation", candidates=[CASE]
    ) is None


def test_previous_material_uses_structured_context_with_legacy_attachment_fallback():
    messages = [
        upload(ATTACHMENT),
        {
            "role": "assistant",
            "status": "complete",
            "attachmentContext": {"id": ATTACHMENT["id"], "filename": ATTACHMENT["title"]},
        },
    ]
    chat = {"messages": messages}
    assert previous_material(chat, materials_for(chat)) == ATTACHMENT
    messages.append(lookup(CASE, REPORT))
    assert previous_material(chat, materials_for(chat)) is None
    messages.append({"role": "assistant", "status": "complete", "materialContext": CASE})
    materials = materials_for(chat)
    assert previous_material(chat, materials) == CASE
    assert choose_material(materials, "继续", previous_material=CASE) == CASE
    assert choose_material(materials, "换个问题") is None


def test_choice_resumes_original_question_with_stable_mixed_option_order():
    question = {"id": "user:original", "role": "user", "content": "具体是什么？"}
    clarification = material_clarification(question["id"], [CASE, ATTACHMENT])
    response = {
        "role": "assistant",
        "status": "complete",
        "materialClarification": clarification,
    }
    chat = {"messages": [lookup(CASE), upload(ATTACHMENT), question, response]}
    materials = materials_for(chat)
    assert resume_material_question(chat, materials, "第二份") == {
        "clarification": clarification,
        "question": question["content"],
        "index": 2,
        "material": ATTACHMENT,
    }
    invalid = resume_material_question(chat, materials, "第3份")
    assert invalid["material"] is None
    assert invalid["clarification"] == clarification
    assert legacy_attachment_clarification(clarification) is None
    assert "软件实施交付纠纷案例文书" in material_clarification_text(clarification["options"])
    chat["messages"].append({"role": "assistant", "status": "complete"})
    assert resume_material_question(chat, materials, "第二份") is None


def test_legacy_attachment_clarification_reopens_original_question():
    other = {"kind": "attachment", "id": "attachment-2", "title": "与会者.html"}
    question = {"id": "user:question", "role": "user", "content": "读取原文"}
    clarification = material_clarification(question["id"], [ATTACHMENT, other])
    legacy = legacy_attachment_clarification(clarification)
    assert legacy == {
        "questionMessageId": question["id"],
        "options": [
            {"id": ATTACHMENT["id"], "filename": ATTACHMENT["title"]},
            {"id": other["id"], "filename": other["title"]},
        ],
    }
    chat = {
        "messages": [
            upload(ATTACHMENT),
            upload(other),
            question,
            {"role": "assistant", "status": "complete", "attachmentClarification": legacy},
        ]
    }
    reopened = resume_material_question(chat, materials_for(chat), "第二份")
    assert reopened["question"] == question["content"]
    assert reopened["material"] == other
    assert reopened["clarification"] == clarification
    assert "多份 HTML" in material_clarification_text(clarification["options"])
