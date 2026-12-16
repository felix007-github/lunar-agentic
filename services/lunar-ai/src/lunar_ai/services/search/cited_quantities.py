"""Check explicit quantities in a model summary against verbatim cited text."""

import re
import unicodedata
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal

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
_WORDS = {word: value for value, word in (_SMALL | _TENS).items()}
_ONE_TO_NINE = "|".join(_SMALL[value] for value in range(1, 10))
_UNDER_HUNDRED = (
    rf"(?:{'|'.join(_TENS.values())})(?:[ -](?:{_ONE_TO_NINE}))?|{'|'.join(_SMALL.values())}"
)
_HUNDREDS = rf"(?:{_ONE_TO_NINE}) hundred(?: (?:and )?(?:{_UNDER_HUNDRED}))?"
_UNDER_THOUSAND = rf"(?:{_HUNDREDS}|{_UNDER_HUNDRED})"
_ENGLISH_NUMBER = rf"{_UNDER_THOUSAND}(?: thousand(?: (?:and )?{_UNDER_THOUSAND})?)?"

_HAN_DIGITS = {char: number for number, char in enumerate("零一二三四五六七八九")}
_HAN_DIGITS.update({"〇": 0, "两": 2, "兩": 2})
_HAN_PLACES = {
    "十": 10,
    "百": 100,
    "千": 1000,
    "万": 10000,
    "萬": 10000,
    "亿": 100000000,
    "億": 100000000,
}
_HAN_NUMBER_CHARS = "".join(_HAN_DIGITS) + "".join(_HAN_PLACES)
_HAN_NUMBER = f"[{_HAN_NUMBER_CHARS}]+"
_DECIMAL = r"[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
_NUMBER = rf"(?:{_DECIMAL}|{_ENGLISH_NUMBER}|{_HAN_NUMBER})"
_SCALES = {
    "thousand": 1000,
    "million": 1000000,
    "billion": 1000000000,
    "万": 10000,
    "萬": 10000,
    "亿": 100000000,
    "億": 100000000,
}
_SCALE = "|".join(_SCALES)
_RANGE = r"\s*(?:[-–—~至到]|\bto\b)\s*"

# Keep business days, calendar periods and currencies distinct. Seconds, minutes and hours
# have exact conversions, so translated or re-expressed durations compare consistently.
_UNITS = {
    "seconds": (1, "秒|seconds?|secs?"),
    "minutes": (60, "分钟|minutes?|mins?"),
    "hours": (3600, "小时|小時|钟头|鐘頭|hours?|hrs?|h"),
    "days": (1, "自然日|日历日|天|日|calendar[- ]days?|days?"),
    "business-days": (1, "工作日|营业日|business[- ]days?|working[- ]days?"),
    "weeks": (1, "周|週|星期|weeks?"),
    "months": (1, "个月|個月|月|months?"),
    "years": (1, "年|years?"),
    "percent": (1, "%|percent|per cent"),
    "payments": (1, "期付款|笔付款|筆付款|installments?|instalments?|payments?"),
    "times": (1, "次|遍|times?"),
    "cny": (1, "人民币|人民幣|元|圆|圓|rmb|cny|yuan"),
    "usd": (1, "美元|美金|usd|us dollars?|dollars?"),
    "eur": (1, "欧元|歐元|eur|euros?"),
    "gbp": (1, "英镑|英鎊|gbp|pounds?"),
}
_SUFFIX = "|".join(
    f"(?P<{unit.replace('-', '_')}>{pattern})" for unit, (_, pattern) in _UNITS.items()
)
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
_PREFIX = "|".join(re.escape(key) for key in _PREFIXES)
_MEASURE = re.compile(
    rf"(?<![0-9a-z.{_HAN_NUMBER_CHARS}])"
    rf"(?:(?P<prefix>{_PREFIX})\s*)?"
    rf"(?:(?P<lower>{_NUMBER})(?:\s*(?P<lower_scale>{_SCALE}))?{_RANGE})?"
    rf"(?P<quantity>{_NUMBER})(?:\s*(?P<scale>{_SCALE}))?"
    rf"(?(prefix)|\s*-?\s*(?:[个個]\s*)?(?:{_SUFFIX}))(?![0-9a-z])"
)
_FULL_DATE = re.compile(
    r"(?<![0-9])([0-9]{4})\s*[-/年]\s*([0-9]{1,2})\s*[-/月]\s*([0-9]{1,2})(?![0-9])(?:\s*日)?"
)
_SLASH_DATE = re.compile(
    r"(?<![0-9])(?P<first>[0-9]{1,2})/(?P<second>[0-9]{1,2})/(?P<year>[0-9]{4})(?![0-9])"
)
_MONTHS = {
    name: number
    for number, name in enumerate(
        (
            "january february march april may june july august september october november december"
        ).split(),
        1,
    )
}
_MONTHS.update({name[:3]: number for name, number in _MONTHS.items()})
_MONTHS["sept"] = 9
_MONTH_NAMES = "|".join(_MONTHS)
_MONTH_PERIOD = re.compile(rf"\b({_MONTH_NAMES})\.(?=\s+[0-9])")
_MONTH_FIRST = re.compile(
    rf"\b(?P<month>{_MONTH_NAMES}) (?P<day>[0-9]{{1,2}}),?\s+(?P<year>[0-9]{{4}})\b"
)
_DAY_FIRST = re.compile(
    rf"\b(?P<day>[0-9]{{1,2}}) (?P<month>{_MONTH_NAMES}) (?P<year>[0-9]{{4}})\b"
)
_CLAUSE = re.compile(r"[。！!；;？?\n]|\.(?=\s|$)|,(?!\s*[0-9])")
_NEGATION = re.compile(r"(?:\b(?:not|isn't|aren't|wasn't)|并非|不是)\s*[\"“「『]?\s*$")
_SUBJECT = re.compile(
    r"(?P<rto>\b(?:rto|recovery time objective)\b|恢复时间(?:目标|指标)?|故障恢复时限)|"
    r"(?P<rpo>\b(?:rpo|recovery point objective)\b|恢复点(?:目标|指标)?|可容忍的数据丢失时间)|"
    r"(?P<initial>\b(?:first (?:payment|instal{1,2}ment)|down payment|advance payment)\b|"
    r"首付(?:款)?|首期(?:付款|支付)|预付款)|"
    r"(?P<final>\b(?:final (?:payment|instal{1,2}ment)|remaining balance|balance payment)\b|"
    r"尾款|余款|餘款)|"
    r"(?P<effective>\b(?:effective date|takes? effect|(?:contract|agreement) starts?)\b|"
    r"生效(?:日[期]?)?)|"
    r"(?P<expiry>\b(?:expiry date|expiration date|expires?)\b|到期(?:日[期]?)?)"
)
_DATE_SUBJECTS = {"effective", "expiry"}


