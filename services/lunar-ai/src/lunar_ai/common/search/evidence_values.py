"""Check explicit business values against the evidence cited for one claim.

This is a deterministic consistency check, not a semantic entailment score. The
original quotes, block identifiers and document versions are checked separately.
"""

import re
import unicodedata
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from operator import itemgetter

_HAN = str.maketrans(
    "〇两兩壹贰貳叁參肆伍陆陸柒捌玖拾佰仟萬億點", "零二二一二二三三四五六六七八九十百千万亿点"
)
_DIGITS = "零一二三四五六七八九"
_PLACES = {"十": 10, "百": 100, "千": 1000, "万": 10_000, "亿": 100_000_000}
_CHARS = _DIGITS + "".join(_PLACES)
_SMALL = dict(
    enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen".split()
    )
)
_TENS = dict(
    zip(
        range(20, 100, 10),
        "twenty thirty forty fifty sixty seventy eighty ninety".split(),
        strict=True,
    )
)
_WORDS = {word: number for number, word in (_SMALL | _TENS).items()}
_ONES = "|".join(_SMALL[i] for i in range(1, 10))
_PAIR = rf"(?:{'|'.join(_TENS.values())})(?:[ -](?:{_ONES}))?|{'|'.join(_SMALL.values())}"
_TRIPLE = rf"(?:(?:{_ONES}) hundred(?: (?:and )?(?:{_PAIR}))?|{_PAIR})"
_ENGLISH = rf"{_TRIPLE}(?: thousand(?: (?:and )?{_TRIPLE})?)?(?![a-z])"
_ARABIC = r"[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
# Do not backtrack from a complete number such as "twenty-four" to the range 20–4.
_NUMBER = rf"(?>{_ARABIC}|[{_CHARS}]+(?:点[{_DIGITS}]+)?|{_ENGLISH})"
_SCALES = {**_PLACES, "thousand": 1000, "million": 10**6, "billion": 10**9}
_SCALE = "|".join(_SCALES)

