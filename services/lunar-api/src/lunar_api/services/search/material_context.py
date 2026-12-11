"""Resolve Assistant document references from the saved conversation."""

import re
import unicodedata

from .attachment import attachment_clarification_text, attachment_ordinal, attachments_for

_LIBRARY_RESULTS = {"library_lookup", "library_contract"}


def _key(material):
    return material["kind"], material["id"]


def _known_material(value, *, legacy_attachment=False):
    if not isinstance(value, dict):
        return None
    kind = "attachment" if legacy_attachment else value.get("kind")
    identifier = value.get("id")
    title = value.get("filename" if legacy_attachment else "title")
    if kind in ("attachment", "library") and isinstance(identifier, str) and identifier:
        if isinstance(title, str) and title:
            return {"kind": kind, "id": identifier, "title": title}
    return None


def _library_refs(message):
    for source in message.get("sources", []):
        material = _known_material(
            {"kind": "library", "id": source.get("itemId"), "title": source.get("title")}
        )
        if material:
            yield material


def _lookup(message):
    return message.get("status") == "complete" and (
        message.get("kind") in _LIBRARY_RESULTS
        or message.get("kind") == "library_document" and not message.get("materialContext")
    )


def materials_for(chat, *, include_attachments=True, include_library=True):
    """Collect selectable material IDs from history without copying their excerpts."""
    found = {}
    if include_attachments:
        for value in attachments_for(chat):
            if material := _known_material(value, legacy_attachment=True):
                found[_key(material)] = material
    if include_library:
        for message in chat["messages"]:
            if _lookup(message):
                for material in _library_refs(message):
                    found[_key(material)] = material
    return list(found.values())


def relevant_materials(chat, materials):
    """Prefer the latest lookup batch while retaining newer uploads as choices."""
    known = {_key(material): material for material in materials}
    attachments = [material for material in materials if material["kind"] == "attachment"]
    newer_upload = False
    for message in reversed(chat["messages"]):
        newer_upload |= message.get("kind") == "citation_upload"
        if _lookup(message):
            batch = dict.fromkeys(_key(material) for material in _library_refs(message))
            latest = [known[key] for key in batch if key in known]
            return [*latest, *attachments] if newer_upload else latest
    return materials


def previous_material(chat, materials):
    """Read the last deliberate selection, until the next lookup or upload."""
    known = {_key(material): material for material in materials}
    for message in reversed(chat["messages"]):
        if _lookup(message) or message.get("kind") == "citation_upload":
            return None
        if message.get("role") != "assistant" or message.get("status") != "complete":
            continue
        material = _known_material(message.get("materialContext")) or _known_material(
            message.get("attachmentContext"), legacy_attachment=True
        )
        if material:
            return known.get(_key(material))
    return None


def _name_key(value):
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def named_materials(materials, question):
    """Find explicitly named items, excluding titles nested inside a longer match."""
    normalized = unicodedata.normalize("NFKC", question).casefold()
    explicit = [
        material
        for material in materials
        if re.search(
            rf"(?<![a-z0-9]){re.escape(material['id'].casefold())}(?![a-z0-9])", normalized
        )
    ]
    if not explicit:
        question_key = _name_key(question)
        matching = [
            (material, _name_key(material["title"]))
            for material in materials
        ]
        names = [(material, title) for material, title in matching if title and title in question_key]
        explicit = [
            material
            for material, title in names
            if not any(title != other and title in other for _, other in names)
        ]
    return explicit


def choose_material(
    materials,
    question,
    *,
    candidates=None,
    selected_attachment_id=None,
    material_id=None,
    previous_material=None,
):
    """Resolve an explicit reference first, then a selection or an unambiguous candidate."""
    explicit = named_materials(materials, question)
    if len(explicit) == 1:
        return explicit[0]

    options = explicit or materials
    selected = (
        next(
            (
                material for material in options
                if material["kind"] == "attachment" and material["id"] == selected_attachment_id
            ),
            None,
        )
        if selected_attachment_id
        else None
    )
    if selected or explicit:
        return selected
    if material_id is not None:
        return next((material for material in materials if material["id"] == material_id), None)
    if previous_material:
        return next(
            (material for material in materials if _key(material) == _key(previous_material)),
            None,
        )
    candidates = materials if candidates is None else candidates
    return candidates[0] if len(candidates) == 1 else None


def material_clarification(question_message_id, materials):
    return {"questionMessageId": question_message_id, "options": materials}


def _attachment_options(options):
    return [{"id": material["id"], "filename": material["title"]} for material in options]


def legacy_attachment_clarification(clarification):
    options = clarification["options"]
    if options and all(material["kind"] == "attachment" for material in options):
        return material_clarification(clarification["questionMessageId"], _attachment_options(options))
    return None


def resume_material_question(chat, materials, message):
    """Resolve a numbered choice against the pending question and known references."""
    history = chat["messages"]
    index = attachment_ordinal(message)
    if not history or index is None:
        return None
    last = history[-1]
    if last.get("role") != "assistant" or last.get("status") != "complete":
        return None
    clarification = last.get("materialClarification")
    legacy = clarification is None
    clarification = clarification or last.get("attachmentClarification")
    if not clarification:
        return None
    identifier = clarification["questionMessageId"]
    question = next(
        (
            item["content"] for item in reversed(history)
            if item.get("role") == "user" and item.get("id") == identifier
        ),
        None,
    )
    if question is None:
        return None
    options = [
        _known_material(option, legacy_attachment=legacy) for option in clarification["options"]
    ]
    if not options or any(option is None for option in options):
        return None
    selected = options[index - 1] if 1 <= index <= len(options) else None
    material = (
        next((value for value in materials if _key(value) == _key(selected)), None)
        if selected
        else None
    )
    return {
        "clarification": material_clarification(identifier, options),
        "question": question,
        "index": index,
        "material": material,
    }


def material_clarification_text(options, *, invalid_choice=False):
    if options and all(material["kind"] == "attachment" for material in options):
        return attachment_clarification_text(_attachment_options(options), invalid_choice=invalid_choice)
    intro = (
        "这个序号没有对应的资料，请从下列选项中重新选择。"
        if invalid_choice
        else "当前有多份可用资料。请选择一份，或回复序号（例如「第二份」），我会接着回答刚才的问题。"
    )
    titles = "\n".join(f"{index}. {material['title']}" for index, material in enumerate(options, 1))
    return f"{intro}\n\n{titles}"