def _han_value(text):
    if all(char in _HAN_DIGITS for char in text):
        return Decimal("".join(str(_HAN_DIGITS[char]) for char in text))
    digit = group = value = 0
    for char in text:
        if char in _HAN_DIGITS:
            digit = _HAN_DIGITS[char]
        elif (place := _HAN_PLACES[char]) < 10000:
            group += (digit or 1) * place
            digit = 0
        else:
            value += (group + digit or 1) * place
            group = digit = 0
    return value + group + digit


def _value(text):
    if re.fullmatch(_DECIMAL, text):
        return Decimal(text.replace(",", ""))
    if re.fullmatch(_HAN_NUMBER, text):
        return Decimal(_han_value(text))
    value = group = 0
    for word in text.replace("-", " ").split():
        if word == "hundred":
            group *= 100
        elif word == "thousand":
            value += group * 1000
            group = 0
        elif word != "and":
            group += _WORDS[word]
    return Decimal(value + group)


def _facts(clause):
    dates = [
        match
        for pattern in (_FULL_DATE, _SLASH_DATE, _MONTH_FIRST, _DAY_FIRST)
        for match in pattern.finditer(clause)
    ]
    for match in dates:
        try:
            if match.re is _FULL_DATE:
                year, month, day = map(int, match.groups())
            elif match.re is _SLASH_DATE:
                month, day, year = map(int, match.groups())
                if 1 <= month <= 12 and 1 <= day <= 12 and month != day:
                    yield ("ambiguous-date", (month, day, year)), match.start()
                    continue
                if month > 12:
                    day, month = month, day
            else:
                year, day = int(match["year"]), int(match["day"])
                month = _MONTHS[match["month"]]
            yield ("date", date(year, month, day)), match.start()
        except ValueError:
            # An impossible date cannot match a valid date in the evidence.
            yield ("invalid-date", match.group()), match.start()
    for match in _MEASURE.finditer(clause):
        if any(match.start() < item.end() and match.end() > item.start() for item in dates):
            continue
        unit = _PREFIXES[match["prefix"]] if match["prefix"] else match.lastgroup.replace("_", "-")
        conversion = _UNITS[unit][0]
        scale = _SCALES.get(match["scale"], 1)
        if unit in ("seconds", "minutes", "hours"):
            unit = "duration"
        value = _value(match["quantity"]) * conversion * scale
        if lower := match["lower"]:
            lower_scale = _SCALES.get(match["lower_scale"], scale)
            value = (_value(lower) * conversion * lower_scale, value)
        yield (unit, value), match.start()


def _measurements(text, section=""):
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("*", "").replace("`", "")
    normalized = _MONTH_PERIOD.sub(r"\1", normalized)
    section_matches = {match.lastgroup for match in _SUBJECT.finditer(section.casefold())}
    for clause in _CLAUSE.split(normalized):
        matches = list(_SUBJECT.finditer(clause))
        for fact, position in _facts(clause):
            is_date = fact[0].endswith("date")
            subjects = [
                match for match in matches if (match.lastgroup in _DATE_SUBJECTS) == is_date
            ]
            if subjects:
                preceding = [subject for subject in subjects if subject.end() <= position]
                subject = (preceding[-1] if preceding else subjects[0]).lastgroup
            else:
                section_subjects = {
                    name for name in section_matches if (name in _DATE_SUBJECTS) == is_date
                }
                subject = next(iter(section_subjects)) if len(section_subjects) == 1 else None
            yield fact, subject, bool(_NEGATION.search(clause[:position]))


def has_supported_values(conclusion: str, sources: Iterable[Mapping[str, str]]) -> bool:
    """Check explicit values and their recognized labels against cited text and sections."""
    evidence = set()
    for source in sources:
        quote = source["text"]
        if conclusion == quote:
            return True
        evidence.update(_measurements(quote, source.get("section") or ""))
        # A marked source title is metadata, even when its name contains a date.
        if title := source.get("title"):
            for before, after in (("《", "》"), ("“", "”"), ("「", "」"), ("『", "』"), ('"', '"')):
                conclusion = conclusion.replace(before + title + after, " ")

    values = {(fact, negated) for fact, _, negated in evidence}
    for fact, subject, negated in _measurements(conclusion):
        if (fact, negated) not in values or (subject and (fact, subject, negated) not in evidence):
            return False
    return True
