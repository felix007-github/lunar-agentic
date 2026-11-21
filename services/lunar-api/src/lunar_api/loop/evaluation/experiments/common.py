import hashlib
import json

from lunar_api.loop.core.protocol import ServiceError

SCHEMA_VERSION = 'agent-evaluation/v1'
TERMINAL = {'completed', 'failed', 'cancelled', 'interrupted'}
SIDES = ('baseline', 'candidate')
LIMITS = {'maxCalls': 160, 'maxRepetitions': 3, 'maxPromptChars': 1600}


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode('utf-8')).hexdigest()


def fields(value, required):
    if not isinstance(value, dict) or set(value) != set(required):
        raise ServiceError(400, '评测请求字段不符合协议。')


def text(value, maximum=256):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ServiceError(400, '评测请求的文本字段无效。')


def integer(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ServiceError(400, '评测次数或调用预算无效。')


def validate_request(value):
    fields(value, {'requestId', 'datasetId', 'datasetHash', 'evaluatorFingerprint', 'executorFingerprint',
                   'baseline', 'candidate', 'repetitions', 'maxCalls'})
    for key in ('requestId', 'datasetId', 'datasetHash', 'evaluatorFingerprint', 'executorFingerprint'):
        text(value[key])
    for side in SIDES:
        fields(value[side], {'modelId', 'prompt', 'strategyId'})
        text(value[side]['modelId'])
        text(value[side]['strategyId'])
        text(value[side]['prompt'], LIMITS['maxPromptChars'])
    integer(value['repetitions'], 1, LIMITS['maxRepetitions'])
    integer(value['maxCalls'], 1, LIMITS['maxCalls'])
    try:
        return json.loads(encode(value))
    except (TypeError, ValueError, UnicodeError) as error:
        raise ServiceError(400, '评测请求必须是有效 JSON。') from error
