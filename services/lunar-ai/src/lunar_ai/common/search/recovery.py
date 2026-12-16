"""Shared bilingual query terms for business-continuity targets."""

import re
import unicodedata

_RTO_TERMS = ("recovery time objective", "rto", "恢复时间目标", "故障恢复时限")
_RPO_TERMS = ("recovery point objective", "rpo", "恢复点目标", "可容忍的数据丢失时间")
_RECOVERY_TERMS = ("disaster recovery", "recovery time objective", "灾难恢复", "恢复时间目标")

_RTO = re.compile(
    r"\b(?:rto|recovery time objective)\b|恢复时间(?:目标|指标)|故障恢复时限|"
    r"(?:业务|服务|系统)(?:恢复|重启|复原)(?:目标|时限|期限|所需时间)"
)
_RPO = re.compile(
    r"\b(?:rpo|recovery point objective)\b|恢复点(?:目标|指标)|"
    r"数据(?:副本)?(?:可容忍|容忍|允许|最多可|最多|可接受)(?:的)?(?:丢失|损失)|"
    r"(?:可容忍|允许|可接受)(?:的)?数据(?:副本)?(?:丢失|损失)"
)
_RECOVERY = re.compile(r"\bdisaster recovery\b|灾[难害]恢复|灾备恢复")
_NO_ENGLISH = re.compile(
    r"(?:不要|不用|无需|不需要|排除)(?:使用|引用|查找)?\s*(?:英文|英语)|"
    r"(?:只|仅)(?:查找|查询|查|使用|引用|看)?\s*中文"
)
_COMPARISON = re.compile(
    r"(?:对比|比较)\s*([^。！？?!；;\n]{4,100}?)\s*(?:以及|和|与|跟)\s*([^。！？?!；;\n]{4,100})|"
    r"\bcompare\s+([^.!?;\n]{4,100}?)\s+(?:with|and|versus|vs\.?)\s+([^.!?;\n]{4,100})",
    re.IGNORECASE,
)


def comparison_query_parts(question: str) -> tuple[str, ...]:
    """Extract the two sides of an explicit bounded comparison."""
    match = _COMPARISON.search(question[:640])
    return tuple(part for part in match.groups() if part) if match else ()


def recovery_evidence_groups(question: str) -> tuple[tuple[str, ...], ...]:
    """Keep independently requested time and data-loss objectives separate."""
    text = unicodedata.normalize("NFKC", question).casefold()
    groups = tuple(
        terms for marker, terms in ((_RTO, _RTO_TERMS), (_RPO, _RPO_TERMS)) if marker.search(text)
    )
    if not groups and _RECOVERY.search(text):
        groups = (_RECOVERY_TERMS,)
    if groups and _NO_ENGLISH.search(text):
        groups = tuple(tuple(term for term in group if not term.isascii()) for group in groups)
    return groups
