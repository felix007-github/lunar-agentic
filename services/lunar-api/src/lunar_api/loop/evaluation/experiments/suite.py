import hashlib
import json
import platform
from decimal import __libmpdec_version__
from pathlib import Path

import lunar_gateway

from lunar_api.loop.evaluation.experiments import checks
from lunar_api.loop.evaluation.experiments.common import digest

DATASET_PATH = Path(__file__).with_name('datasets') / 'studio-summary-v1.json'


def load_dataset(path=DATASET_PATH):
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    if (value.get('schemaVersion') != 'agent-evaluation-dataset/v1' or value.get('id') != 'studio-summary-v1'
            or value.get('application') != 'studio' or not isinstance(value.get('cases'), list)
            or len(value['cases']) != 4):
        raise ValueError('Invalid bundled evaluation dataset')
    ids = set()
    for case in value['cases']:
        if case['id'] in ids or set(case) != {'id', 'title', 'input', 'checks'}:
            raise ValueError('Invalid or repeated evaluation case')
        ids.add(case['id'])
        check_ids = set()
        for rule in case['checks']:
            if rule['id'] in check_ids or rule['id'].startswith('summary.'):
                raise ValueError('Repeated or reserved evaluation check identifier')
            check_ids.add(rule['id'])
            if rule['type'] not in ('contains_any', 'contains_all_groups', 'iso_date_boundary', 'currency_boundary'):
                raise ValueError('Unsupported fixed evaluation check')
    return value


def evaluator_identity():
    # The evaluator only uses Python's stdlib; include those implementation
    # versions as well as the actual checks and canonical encoding code.
    from lunar_api.loop.evaluation.experiments import common, report
    source = b'\n'.join(Path(module.__file__).read_bytes().replace(b'\r\n', b'\n') for module in (checks, common, report))
    dependencies = digest({'python': platform.python_version(), 'decimal': __libmpdec_version__,
                           'gateway': lunar_gateway.implementation_fingerprint()}).encode()
    return {'version': checks.EVALUATOR_VERSION, 'fingerprint': hashlib.sha256(source + dependencies).hexdigest()}
