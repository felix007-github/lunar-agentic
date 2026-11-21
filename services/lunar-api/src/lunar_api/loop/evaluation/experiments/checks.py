"""Explainable signals on fixed public cases, not an LLM or factual truth judge."""

import re
from decimal import Decimal

EVALUATOR_VERSION = 'studio-summary-checks-2026-11-19.1'
HAN = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]')
DATES = re.compile(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)')
AMOUNT = r'[-+]?\d[\d,]*(?:\.\d+)?'
CURRENCY = re.compile(r'(?:\bUSD\s*|\$\s*)(' + AMOUNT + r')|(' + AMOUNT + r')\s*USD\b', re.IGNORECASE)


def evaluate(summary, rules):
    overview = summary.get('overview')
    points = summary.get('keyPoints')
    title = summary.get('title', '')
    structure = (isinstance(overview, str) and bool(overview.strip()) and isinstance(points, list)
                 and bool(points) and all(isinstance(item, str) and item.strip() for item in points)
                 and isinstance(title, str))
    content = '\n'.join([title if isinstance(title, str) else '', overview if isinstance(overview, str) else '',
                         *[item for item in points if isinstance(item, str)]]) if isinstance(points, list) else ''
    lowered = content.casefold()
    checks = [
        {'id': 'summary.structure', 'label': '摘要结构完整且内容非空', 'passed': bool(structure), 'critical': True,
         'evidence': {'overviewPresent': bool(overview), 'keyPointCount': len(points) if isinstance(points, list) else None}},
        {'id': 'summary.english', 'label': '摘要未出现汉字', 'passed': HAN.search(content) is None, 'critical': True,
         'evidence': {'hanCharacters': sorted(set(HAN.findall(content)))}},
        {'id': 'summary.length', 'label': '摘要未超过现有输出契约的长度限制',
         'passed': bool(structure and len(overview) <= 4000 and len(points) <= 12 and len(title) <= 200
                        and all(len(item) <= 1000 for item in points)), 'critical': True,
         'evidence': {'overviewCharacters': len(overview) if isinstance(overview, str) else None,
                      'keyPointCount': len(points) if isinstance(points, list) else None}},
    ]
    for rule in rules:
        kind = rule['type']
        if kind == 'contains_any':
            matched = [term for term in rule['terms'] if term.casefold() in lowered]
            passed, evidence = bool(matched), {'matchedTerms': matched}
        elif kind == 'contains_all_groups':
            matched = [[term for term in group if term.casefold() in lowered] for group in rule['groups']]
            passed, evidence = all(matched), {'matchedGroups': matched}
        elif kind == 'iso_date_boundary':
            found = sorted(set(DATES.findall(content)))
            unsupported = sorted(set(found) - set(rule['allowed']))
            passed, evidence = not unsupported, {'observed': found, 'allowed': rule['allowed'], 'unsupported': unsupported}
        elif kind == 'currency_boundary':
            found = {Decimal((first or second).replace(',', '')) for first, second in CURRENCY.findall(content)}
            allowed = {Decimal(str(item)) for item in rule['allowed']}
            passed = found <= allowed
            evidence = {'observed': sorted(str(item) for item in found),
                        'allowed': sorted(str(item) for item in allowed),
                        'unsupported': sorted(str(item) for item in found - allowed)}
        else:
            raise ValueError('Unsupported fixed evaluation check')
        checks.append({'id': rule['id'], 'label': rule['label'], 'passed': bool(passed),
                       'critical': rule['critical'], 'evidence': evidence})
    return {'passed': all(item['passed'] for item in checks),
            'score': round(100 * sum(item['passed'] for item in checks) / len(checks), 2), 'checks': checks}


def comparison(pair):
    before, after = pair['baseline'], pair['candidate']
    if any(arm['status'] != 'completed' or arm['evaluation'] is None for arm in (before, after)):
        return {'status': 'incomplete', 'scoreDelta': None, 'criticalRegressions': []}
    previous = {item['id']: item for item in before['evaluation']['checks']}
    critical = [item['id'] for item in after['evaluation']['checks']
                if item['critical'] and previous[item['id']]['passed'] and not item['passed']]
    delta = round(after['evaluation']['score'] - before['evaluation']['score'], 2)
    status = 'regressed' if critical or delta < 0 else 'improved' if delta > 0 else 'tied'
    return {'status': status, 'scoreDelta': delta, 'criticalRegressions': critical}