_PREFIXES = {
    "人民币": "cny",
    "人民幣": "cny",
    "rmb": "cny",
    "cny": "cny",
    "¥": "cny",
    "usd": "usd",
    "us$": "usd",
    "$": "usd",
    "eur": "eur",
    "€": "eur",
    "gbp": "gbp",
    "£": "gbp",
    "百分之": "percent",
}
_UNITS = {
    "percent": r"%|percent|per cent",
    "cny": r"人民币|人民幣|元|圆|圓|rmb|cny|yuan",
    "usd": r"美元|美金|usd|us dollars?|dollars?",
    "eur": r"欧元|歐元|eur|euros?",
    "gbp": r"英镑|英鎊|gbp|pounds?",
    "business_days": r"工作日|营业日|business[- ]days?|working[- ]days?",
    "days": r"自然日|日历日|天|日|calendar[- ]days?|days?",
    "weeks": r"周|週|星期|weeks?",
    "months": r"月|months?",
    "years": r"年|years?",
    "hours": r"小时|小時|钟头|hours?|hrs?|h",
    "minutes": r"分钟|分鐘|minutes?|mins?",
    "seconds": r"秒|seconds?|secs?",
    "records": r"份|records?",
    "payments": r"(?:期|笔|筆|次)\s*(?:付款|支付|给付|结算|付清)|instal{1,2}ments?|payments?",
    "times": r"次|遍|times?",
}
_CONVERSIONS = {
    "hours": ("seconds", 3600),
    "minutes": ("seconds", 60),
    "weeks": ("days", 7),
    "years": ("months", 12),
}
_PREFIX = "|".join(map(re.escape, _PREFIXES))
_SUFFIX = "|".join(f"(?P<{unit}>{pattern})" for unit, pattern in _UNITS.items())
_MEASURE = re.compile(
    rf"(?<![a-z0-9.{_CHARS}])(?:(?P<prefix>{_PREFIX})\s*)?"
    rf"(?:(?P<lower>{_NUMBER})(?:\s*(?P<lower_scale>{_SCALE}))?\s*(?:[-–—~至到]|\bto\b)\s*)?"
    rf"(?P<number>{_NUMBER})(?:\s*(?P<scale>{_SCALE}))?"
    rf"(?:\s*(?:-\s*)?(?:[个個]\s*)?(?:{_SUFFIX}))?(?![a-z0-9])"
)
_MONTHS = {
    month: index
    for index, month in enumerate(
        (
            "january february march april may june july august september october november december"
        ).split(),
        1,
    )
}
_MONTHS.update({name[:3]: number for name, number in _MONTHS.items()})
_MONTHS["sept"] = 9
_MONTH = rf"(?:{'|'.join(_MONTHS)})"
_MONTH_PERIOD = re.compile(rf"\b({_MONTH})\.(?= \d)")
_DATE = re.compile(
    rf"(?<![0-9{_DIGITS}])(?:"
    r"(?P<iso>[0-9]{4} *[-/.] *[0-9]{1,2} *[-/.] *[0-9]{1,2})|"
    r"(?P<slash>\d{1,2}/\d{1,2}/\d{4})|"
    rf"(?P<han>(?:[0-9{_DIGITS}]{{4}} *年 *)?"
    rf"[0-9{_CHARS}]{{1,3}} *月 *[0-9{_CHARS}]{{1,3}} *[日号])|"
    rf"(?P<year>[0-9{_DIGITS}]{{4}}) *年(?: *(?P<month>[0-9{_CHARS}]{{1,3}}) *月)?|"
    rf"(?P<english>(?:{_MONTH} \d{{1,2}}|\d{{1,2}} {_MONTH}),? \d{{4}})"
    r")(?!\d)"
)
_CLAUSE = re.compile(r"[。！!；;？?\n]|\.(?=\s|$)|,(?!\s*[0-9])")
_LABEL = re.compile(
    r"(?P<total>(?:总价|总金额|合同金额|价款合计)(?!的)|total (?:price|amount|fee))|"
    r"(?P<initial>首付(?:款)?|首期|首款|预付款|项目启动款?|"
    r"down payment|advance payment|first payment)|"
    r"(?P<final>尾款|余款|餘款|final payment|remaining balance)|"
    r"(?P<acceptance>验收款|项目验收|验收后付款|acceptance payment)|"
    r"(?P<rto>恢复时间|故障恢复时限|recovery time objective|(?<![a-z])rto(?![a-z]))|"
    r"(?P<rpo>恢复点|recovery point objective|(?<![a-z])rpo(?![a-z]))|"
    r"(?P<signed>签署|签订|签约|signature date|signed on)|"
    r"(?P<effective>生效|effective date|takes? effect)|"
    r"(?P<expiry>到期|有效期至|expir(?:es?|y date|ation date))"
)
_DATE_LABELS = {"signed", "effective", "expiry"}
_NEGATED = re.compile(r"(?:\bnot|并非|不是|不为)\s*[\"“]?\s*$")
_AMOUNT = re.compile(r"(?:金额|价款|总价|首付款|尾款|amount|price) *(?:为|是|:|is)? *$")
_CURRENCIES = {"cny", "usd", "gbp", "eur"}


def _number(value: str) -> Decimal:
    if len(value) > 80 or sum(c.isdigit() or c in _DIGITS for c in value) > 18:
        raise ValueError("Quantity outside supported precision")
    if value[0] in "+-0123456789":
        return Decimal(value.replace(",", ""))
    group = total = 0
    if value[0].isascii():
        for word in value.replace("-", " ").split():
            if word == "hundred":
                group *= 100
            elif word == "thousand":
                total, group = group * 1000, 0
            elif word != "and":
                group += _WORDS[word]
        return Decimal(total + group)
    integer, _, fraction = value.partition("点")
    digit = 0
    for char in integer:
        if char in _DIGITS:
            digit = digit * 10 + _DIGITS.index(char)
        elif (place := _PLACES[char]) < 10_000:
            group += (digit or 1) * place
            digit = 0
        else:
            total += (group + digit or 1) * place
            group = digit = 0
    decimals = "".join(str(_DIGITS.index(c)) for c in fraction)
    return Decimal(f"{total + group + digit}.{decimals}")


def _date(match):
    if match["iso"]:
        year, month, day = map(int, re.split(r"[-/.]", match[0]))
    elif match["slash"]:
        month, day, year = map(int, match[0].split("/"))
        if 1 <= month <= 12 and 1 <= day <= 12 and month != day:
            return match[0]  # Ambiguous month-first or day-first date. Require exact text.
        if month > 12:
            month, day = day, month
    elif match["han"]:
        parts = re.split(r"[年月]", match[0][:-1].replace(" ", ""))
        year, month, day = (int(_number(n)) for n in (["2000"] + parts)[-3:])
        if len(parts) == 2:
            date(year, month, day)
            return month, day
    elif match["year"]:
        year = int(_number(match["year"]))
        if not match["month"]:
            return year
        month = int(_number(match["month"]))
        date(year, month, 1)
        return year, month, None
    else:
        left, right, year = match[0].replace(".", "").replace(",", "").split()
        if left.isdigit():
            left, right = right, left
        month, day, year = _MONTHS[left], int(right), int(year)
    return date(year, month, day)


