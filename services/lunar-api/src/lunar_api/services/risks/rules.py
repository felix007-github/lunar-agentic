"""Derive review items from the current contract's indexed body text."""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

_NUMERIC_DATE = r"\d{4}\s*(?:年\s*\d{1,2}\s*月\s*\d{1,2}\s*日|-\d{1,2}-\d{1,2}|/\d{1,2}/\d{1,2})"
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?"
    r"|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_MONTH_NUMBERS = {
    month: number
    for number, month in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)
}
_MONTH_NAME = re.compile(rf"\b{_MONTH}\b", re.IGNORECASE)
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_ENGLISH_DATE = rf"(?:{_MONTH}\.?\s+{_DAY}|{_DAY}\s+{_MONTH}\.?)" r"(?:\s*,\s*|\s+)\d{4}"
_DATE = rf"(?:{_NUMERIC_DATE}|{_ENGLISH_DATE})(?!\d)"
_CONTRACT = r"(?:本合同|本协议|本合约|合同|协议|合约)"
_TERM = r"(?:的?\s*)?(?:有效期限|有效期|存续期限|期限|合同期)"
_END_LABEL = r"(?:到期|届满|期满|终止)(?:日期|日|时间)?"
_DATE_RANGE = rf"(?:自|从)?\s*(?P<start>{_DATE})\s*(?:起)?\s*(?:至|到|[-–—~])\s*(?P<date>{_DATE})"
_TERM_END = rf"(?:截止(?:于|至)?|截至|至|到)\s*[:：]?\s*(?P<date>{_DATE})"
_EXPIRY_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        rf"{_CONTRACT}\s*{_TERM}\s*(?:为|是)?\s*[:：]?\s*{_DATE_RANGE}",
        rf"{_CONTRACT}\s*(?=自|从){_DATE_RANGE}\s*(?:止|期满|届满|到期|终止)",
        rf"{_CONTRACT}\s*{_TERM}\s*[:：]?\s*{_TERM_END}",
        rf"{_CONTRACT}\s*(?:的\s*)?{_END_LABEL}\s*(?:为|是|定于)?\s*[:：]?\s*(?P<date>{_DATE})",
        rf"{_CONTRACT}\s*(?:将)?于\s*(?P<date>{_DATE})\s*{_END_LABEL}",
        rf"\b(?:this\s+)?(?:agreement|contract)\s+(?:(?:shall|will)\s+)?"
        rf"(?:expir(?:e|es)|terminat(?:e|es))\s+(?:on\s+)?(?P<date>{_DATE})",
        rf"\b(?:this\s+)?(?:agreement|contract)\s+(?:is\s+valid|remains?\s+in\s+effect)"
        rf"\s+until\s+(?P<date>{_DATE})",
        rf"\b(?:agreement|contract)\s+(?:expiry|expiration)(?:\s+date)?\s*[:=]?\s*(?P<date>{_DATE})",
    )
)
_TERM_HEADING = re.compile(rf"{_CONTRACT}\s*{_TERM}|\b(?:contract|agreement)\s+term\b", re.I)
_SECTION_EXPIRY = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        rf"^{_DATE_RANGE}",
        rf"^{_TERM_END}",
        rf"^{_END_LABEL}\s*(?:为|是)?\s*[:：]?\s*(?P<date>{_DATE})",
        rf"^(?:expiry|expiration)(?:\s+date)?\s*[:=]?\s*(?P<date>{_DATE})",
    )
)
_CONDITIONAL_END = re.compile(
    r"(?P<prefix>提前|如果|如若|如遇|若(?!干)|倘若|除非|如(?=未|发生|出现|一方|任一方|甲方|乙方|双方)"
    r"|在[^，,。；;]{1,32}(?:情形|情况|条件)下)|以[^，,。；;]{1,24}为条件"
    r"|\b(?:early|earlier|if|unless|in the event|subject to|provided that|on condition that)\b",
    re.IGNORECASE,
)
# Only compute a date if the clause specifies the counting convention. A bare
# "one year" does not say whether the anniversary itself is included.
_RELATIVE_END = re.compile(
    rf"{_CONTRACT}\s*(?:{_TERM}\s*)?(?:自|从)\s*(?P<start>{_DATE})\s*起\s*"
    r"(?:第\s*(?P<day>[1-9]\d{0,4})\s*(?:个自然日|日|天)"
    r"|满\s*(?P<count>[1-9]\d{0,2}|一|两|二|三|四|五|六|七|八|九|十)\s*"
    r"(?P<unit>年|个月|月)(?:的)?(?:当日|之日))"
    rf"\s*{_END_LABEL}"
)
_CALENDAR_DATE = re.compile(_DATE, re.IGNORECASE)
_RELATIVE_TERM = re.compile(
    rf"(?:{_CONTRACT}\s*{_TERM}|(?:^|{_CONTRACT}[^,]{{0,32}},)\s*有效期限?"
    rf"|{_CONTRACT}\s*(?:自|从)[^,]{{0,24}}起(?=[^,]{{0,16}}{_END_LABEL}))"
    r"[^,]{0,32}?(?:\d+|[一二三四五六七八九十百两半]+)\s*(?:年|个?月|周|天|日)"
    r"|\b(?:contract|agreement)\b.{0,60}?\b(?:for|term of)\s+"
    r"(?:\d+|one|two|three|six|twelve)\s+(?:days?|months?|years?)\b",
    re.IGNORECASE,
)
_DRAFT = re.compile(
    r"本(?:合同|协议|合约|文档)(?:仅为|为|系)(?:一份)?(?:草案|样本|模板|征求意见稿)"
    r"|本(?:合同|协议|合约)尚未签署"
    r"|本草案(?:仅用于|尚未签署|不具备)"
    r"|(?:合同|协议|合约|^|agreement\s*|contract\s*)\((?:草案|样本|模板|draft|sample)\)"
    r"|^(?:草案|(?:合同|协议)草案(?:样本)?|draft agreement|sample contract)$",
    re.IGNORECASE,
)
_CLAUSE = re.compile(
    r"(?<=[。！？；;!?])|(?<=\.)(?<!\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.)"
    r"(?<!\bSept\.)\s+",
    re.IGNORECASE,
)
_ACCEPTANCE = re.compile(r"验收|\bacceptance\b", re.IGNORECASE)
_PAYMENT = re.compile(r"付款|支付|结算|尾款|\b(?:payments?|settlement|final installment)\b", re.I)
_ACCEPTANCE_TRIGGER = re.compile(
    r"验收\s*(?:通过|合格|完成|后|确认单|单|报告|证明|记录|清单|文件|材料)"
    r"|通过\s*验收|经[^。；，、]{0,12}验收"
    r"|\b(?:after|upon|following|subject to)\s+(?:formal\s+)?acceptance\b"
    r"|\bacceptance\s+(?:certificate|report|record|confirmation)\b",
    re.IGNORECASE,
)
_MATERIAL = re.compile(
    r"验收\s*(?:确认单|单|报告|证明|记录|清单|文件|材料)|验收申请|交付清单|证明材料"
    r"|结算(?:文件|材料|清单|单)|发票|付款申请|签收单|收款凭证"
    r"|\b(?:invoice|supporting documents?|settlement statement|delivery checklist)\b"
    r"|\bacceptance\s+(?:certificate|report|record|confirmation)\b",
    re.IGNORECASE,
)
_REQUIREMENT = re.compile(
    r"须|应|需|方可|才|凭|作为|前提|条件|提供|提交|收到|签署|核对"
    r"|\b(?:requires?|must|shall|subject to|upon|provide|submit|receipt)\b",
    re.IGNORECASE,
)
_PREREQUISITE = rf"(?:{_MATERIAL.pattern}|验收(?:通过|合格|完成)?|\b(?:formal\s+)?acceptance\b)"
_NO_REQUIREMENT_ZH = r"(?:无需|无须|不需(?:要)?|不必|不用)"
_NO_REQUIREMENT = re.compile(
    rf"{_NO_REQUIREMENT_ZH}\s*(?:再\s*)?(?:(?:提供|提交|出具|签署|取得|等待)\s*)?{_PREREQUISITE}"
    rf"|{_PREREQUISITE}\s*{_NO_REQUIREMENT_ZH}\s*(?:提供|提交|出具|签署)"
    rf"|不以\s*{_PREREQUISITE}\s*(?:为|作为)\s*(?:付款|支付|结算)?的?\s*(?:前提|条件)"
    rf"|{_PREREQUISITE}\s*(?:并?非|并?不(?:是|作为))\s*(?:付款|支付|结算)的?\s*(?:前提|条件)"
    rf"|\b(?:no|(?:does|do|did)(?:\s+not|n't)\s+require)\s+(?:(?:an?|any)\s+)?{_PREREQUISITE}"
    rf"|{_PREREQUISITE}\s+(?:is|are)\s+not\s+(?:a\s+)?(?:required|prerequisite)\b"
    rf"|\b(?:is|are)\s+not\s+(?:conditional|contingent|dependent)\s+(?:on|upon)\s+{_PREREQUISITE}",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RiskMatch:
    kind: Literal["contract_expiry", "contract_expiry_review", "acceptance_payment_review"]
    quote: str
    block_index: int
    due_on: date | None = None


def _parse_date(text: str) -> date:
    numbers = list(map(int, re.findall(r"\d+", text)))
    if month := _MONTH_NAME.search(text):
        day, year = numbers
        return date(year, _MONTH_NUMBERS[month[0][:3].lower()], day)
    return date(*numbers)


def _unconditional_term(clause: str) -> str:
    condition = _CONDITIONAL_END.search(clause)
    if not condition:
        return clause
    # A separate obligation (e.g. advance notice) after a fixed Chinese
    # deadline does not qualify it. A trailing "if ..." can qualify it.
    if condition["prefix"]:
        return clause[: condition.start()].rpartition(",")[0]
    return ""


def _relative_expiry(match: re.Match[str]) -> date:
    start = _parse_date(match["start"])
    if match["day"]:
        return start + timedelta(days=int(match["day"]) - 1)
    count = match["count"].replace("两", "二")
    amount = int(count) if count.isdecimal() else "一二三四五六七八九十".index(count) + 1
    months = amount * 12 if match["unit"] == "年" else amount
    years, month = divmod(start.month - 1 + months, 12)
    # An anniversary missing from the target month requires a human check.
    return start.replace(year=start.year + years, month=month + 1)


def _expiry_dates(clause: str, section: str) -> Iterable[date]:
    for match in _RELATIVE_END.finditer(clause):
        try:
            yield _relative_expiry(match)
        except (ValueError, OverflowError):
            continue
    patterns = _EXPIRY_PATTERNS
    if _TERM_HEADING.search(section):
        patterns += _SECTION_EXPIRY
    for pattern in patterns:
        for match in pattern.finditer(clause):
            try:
                expiry = _parse_date(match["date"])
                start = match.groupdict().get("start")
                if start is None or _parse_date(start) <= expiry:
                    yield expiry
            except ValueError:
                continue


def _review_priority(clause: str) -> int:
    # A clause may waive one prerequisite and impose another in the same sentence.
    clause = _NO_REQUIREMENT.sub("", clause)
    payment = bool(_PAYMENT.search(clause))
    if payment and _ACCEPTANCE_TRIGGER.search(clause):
        return 3
    if _MATERIAL.search(clause) and _REQUIREMENT.search(clause):
        if payment:
            return 2
        if _ACCEPTANCE.search(clause):
            return 1
    return 0


def detect_contract_risks(blocks: list[dict]) -> list[RiskMatch]:
    """Separate confirmed deadlines, uncertain terms, and payment review clauses.

    A review identifies a clause to check. The text alone cannot confirm whether its
    prerequisite has been fulfilled or whether an attachment exists elsewhere.
    """
    expiries: dict[date, RiskMatch] = {}
    relative_term = None
    reviews: dict[tuple[str, str], RiskMatch] = {}
    review_priority = 0
    draft = False
    for index, block in enumerate(blocks):
        if block.get("supplemental"):
            continue
        section = unicodedata.normalize("NFKC", block.get("section", ""))
        for text in _CLAUSE.split(block["text"]):
            quote = text.strip()
            if not quote:
                continue
            clause = unicodedata.normalize("NFKC", quote)
            draft = draft or bool(_DRAFT.search(clause))
            # Classify the condition before aggregating any end dates. A
            # conditional expiry cannot invalidate a separate fixed deadline.
            term = _unconditional_term(clause)
            for expires in _expiry_dates(term, section):
                expiries.setdefault(expires, RiskMatch("contract_expiry", quote, index, expires))
            if relative_term is None and _RELATIVE_TERM.search(_CALENDAR_DATE.sub("", term)):
                relative_term = RiskMatch("contract_expiry_review", quote, index)
            priority = _review_priority(clause)
            if priority > review_priority:
                review_priority = priority
                reviews.clear()
            if priority and priority == review_priority:
                key = (section.casefold(), " ".join(clause.casefold().split()))
                reviews.setdefault(key, RiskMatch("acceptance_payment_review", quote, index))
    matches = []
    if not draft:
        if len(expiries) == 1:
            matches.extend(expiries.values())
        elif expiries:
            conflicts = dict.fromkeys(
                RiskMatch("contract_expiry_review", risk.quote, risk.block_index)
                for risk in expiries.values()
            )
            matches.extend(conflicts)
        elif relative_term:
            matches.append(relative_term)
    return matches + list(reviews.values())
