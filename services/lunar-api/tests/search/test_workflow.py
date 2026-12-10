from tests.search import recorded_executions
import asyncio
import copy
import json
import unittest
from importlib.metadata import version
from uuid import uuid4

from lunar_api.api.search.chat_stream import chat_response
from lunar_api.common.errors import ServiceError
from lunar_api.search.infrastructure.tools_client import ToolsClient
from lunar_api.search.services.agent import SearchAgent
from lunar_api.search.services.chat import ChatAgent
from lunar_api.search.services.tools import BASE_SKILL, task_for
from tests.search import test_agent as fixtures
from tests.search.tools_service import ToolsServer


def scoped_skill():
    skill = copy.deepcopy(BASE_SKILL)
    skill['steps'][0]['bindConstraints'] = True
    return skill


def summary_for(messages):
    documents = json.loads(messages[-1]['content'])['documents']
    return json.dumps({
        'conclusion': '根据本轮合成资料整理。',
        'points': [
            {'text': document['text'], 'citationIds': [document['id']]}
            for document in documents
        ],
        'limitations': '仅为合成资料检索演示。',
    }, ensure_ascii=False)


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        fixtures.ensure_tools()

    async def test_scope_check_obeys_skill_order_and_filters_opened_sources(self):
        for before_open in (True, False):
            with self.subTest(before_open=before_open):
                skill = copy.deepcopy(BASE_SKILL)
                skill['steps'].insert(1 if before_open else 2, {'tool': 'check_scope'})

                async def unexpected_call(_messages):
                    self.fail('资料被范围检查排除后不应调用模型。')

                result = await SearchAgent().execute(task_for('ny-delivery'), skill, unexpected_call)
                trace = result['trace']
                self.assertEqual([step['kind'] for step in trace], [
                    step['tool'] for step in skill['steps']
                ])
                selected = [document['id'] for document in trace[0]['output']['documents']]
                self.assertTrue(selected)
                opened = next(step for step in trace if step['kind'] == 'open_documents')
                checked = next(step for step in trace if step['kind'] == 'check_scope')
                self.assertEqual(checked['output']['rejectedIds'], selected)
                self.assertEqual(opened['input']['documentIds'], [] if before_open else selected)
                self.assertEqual(result['sources'], [])
                self.assertEqual(result['calls'], 0)
                self.assertEqual(trace[-1]['status'], 'skipped')

    async def test_empty_retrieval_skips_model_and_preserves_summary_and_evaluation(self):
        completed_steps = []

        async def on_step(step):
            completed_steps.append((step['kind'], step['status']))

        async def unexpected_call(_messages):
            self.fail('空检索不应调用总结模型。')

        result = await SearchAgent().execute(
            task_for('ma-empty'), scoped_skill(), unexpected_call, on_step=on_step,
        )
        self.assertEqual(result['sources'], [])
        self.assertEqual(result['summary']['points'], [])
        self.assertEqual(result['calls'], 0)
        self.assertIsNone(result['raw'])
        self.assertEqual(result['trace'][-1]['kind'], 'compose_summary')
        self.assertEqual(result['trace'][-1]['status'], 'skipped')
        self.assertFalse(result['trace'][-1]['input']['modelCalled'])
        self.assertTrue(result['evaluation']['passed'])
        self.assertEqual(completed_steps[-1], ('compose_summary', 'skipped'))

    async def test_empty_remote_catalog_returns_no_sources_without_calling_model(self):
        server = ToolsServer(control={'empty': True}).start()
        self.addCleanup(server.close)

        async def unexpected_call(_messages):
            self.fail('未配置任何检索资料时不应调用总结模型。')

        result = await SearchAgent(tools_client=ToolsClient(url=server.url)).execute(
            task_for('ny-delivery'), scoped_skill(), unexpected_call,
        )
        self.assertEqual(result['sources'], [])
        self.assertEqual(result['summary']['points'], [])
        self.assertEqual(result['calls'], 0)
        self.assertTrue(result['evaluation']['passed'])
        self.assertNotIn('合成资料库', result['summary']['conclusion'])
        self.assertIn('空结果', result['summary']['limitations'])
        self.assertEqual([call['operation'] for call in server.calls()], ['search'])

    async def test_records_actual_messages_after_call_mutates_history_in_place(self):
        received = []
        frozen_prefix = [
            {'role': 'system', 'content': '保留原请求总结指令。'},
            {'role': 'user', 'content': '请保持简短。'},
        ]

        async def call(messages):
            messages[:] = [*copy.deepcopy(frozen_prefix), messages[-1]]
            received.append(copy.deepcopy(messages))
            return summary_for(messages)

        result = await SearchAgent().execute(task_for('nj-payment'), scoped_skill(), call)
        self.assertEqual(len(received), 1)
        self.assertEqual(result['messages'], received[0])
        self.assertEqual(result['trace'][-1]['input']['messages'], received[0])
        self.assertEqual(result['messages'][:-1], frozen_prefix)
        self.assertTrue(result['evaluation']['passed'])
        self.assertEqual(result['execution'], {
            'engine': 'langgraph', 'graph': 'legal-search/v1', 'version': version('langgraph'),
        })
        json.dumps(result, ensure_ascii=False)

    async def test_step_callbacks_arrive_before_model_and_tools_callback_runs_once(self):
        events = []
        aggregate = []
        entered_model = asyncio.Event()
        release_model = asyncio.Event()

        async def on_step(step):
            events.append(step['kind'])

        async def on_tools(sources, trace):
            aggregate.append((copy.deepcopy(sources), copy.deepcopy(trace)))
            events.append('tools_ready')

        async def call(messages):
            events.append('model_started')
            entered_model.set()
            await release_model.wait()
            return summary_for(messages)

        running = asyncio.create_task(SearchAgent().execute(
            task_for('ny-delivery'), scoped_skill(), call, on_tools=on_tools, on_step=on_step,
        ))
        try:
            await asyncio.wait_for(entered_model.wait(), 5)
            self.assertEqual(events, [
                'search_documents', 'open_documents', 'tools_ready', 'model_started',
            ])
            self.assertEqual(len(aggregate), 1)
            self.assertEqual([step['kind'] for step in aggregate[0][1]], [
                'search_documents', 'open_documents',
            ])
            self.assertEqual(len(aggregate[0][0]), 1)
            self.assertFalse(running.done())
            release_model.set()
            result = await asyncio.wait_for(running, 5)
        finally:
            if not running.done():
                running.cancel()
            await asyncio.gather(running, return_exceptions=True)
        self.assertEqual(events[-1], 'compose_summary')
        self.assertEqual(len(aggregate), 1)
        self.assertEqual(result['sources'], aggregate[0][0])

    async def test_concurrent_runs_on_one_agent_keep_inputs_callbacks_and_traces_isolated(self):
        agent = SearchAgent()
        both_started = asyncio.Event()
        release_models = asyncio.Event()
        calls = []
        steps = {'ca-delivery': [], 'nj-payment': []}

        async def execute(identifier):
            async def on_step(step):
                steps[identifier].append(copy.deepcopy(step))

            async def call(messages):
                calls.append((identifier, copy.deepcopy(messages)))
                if len(calls) == 2:
                    both_started.set()
                await release_models.wait()
                return summary_for(messages)

            return await agent.execute(task_for(identifier), scoped_skill(), call, on_step=on_step)

        running = [asyncio.create_task(execute(identifier)) for identifier in steps]
        try:
            await asyncio.wait_for(both_started.wait(), 5)
            release_models.set()
            results = await asyncio.wait_for(asyncio.gather(*running), 5)
        finally:
            for task in running:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*running, return_exceptions=True)
        self.assertNotEqual(results[0]['id'], results[1]['id'])
        for identifier, result in zip(steps, results):
            with self.subTest(identifier=identifier):
                self.assertEqual(result['task'], task_for(identifier))
                self.assertEqual(result['trace'], steps[identifier])
                self.assertTrue(result['sources'])
                self.assertTrue(all(
                    source['jurisdiction'] == result['task']['jurisdiction']
                    and source['topic'] == result['task']['topic']
                    for source in result['sources']
                ))
                sent = next(messages for name, messages in calls if name == identifier)
                self.assertEqual(result['messages'], sent)
                self.assertTrue(result['evaluation']['passed'])
                json.dumps(result, ensure_ascii=False)

    async def test_cancelling_actual_run_cleans_up_model_and_agent_can_run_again(self):
        agent = SearchAgent()
        entered_model = asyncio.Event()
        cleaned_up = asyncio.Event()
        blocked = asyncio.Event()
        completed_steps = []
        calls = 0

        async def on_step(step):
            completed_steps.append(step['kind'])

        async def call(_messages):
            nonlocal calls
            calls += 1
            entered_model.set()
            try:
                await blocked.wait()
            finally:
                cleaned_up.set()

        running = asyncio.create_task(agent.execute(
            task_for('ca-delivery'), scoped_skill(), call, on_step=on_step,
        ))
        try:
            await asyncio.wait_for(entered_model.wait(), 5)
            running.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(running, 5)
        finally:
            if not running.done():
                running.cancel()
            await asyncio.gather(running, return_exceptions=True)
        self.assertTrue(cleaned_up.is_set())
        self.assertEqual(calls, 1)
        self.assertEqual(completed_steps, ['search_documents', 'open_documents'])

        async def healthy_call(messages):
            return summary_for(messages)

        result = await asyncio.wait_for(agent.execute(
            task_for('nj-payment'), scoped_skill(), healthy_call,
        ), 5)
        self.assertTrue(result['evaluation']['passed'])
        self.assertEqual(completed_steps, ['search_documents', 'open_documents'])

    async def test_failed_model_is_not_retried(self):
        calls = 0
        completed_steps = []

        async def on_step(step):
            completed_steps.append(step['kind'])

        async def fail(_messages):
            nonlocal calls
            calls += 1
            raise ServiceError(502, '测试模型失败。')

        with self.assertRaises(ServiceError) as raised:
            await SearchAgent().execute(task_for('ny-delivery'), scoped_skill(), fail, on_step=on_step)
        self.assertEqual(raised.exception.status, 502)
        self.assertEqual(calls, 1)
        self.assertEqual(completed_steps, ['search_documents', 'open_documents'])

    async def test_invalid_skill_is_rejected_before_accessing_tools_or_callbacks(self):
        class ForbiddenTools:
            def __getattr__(self, name):
                raise AssertionError(f'非法 skill 不应访问工具：{name}')

        agent = SearchAgent()
        agent.tools_client = ForbiddenTools()
        skill = copy.deepcopy(BASE_SKILL)
        skill['steps'][1] = {'tool': 'execute_python'}

        async def forbidden(*_args):
            self.fail('非法 skill 不应调用模型或回调。')

        with self.assertRaises(ServiceError) as raised:
            await agent.execute(task_for('ny-delivery'), skill, forbidden,
                                on_tools=forbidden, on_step=forbidden)
        self.assertEqual(raised.exception.status, 400)


class WorkflowChatTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.BusinessTests.asyncSetUp
    asyncTearDown = fixtures.BusinessTests.asyncTearDown

    async def test_summary_failure_persists_completed_tools_and_execution_metadata(self):
        complete = self.provider.complete
        summary_inputs = []

        async def invalid_summary(messages):
            if '意图路由器' in messages[0]['content']:
                return await complete(messages)
            summary_inputs.append(copy.deepcopy(messages))
            return 'invalid graph summary'

        self.provider.complete = invalid_summary
        chat = self.repository.create_conversation()
        response = await self.client.post('/api/legal/chat', json={
            'conversationId': chat['id'], 'requestId': str(uuid4()),
            'message': '纽约州2024年以后的合同交付资料。',
        })
        self.assertEqual(response.status_code, 502)
        record = recorded_executions(self.repository)[0]
        self.assertEqual([step['kind'] for step in record['trace']], [
            'understand_question', 'search_documents', 'open_documents',
            'summary_attempt', 'execution_error',
        ])
        self.assertTrue(record['trace'][2]['output']['documents'])
        self.assertEqual(record['trace'][-2]['input']['messages'], summary_inputs[0])
        self.assertEqual(record['trace'][-2]['output']['raw'], 'invalid graph summary')
        self.assertEqual(record['execution'], {
            'engine': 'langgraph', 'graph': 'legal-search/v1', 'version': version('langgraph'),
        })
        self.assertEqual(record['traceCoverage'], 'partial')
        self.assertEqual(record['calls'], 2)
        self.assertEqual(self.repository.conversation(chat['id'])['messages'][-1]['status'], 'failed')

    async def test_disconnect_during_graph_summary_closes_model_and_keeps_partial_evidence(self):
        closed = asyncio.Event()
        blocked = asyncio.Event()

        async def stream(messages):
            if '意图路由器' in messages[0]['content']:
                yield await self.provider.complete(messages)
                return
            try:
                yield '{"conclusion":"图内正在生成'
                await blocked.wait()
                yield '完成","points":[],"limitations":"演示资料"}'
            finally:
                closed.set()

        self.provider.stream = stream
        chat = self.repository.create_conversation()
        lock = asyncio.Lock()
        worker = ChatAgent(SearchAgent(), self.repository, self.provider,
                           lambda: {'model': 'test'}, 'test', 'test')
        response = await chat_response(worker, lock, chat['id'],
                                       '纽约州2024年以后的合同交付资料。', str(uuid4()), BASE_SKILL)
        iterator = response.body_iterator
        try:
            for _ in range(20):
                chunk = await asyncio.wait_for(anext(iterator), 5)
                if 'event: delta' in chunk:
                    self.assertIn('图内正在生成', chunk)
                    break
            else:
                self.fail('图内总结尚未结束时应已发出回答片段。')
            self.assertTrue(lock.locked())
            self.assertFalse(closed.is_set())
        finally:
            await iterator.aclose()

        self.assertTrue(closed.is_set())
        self.assertFalse(lock.locked())
        record = recorded_executions(self.repository)[0]
        self.assertEqual(record['traceCoverage'], 'partial')
        self.assertEqual(record['execution']['engine'], 'langgraph')
        self.assertEqual([step['kind'] for step in record['trace']], [
            'understand_question', 'search_documents', 'open_documents',
            'summary_attempt', 'execution_error',
        ])
        self.assertTrue(record['trace'][2]['output']['documents'])
        self.assertIn('图内正在生成', record['trace'][-2]['output']['raw'])
        self.assertTrue(record['trace'][-2]['output']['partial'])
        self.assertEqual(self.repository.conversation(chat['id'])['messages'][-1]['status'], 'failed')
