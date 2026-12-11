"""Read only the HTML attached to the current conversation."""


import re

from lunar_api.integrations.search.ports import DocumentReader
from lunar_api.services.search.document_answer import answer_snapshot

PREVIOUS_ATTACHMENT_REFERENCE = re.compile(
    r"上一[份篇]|前一[份篇]|"
    r"(?:刚才|上次|上一轮)(?:(?:使用|用|读|看|打开|引用)过?)?的?"
    r"(?:那|这)?(?:一)?(?:份|篇|个)?\s*(?:文件|文档|附件|材料|HTML)|"
    r"(?:刚才|上次)(?:用的|读的|看的|打开的)?那[份篇]|"
    r"\b(?:previous|last|same)\s+(?:file|document|attachment|html)\b",
    re.IGNORECASE,
)
ATTACHMENT_ORDINAL = re.compile(
    r"(?:选(?:择)?|用|看|读)?\s*(?:第\s*)?"
    r"(?P<number>\d{1,3}|[零一二两三四五六七八九]|[一二两三四五六七八九]?十[一二两三四五六七八九]?)"
    r"\s*(?:份|个|篇|号)?(?:吧|就行)?[。.!！]?",
)


def refers_to_previous_attachment(message):
    return PREVIOUS_ATTACHMENT_REFERENCE.search(message) is not None


def attachments_for(chat):
    return list(
        {
            item["citationDocumentId"]: {
                "id": item["citationDocumentId"],
                "filename": item["citationFilename"],
            }
            for item in chat["messages"]
            if item.get("kind") == "citation_upload" and item.get("citationDocumentId")
        }.values()
    )


def attachment_ordinal(message):
    match = ATTACHMENT_ORDINAL.fullmatch(message.strip())
    if match is None:
        return None
    number = match["number"]
    if number.isdecimal():
        return int(number)
    digits = "零一二三四五六七八九"
    tens, unit, ones = number.replace("两", "二").partition("十")
    if not unit:
        return digits.index(tens)
    return 10 * digits.index(tens or "一") + digits.index(ones or "零")


def attachment_clarification_text(options, *, invalid_choice=False):
    intro = (
        "这个序号没有对应的文件，请从下列选项中重新选择。"
        if invalid_choice
        else "当前会话有多份 HTML。请回复序号（例如「第二份」），我会接着回答刚才的问题。"
    )
    filenames = "\n".join(f"{index}. {item['filename']}" for index, item in enumerate(options, 1))
    return f"{intro}\n\n{filenames}"


async def answer_from_attachment(
    reader: DocumentReader, chat_id, attachment, question, history, memory, complete, *, remote=None
):
    """Authorize/read in API, then send only the immutable content to the engine."""
    document = await reader.read(chat_id, attachment["id"])
    return await answer_snapshot(
        document, attachment, question, history, memory, complete, remote=remote,
    )