def _facts(clause):
    # Remove calendar dates before looking for durations such as 10 months or 10 days.
    for match in _DATE.finditer(clause):
        try:
            yield match.start(), "date", _date(match)
        except ValueError:
            yield match.start(), "invalid", None
    remaining = _DATE.sub(lambda m: " " * len(m[0]), clause)
    for match in _MEASURE.finditer(remaining):
        suffix = match.lastgroup if match.lastgroup in _UNITS else None
        unit = _PREFIXES.get(match["prefix"], suffix)
        if unit is None:
            # An unlabelled integer can be a clause number, list marker or document ID.
            if match["scale"] in ("万", "亿") or match["number"].endswith(("万", "亿")):
                unit = "cny"
            elif _AMOUNT.search(clause, max(0, match.start() - 25), match.start()):
                unit = "amount"
            else:
                continue
        if (
            unit in ("records", "times", "payments")
            and match.start()
            and clause[match.start() - 1] == "第"
        ):
            continue
        if unit == "records" and match[0] == "一份" and "共" not in clause:
            continue  # An indefinite article, such as “这是一份合同”.
        if suffix and suffix != unit:
            yield match.start(), "invalid", None
            continue
        unit, factor = _CONVERSIONS.get(unit, (unit, 1))
        try:
            scale = _SCALES.get(match["scale"], 1)
            value = _number(match["number"]) * factor * scale
            if lower := match["lower"]:
                value = _number(lower) * factor * _SCALES.get(match["lower_scale"], scale), value
        except (ValueError, ArithmeticError):
            yield match.start(), "invalid", None
            continue
        yield match.start(), unit, value


def _measurements(text, section=""):
    text = unicodedata.normalize("NFKC", text).casefold().translate(_HAN)
    text = re.sub(r"[^\S\n]+", " ", text.replace("*", "").replace("\x60", ""))
    text = _MONTH_PERIOD.sub(r"\1", text)
    headings = {label.lastgroup for label in _LABEL.finditer(section.casefold())}
    for clause in _CLAUSE.split(text):
        labels = {True: [], False: []}
        for label in _LABEL.finditer(clause):
            labels[label.lastgroup in _DATE_LABELS].append((label.end(), label.lastgroup))
        for position, unit, value in _facts(clause):
            is_date = unit == "date"
            if nearby := labels[is_date]:
                index = bisect_right(nearby, position, key=itemgetter(0))
                label = nearby[max(0, index - 1)][1]
            else:
                choices = [s for s in headings if (s in _DATE_LABELS) == is_date]
                label = choices[0] if len(choices) == 1 else None
            negated = bool(_NEGATED.search(clause, max(0, position - 25), position))
            yield (unit, value, negated), label


def has_supported_values(conclusion: str, sources: Iterable[Mapping[str, str]]) -> bool:
    """An explicit value must occur with a compatible unit and role in this claim's quotes."""
    sources = tuple(sources)
    for source in sources:
        if conclusion == source["text"]:
            return True
        if title := source.get("title"):
            conclusion = conclusion.replace(f"《{title}》", "")
    claims = set(_measurements(conclusion))
    if not claims:
        return True
    evidence = defaultdict(set)
    for source in sources:
        section = source.get("section")
        for fact, label in _measurements(
            source["text"], section if isinstance(section, str) else ""
        ):
            unit, value, negated = fact
            if unit == "invalid":
                continue
            evidence[fact].add(label)
            # A full date can support a coarser claim. The reverse is unsafe.
            if isinstance(value, date):
                evidence[unit, value.year, negated].add(label)
                evidence[unit, (value.year, value.month, None), negated].add(label)
                evidence[unit, (value.month, value.day), negated].add(label)
            if unit in _CURRENCIES:
                evidence["amount", value, negated].add(label)
    for fact, label in claims:
        roles = evidence.get(fact)
        if not roles or (label and None not in roles and label not in roles):
            return False
    return True
