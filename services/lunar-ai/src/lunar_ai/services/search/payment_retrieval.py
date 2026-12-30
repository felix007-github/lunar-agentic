"""Supplement payment queries with original blocks from an already selected contract."""

import re
from itertools import groupby
from operator import itemgetter

from lunar_ai.common.search.payment import PAYMENT_EVIDENCE

_PAYMENT_CLAUSE = re.compile(
    "|".join((*PAYMENT_EVIDENCE, "结算", "价款", "首款", "收款", "打款", "汇款"))
)
_PAYMENT_TERMS = re.compile(r"付款|结算|价款|首款|尾款|预付款|分期支付")
_PAYMENT_DETAIL = re.compile(
    r"发票|账户|开户行|汇至|划入|到账|转账|工作日|一次性|分期|首期|"
    r"人民币|[0-9]+(?:\.[0-9]+)?\s*[%％]|验收(?:合格|通过|完成)"
)


def _section_scores(metadata, item_id):
    chunks = (chunk for chunk in metadata.values() if chunk["itemId"] == item_id)
    scores = {}
    for section, group in groupby(chunks, key=itemgetter("section")):
        members = list(group)
        section = section.strip()
        payment_heading = bool(_PAYMENT_CLAUSE.search(section))
        bodies = [chunk["text"].strip() for chunk in members]
        anchors = [text != section and bool(_PAYMENT_CLAUSE.search(text)) for text in bodies]
        for index, chunk in enumerate(members):
            text = bodies[index]
            # Prefer citable body text over headings and short table cells.
            if text == section or len("".join(text.split())) < 6:
                continue
            detail = bool(_PAYMENT_DETAIL.search(text))
            near_anchor = bool(section) and any(anchors[max(0, index - 1) : index + 2])
            if anchors[index] or (detail and (payment_heading or near_anchor)):
                scores[chunk["chunkId"]] = (
                    bool(_PAYMENT_TERMS.search(text)),
                    anchors[index],
                    payment_heading,
                    detail,
                )
    return scores


def supplement_payment_sections(ranked, metadata, documents, limit, *, pending_witness=None):
    """Reserve a few slots for clauses and related details, keeping the leading hit."""
    hits = ranked[:limit]
    item_id = next(
        (
            metadata[hit["chunkId"]]["itemId"]
            for hit in hits
            if metadata[hit["chunkId"]]["documentType"] == "contract"
        ),
        None,
    )
    if item_id is None:
        if len(documents) != 1 or documents[0].document_type != "contract":
            return hits
        item_id = documents[0].item_id

    scores = _section_scores(metadata, item_id)
    existing = {hit["chunkId"] for hit in hits}
    recovered_blocks = {metadata[key]["blockIds"][0] for key in existing & scores.keys()}
    replaceable = [hit["chunkId"] for hit in reversed(hits[1:]) if hit["chunkId"] not in scores]
    replaceable.sort(key=lambda chunk_id: chunk_id == pending_witness)
    reserve = min(3, max(1, limit // 4), limit - len(hits) + len(replaceable))
    if not reserve:
        return hits

    ranked_by_id = {hit["chunkId"]: hit for hit in ranked}
    added = []
    for chunk_id in sorted(scores, key=scores.get, reverse=True):
        block_id = metadata[chunk_id]["blockIds"][0]
        if chunk_id in existing or block_id in recovered_blocks:
            continue
        recovered_blocks.add(block_id)
        added.append(ranked_by_id.get(chunk_id, {"chunkId": chunk_id, "score": 0.0}))
        if len(added) == reserve:
            break

    remove = set(replaceable[: max(0, len(hits) + len(added) - limit)])
    return [hit for hit in hits if hit["chunkId"] not in remove] + added
