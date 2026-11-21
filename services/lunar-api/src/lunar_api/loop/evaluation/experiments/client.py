"""Local Orchestrator boundary; no model credentials or alternate endpoints in requests."""

import copy
import hashlib
import re

import asyncio

from lunar_api.loop.core.protocol import ServiceError


class ExecutorNetworkError(ServiceError):
    def __init__(self):
        super().__init__(503, '无法连接 Studio 评测执行器，实际调用结果未知。')
        self.code = 'executor-unavailable'


class ExecutorRejected(ServiceError):
    def __init__(self, status, code, message):
        super().__init__(status, message)
        self.code = code
        self.uncertain = status >= 500 and status != 503


class ExecutorProtocolError(ServiceError):
    def __init__(self, message='Studio 执行证据格式不完整或身份不一致。', execution=None):
        super().__init__(409, message)
        self.code = 'executor-evidence-mismatch'
        self.execution = execution


def fingerprint(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def number(value):
    return type(value) in (int, float) and 0 <= value < float('inf')


def count(value):
    return type(value) is int and value >= 0


def validate_catalog(value):
    try:
        if (value['schemaVersion'] != 'studio-evaluator/v1' or not fingerprint(value['fingerprint'])
                or not isinstance(value['models'], list) or not value['models']
                or not isinstance(value['strategies'], list) or not value['strategies']
                or value['maxPromptChars'] != 1600 or value['timeoutSeconds'] != 120
                or value['parameters'] != {'transportRetries': 0, 'temperature': None, 'seed': None}):
            raise ValueError
        for model in value['models']:
            if (any(not isinstance(model[key], str) or not model[key] for key in ('id', 'label', 'model', 'revision'))
                    or type(model['configured']) is not bool or not fingerprint(model['fingerprint'])):
                raise ValueError
        for strategy in value['strategies']:
            if strategy['id'] not in ('direct', 'map_reduce') or strategy['maxCalls'] != {'direct': 3, 'map_reduce': 9}[strategy['id']]:
                raise ValueError
        if (len({item['id'] for item in value['models']}) != len(value['models'])
                or len({item['id'] for item in value['strategies']}) != len(value['strategies'])):
            raise ValueError
        return copy.deepcopy(value)
    except (KeyError, TypeError, ValueError) as error:
        raise ServiceError(502, 'Studio 评测能力目录不符合协议。') from error


def validate_execution(value, request):
    try:
        if (not isinstance(value, dict) or value['status'] not in ('completed', 'failed')
                or not isinstance(value['attempts'], list) or not isinstance(value['metrics'], dict)):
            raise ValueError
        metrics = value['metrics']
        if (not count(metrics['modelCalls']) or metrics['modelCalls'] > request['maxCalls']
                or len(value['attempts']) != metrics['modelCalls'] or not number(metrics['elapsedMs'])
                or metrics['cost'] is not None):
            raise ValueError
        for key in ('inputTokens', 'outputTokens', 'totalTokens'):
            if metrics[key] is not None and not count(metrics[key]):
                raise ValueError
        for index, attempt in enumerate(value['attempts'], 1):
            if (type(attempt['index']) is not int or attempt['index'] != index or not isinstance(attempt['stage'], str)
                    or not isinstance(attempt['status'], str) or not isinstance(attempt['startedAt'], str)
                    or not number(attempt['elapsedMs']) or not isinstance(attempt['messages'], list)):
                raise ValueError
            if any(not isinstance(message, dict) or set(message) != {'role', 'content'}
                   or not isinstance(message['role'], str) or not isinstance(message['content'], str)
                   for message in attempt['messages']):
                raise ValueError
            output = attempt['output']
            if output is not None and (not isinstance(output['text'], str) or type(output['truncated']) is not bool
                                       or not count(output['originalCharacters']) or not fingerprint(output['sha256'])):
                raise ValueError
            if output is not None:
                if output['originalCharacters'] < len(output['text']):
                    raise ValueError
                if not output['truncated'] and (output['originalCharacters'] != len(output['text'])
                                               or hashlib.sha256(output['text'].encode()).hexdigest() != output['sha256']):
                    raise ValueError
            usage = attempt['usage']
            if usage is not None and any(not count(usage[key]) for key in ('inputTokens', 'outputTokens', 'totalTokens')):
                raise ValueError
        if value['status'] == 'completed':
            summary = value['summary']
            if (not isinstance(summary, dict) or not isinstance(summary['overview'], str)
                    or not isinstance(summary['keyPoints'], list) or any(not isinstance(item, str) for item in summary['keyPoints'])
                    or ('title' in summary and not isinstance(summary['title'], str))):
                raise ValueError
        elif value['summary'] is not None:
            raise ValueError
        if 'error' in value and (not isinstance(value['error'], dict)
                                 or any(not isinstance(value['error'].get(key), str) for key in ('code', 'message'))):
            raise ValueError
    except (KeyError, TypeError, ValueError) as error:
        raise ExecutorProtocolError() from error
    expected = {'executionId': request['executionId'], 'caseId': request['caseId'], 'inputHash': request['inputHash'],
                'executorFingerprint': request['expectedExecutorFingerprint'], 'modelFingerprint': request['expectedModelFingerprint']}
    if any(value.get(key) != item for key, item in expected.items()):
        raise ExecutorProtocolError(execution=copy.deepcopy(value))
    return value


class OrchestratorClient:
    """Validate local Studio executor evidence without an internal HTTP hop."""

    def __init__(self, executor=None):
        self.executor = executor
        self.url = 'in-process:studio'

    async def request(self, path, body=None):
        if self.executor is None:
            raise ExecutorRejected(503, 'executor-unconfigured', 'Studio 评测执行器尚未组合。')
        from lunar_api.studio.core.errors import ServiceError as StudioError
        try:
            async with asyncio.timeout(5 if body is None else 130):
                return await (self.executor.catalog() if body is None else self.executor.execute(body))
        except StudioError as error:
            raise ExecutorRejected(error.status, error.code, error.message) from error
        except TimeoutError as error:
            raise ExecutorNetworkError() from error

    async def catalog(self):
        return validate_catalog(await self.request('/catalog'))

    async def execute(self, body):
        return validate_execution(await self.request('/execute', body), body)
