"""One independent paired worker, with durable reservations before every RPC."""

import asyncio
import copy
import logging
from contextlib import suppress
from uuid import uuid4

from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.evaluation.experiments.checks import evaluate
from lunar_api.loop.evaluation.experiments.client import (
    ExecutorNetworkError,
    ExecutorProtocolError,
    ExecutorRejected,
    OrchestratorClient,
)
from lunar_api.loop.evaluation.experiments.common import (
    LIMITS,
    SCHEMA_VERSION,
    SIDES,
    TERMINAL,
    digest,
    validate_request,
)
from lunar_api.loop.evaluation.experiments.report import summarize
from lunar_api.loop.evaluation.experiments.repository import interrupt_arms
from lunar_api.loop.evaluation.experiments.suite import DATASET_PATH, evaluator_identity, load_dataset
from lunar_api.loop.storage.store import now

logger = logging.getLogger(__name__)


def pending_arm():
    return {'status': 'pending', 'reservedCalls': 0, 'execution': None, 'evaluation': None}


class ExperimentService:
    def __init__(self, repository, client=None, dataset_path=DATASET_PATH):
        self.repository = repository
        self.client = client or OrchestratorClient()
        self.dataset = load_dataset(dataset_path)
        self.dataset_hash = digest(self.dataset)
        self.evaluator = evaluator_identity()
        self.start_lock = asyncio.Lock()
        self.task = None
        self.run_id = None
        self.active_run = None
        self.stop_status = 'interrupted'

    @property
    def running(self):
        return self.task is not None and not self.task.done()

    def dataset_view(self):
        return {**{key: self.dataset[key] for key in ('id', 'title', 'version', 'cases')}, 'hash': self.dataset_hash}

    async def catalog(self):
        try:
            executor = {'online': True, **await self.client.catalog()}
        except ServiceError as error:
            executor = {'online': False, 'error': error.message}
        return {'schemaVersion': SCHEMA_VERSION, 'datasets': [self.dataset_view()], 'evaluator': copy.deepcopy(self.evaluator),
                'executor': executor, 'limits': copy.deepcopy(LIMITS),
                'defaults': {'datasetId': self.dataset['id'], 'baseline': {'modelId': 'current',
                              'prompt': self.dataset['defaults']['baselinePrompt'], 'strategyId': 'direct'},
                             'candidate': {'modelId': 'current', 'prompt': self.dataset['defaults']['candidatePrompt'],
                                           'strategyId': 'direct'}, 'repetitions': 1}}

    async def start(self, body):
        request = validate_request(body)
        request_hash = digest(request)
        async with self.start_lock:
            cached = self.repository.cached(request['requestId'], request_hash)
            if cached is not None:
                return cached
            if self.running:
                raise ServiceError(409, '已有固定评测正在执行。')
            if (request['datasetId'] != self.dataset['id'] or request['datasetHash'] != self.dataset_hash
                    or request['evaluatorFingerprint'] != self.evaluator['fingerprint']):
                raise ServiceError(409, '固定数据集或评测器已变化，请刷新后重新开始。')
            executor = await self.client.catalog()
            if executor['fingerprint'] != request['executorFingerprint']:
                raise ServiceError(409, 'Studio 评测执行器或模型配置已变化，请刷新后重新开始。')
            profiles = {item['id']: item for item in executor['models']}
            strategies = {item['id']: item for item in executor['strategies']}
            variants = {}
            for side in SIDES:
                value = request[side]
                if value['modelId'] not in profiles or value['strategyId'] not in strategies:
                    raise ServiceError(400, '请选择执行器目录提供的模型与策略。')
                if not profiles[value['modelId']]['configured']:
                    raise ServiceError(503, '所选 Studio 模型尚未配置。')
                variants[side] = {**copy.deepcopy(value), 'promptHash': digest(value['prompt']),
                                  'model': copy.deepcopy(profiles[value['modelId']])}
            needed = len(self.dataset['cases']) * request['repetitions'] * sum(strategies[request[side]['strategyId']]['maxCalls'] for side in SIDES)
            if request['maxCalls'] < needed:
                raise ServiceError(400, f'调用预算至少需要 {needed} 次，才能覆盖两臂所有分块与修复的最坏分配。')
            pairs = []
            for repeat in range(request['repetitions']):
                for index, case in enumerate(self.dataset['cases']):
                    pairs.append({'id': f"{case['id']}:r{repeat + 1}", 'caseId': case['id'], 'title': case['title'],
                                  'repeat': repeat + 1, 'inputHash': digest(case['input']), 'input': copy.deepcopy(case['input']),
                                  'order': list(SIDES if (repeat + index) % 2 == 0 else reversed(SIDES)),
                                  'baseline': pending_arm(), 'candidate': pending_arm(),
                                  'comparison': {'status': 'incomplete', 'scoreDelta': None, 'criticalRegressions': []}})
            run = {'schemaVersion': SCHEMA_VERSION, 'id': str(uuid4()), 'requestId': request['requestId'], 'revision': 1,
                   'createdAt': now(), 'status': 'queued', 'stage': '评测已保存，等待执行',
                   'dataset': self.dataset_view(), 'evaluator': copy.deepcopy(self.evaluator), 'executor': copy.deepcopy(executor),
                   **variants, 'repetitions': request['repetitions'],
                   'budget': {'maxCalls': request['maxCalls'], 'knownModelCalls': 0, 'unknownCallUpperBound': 0, 'reservedCalls': 0},
                   'pairs': pairs}
            run['configFingerprint'] = digest({key: run[key] for key in ('dataset', 'evaluator', 'executor', 'baseline', 'candidate', 'repetitions')} | {'maxCalls': request['maxCalls']})
            run['summary'] = summarize(run)
            saved, created = self.repository.begin(run, request_hash)
            if created:
                self.run_id, self.active_run, self.stop_status = run['id'], run, 'interrupted'
                self.task = asyncio.create_task(self.execute(run))
            return saved

    def save(self, run):
        run['summary'] = summarize(run)
        self.repository.save(run)

    async def execute_arm(self, run, pair, side):
        arm, variant = pair[side], run[side]
        allocation = next(item['maxCalls'] for item in run['executor']['strategies'] if item['id'] == variant['strategyId'])
        budget = run['budget']
        if budget['knownModelCalls'] + budget['unknownCallUpperBound'] + budget['reservedCalls'] + allocation > budget['maxCalls']:
            raise ServiceError(409, '评测调用预算已用完，不能再发送模型请求。')
        arm.update(status='running', reservedCalls=allocation)
        budget['reservedCalls'] += allocation
        run['stage'] = f"第 {pair['repeat']} 轮 · {pair['title']} · {side}"
        self.save(run)
        request = {'executionId': f"{run['id']}:{pair['id']}:{side}", 'caseId': pair['caseId'], 'inputHash': pair['inputHash'],
                   'expectedExecutorFingerprint': run['executor']['fingerprint'],
                   'expectedModelFingerprint': variant['model']['fingerprint'], 'input': copy.deepcopy(pair['input']),
                   'variant': {key: variant[key] for key in ('modelId', 'prompt', 'strategyId')}, 'maxCalls': allocation}
        try:
            execution = await self.client.execute(request)
        except ExecutorNetworkError as error:
            budget['reservedCalls'] -= allocation
            budget['unknownCallUpperBound'] += allocation
            arm.update(status='failed', error={'code': error.code, 'message': error.message})
            self.save(run)
            return
        except ExecutorRejected as error:
            budget['reservedCalls'] -= allocation
            if error.uncertain:
                budget['unknownCallUpperBound'] += allocation
            arm.update(status='failed', error={'code': 'executor-outcome-unknown' if error.uncertain else 'executor-preflight-rejected',
                                               'message': f'{error.code}: {error.message}'})
            self.save(run)
            raise
        except ExecutorProtocolError as error:
            budget['reservedCalls'] -= allocation
            budget['unknownCallUpperBound'] += allocation
            arm.update(status='failed', execution=error.execution, error={'code': error.code, 'message': error.message})
            self.save(run)
            raise
        budget['reservedCalls'] -= allocation
        budget['knownModelCalls'] += execution['metrics']['modelCalls']
        arm['execution'] = copy.deepcopy(execution)
        if execution['status'] == 'completed':
            rules = next(case['checks'] for case in run['dataset']['cases'] if case['id'] == pair['caseId'])
            arm.update(status='completed', evaluation=evaluate(execution['summary'], rules))
        else:
            arm.update(status='failed', error=copy.deepcopy(execution.get('error') or {'code': 'model-failed', 'message': '模型未生成完整摘要。'}))
        self.save(run)
        if execution.get('error', {}).get('code') == 'evaluation-identity-changed':
            raise ExecutorRejected(409, 'evaluation-identity-changed', '执行器在模型调用期间变化，评测已中止。')

    async def execute(self, run):
        try:
            run.update(status='running', startedAt=now(), stage='固定配对评测开始')
            self.save(run)
            for pair in run['pairs']:
                for side in pair['order']:
                    await self.execute_arm(run, pair, side)
            run.update(status='completed', finishedAt=now(), stage='固定配对执行完成；请查看检查与证据')
            self.save(run)
        except asyncio.CancelledError:
            self.finish_interruption(run, self.stop_status)
            raise
        except (ServiceError, ValueError, TypeError, KeyError) as error:
            interrupt_arms(run, 'interrupted')
            run.update(status='failed', finishedAt=now(), stage='评测执行中止',
                       error={'code': getattr(error, 'code', 'evaluation-failed'),
                              'message': error.message if isinstance(error, ServiceError) else '执行证据或本地检查失败；已保存部分结果。'})
            self.save(run)
        except Exception:
            logger.exception('Unexpected evaluation worker failure')
            interrupt_arms(run, 'interrupted')
            run.update(status='failed', finishedAt=now(), stage='评测执行中止',
                       error={'code': 'evaluation-internal-error', 'message': '评测出现内部错误；已保留部分证据，不会发布配置。'})
            self.save(run)

    def finish_interruption(self, run, status):
        if self.repository.detail(run['id'])['status'] in TERMINAL:
            return
        interrupt_arms(run, status)
        run.update(status=status, finishedAt=now(), stage='用户取消评测' if status == 'cancelled' else '服务关闭，评测已中断',
                   error={'code': 'user-cancelled' if status == 'cancelled' else 'service-interrupted',
                          'message': '已保留部分结果与未知调用上限，不会自动重新执行。'})
        self.save(run)

    async def cancel(self, identifier):
        run = self.repository.detail(identifier)
        if run['status'] in TERMINAL:
            return run
        if not self.running or self.run_id != identifier:
            raise ServiceError(409, '此评测不在当前进程执行，请重启以标记中断状态。')
        self.stop_status = 'cancelled'
        self.task.cancel()
        with suppress(asyncio.CancelledError):
            await self.task
        self.finish_interruption(self.active_run, 'cancelled')
        return self.repository.detail(identifier)

    async def close(self):
        if self.running:
            self.stop_status = 'interrupted'
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
            self.finish_interruption(self.active_run, 'interrupted')
