"""Executor persistence tests with fake models and a real loopback MCP Tools process."""

import asyncio
import copy
import json
import shutil
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
from time import monotonic
from unittest.mock import patch
from uuid import uuid4

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from tests.database import checkpoint_target

from lunar_api.common.errors import ServiceError
from lunar_api.search.services.agent import SearchAgent
from lunar_api.search.services.tools import BASE_SKILL, LegalTools, task_for
from tests.search.tools_service import ensure_tools


def scoped_skill():
    skill = copy.deepcopy(BASE_SKILL)
    skill['steps'][0]['bindConstraints'] = True
    return skill


def summary_for(messages):
    documents = json.loads(messages[-1]['content'])['documents']
    return json.dumps({
        'conclusion': '根据已保存的本轮资料整理。',
        'points': [
            {'text': document['text'], 'citationIds': [document['id']]}
            for document in documents
        ],
        'limitations': '仅为合成资料检索演示。',
    }, ensure_ascii=False)


class CheckpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ensure_tools()
        self.root = Path(__file__).resolve().parents[1] / '.cache' / 'tests'
        self.directory = self.root / str(uuid4())
        self.directory.mkdir(parents=True)
        self.addCleanup(self.cleanup_directory)
        self.path = checkpoint_target(self.directory)

    def cleanup_directory(self):
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    async def test_reopened_agent_resumes_failed_summary_without_repeating_tools(self):
        task = task_for('ny-delivery')
        skill = scoped_skill()
        first_calls = []

        async def interrupted_summary(messages):
            first_calls.append(copy.deepcopy(messages))
            raise RuntimeError('planned summary interruption')

        first = SearchAgent(checkpoint_path=self.path)
        with self.assertRaisesRegex(RuntimeError, 'planned summary interruption'):
            await first.execute(task, skill, interrupted_summary, run_id='resume-summary')

        saved = await first.snapshot('resume-summary')
        self.assertIsNotNone(saved)
        self.assertEqual(saved.next, ('compose_summary',))
        self.assertEqual([step['kind'] for step in saved.values['trace']], [
            'search_documents', 'open_documents',
        ])
        self.assertEqual(len(first_calls), 1)
        resumed_calls = []

        async def successful_summary(messages):
            resumed_calls.append(copy.deepcopy(messages))
            return summary_for(messages)

        reopened = SearchAgent(checkpoint_path=self.path)
        with patch.object(LegalTools, 'execute_step', side_effect=AssertionError(
            'Committed tool nodes must not run again on resume.'
        )):
            result = await reopened.execute(
                task, skill, successful_summary, run_id='resume-summary', resume=True,
            )

        self.assertEqual(len(resumed_calls), 1)
        self.assertEqual(resumed_calls[0], first_calls[0])
        self.assertEqual(result['id'], 'resume-summary')
        self.assertTrue(result['evaluation']['passed'])
        self.assertEqual([step['kind'] for step in result['trace']], [
            'search_documents', 'open_documents', 'compose_summary',
        ])
        self.assertEqual((await reopened.snapshot('resume-summary')).next, ())

    async def test_completed_checkpoint_returns_saved_result_without_model_or_tools(self):
        task = task_for('nj-payment')
        skill = scoped_skill()
        model_calls = 0

        async def call(messages):
            nonlocal model_calls
            model_calls += 1
            return summary_for(messages)

        original = await SearchAgent(checkpoint_path=self.path).execute(
            task, skill, call, run_id='already-complete',
        )
        self.assertEqual(model_calls, 1)

        async def forbidden_call(_messages):
            self.fail('A complete checkpoint must not call the model again.')

        reopened = SearchAgent(checkpoint_path=self.path)
        with patch.object(LegalTools, 'execute_step', side_effect=AssertionError(
            'A complete checkpoint must not execute tools again.'
        )):
            result = await reopened.execute(
                task, skill, forbidden_call, run_id='already-complete', resume=True,
            )
        self.assertEqual(result['id'], original['id'])
        for key in ('task', 'skillId', 'sources', 'trace', 'messages', 'raw', 'summary', 'evaluation'):
            with self.subTest(key=key):
                self.assertEqual(result[key], original[key])

    async def test_prepared_run_without_checkpoint_starts_from_frozen_inputs(self):
        agent = SearchAgent(checkpoint_path=self.path)
        self.assertIsNone(await agent.snapshot('prepared-run'))
        task = task_for('ca-delivery')
        skill = scoped_skill()
        calls = []

        async def call(messages):
            calls.append(copy.deepcopy(messages))
            return summary_for(messages)

        result = await agent.execute(task, skill, call, run_id='prepared-run', resume=True)
        self.assertEqual(result['id'], 'prepared-run')
        self.assertEqual(result['task'], task)
        self.assertEqual(len(calls), 1)
        self.assertTrue(result['evaluation']['passed'])
        self.assertEqual((await agent.snapshot('prepared-run')).next, ())
        self.assertIsNone(await agent.snapshot('unknown-thread-in-existing-database'))

    async def test_input_checkpoint_before_step_zero_can_resume_unstarted_tools(self):
        original_aput = AsyncPostgresSaver.aput
        task = task_for('ny-delivery')
        skill = scoped_skill()

        for crash_window in ('after-input', 'before-step-zero'):
            with self.subTest(crash_window=crash_window):
                run_id = 'input-only-' + crash_window

                async def interrupted_put(saver, config, checkpoint, metadata, new_versions):
                    if crash_window == 'before-step-zero' and metadata.get('step') == 0:
                        raise RuntimeError('planned crash before first tool')
                    result = await original_aput(saver, config, checkpoint, metadata, new_versions)
                    if crash_window == 'after-input' and metadata.get('step') == -1:
                        raise RuntimeError('planned crash before first tool')
                    return result

                async def forbidden_call(_messages):
                    self.fail('The model must not run before the step zero checkpoint.')

                first = SearchAgent(checkpoint_path=self.path)
                with patch.object(AsyncPostgresSaver, 'aput', interrupted_put), patch.object(
                    LegalTools, 'execute_step', side_effect=AssertionError(
                        'No tool may run before the step zero checkpoint is committed.'
                    ),
                ):
                    with self.assertRaisesRegex(RuntimeError, 'planned crash before first tool'):
                        await first.execute(task, skill, forbidden_call, run_id=run_id)

                reopened = SearchAgent(checkpoint_path=self.path)
                snapshot = await reopened.snapshot(run_id)
                self.assertIsNotNone(snapshot)
                self.assertEqual(snapshot.metadata['step'], -1)
                self.assertNotIn('summary', snapshot.values)
                with self.assertRaises(ServiceError) as mismatch:
                    await reopened.execute(
                        task_for('nj-payment'), skill, forbidden_call, run_id=run_id, resume=True,
                    )
                self.assertEqual(mismatch.exception.status, 409)
                calls = []

                async def call(messages):
                    self.assertIn('总结器', messages[0]['content'])
                    calls.append(copy.deepcopy(messages))
                    return summary_for(messages)

                with patch.object(LegalTools, 'execute_step', autospec=True, side_effect=LegalTools.execute_step) as tools:
                    result = await reopened.execute(task, skill, call, run_id=run_id, resume=True)
                self.assertEqual(tools.call_count, 2)
                self.assertEqual(len(calls), 1)
                self.assertEqual(result['id'], run_id)
                self.assertTrue(result['evaluation']['passed'])
                self.assertEqual((await reopened.snapshot(run_id)).next, ())

    async def test_different_run_ids_keep_unfinished_and_complete_state_separate(self):
        first_task = task_for('ny-delivery')
        second_task = task_for('nj-payment')
        agent = SearchAgent(checkpoint_path=self.path)

        async def fail(_messages):
            raise RuntimeError('first run remains unfinished')

        with self.assertRaisesRegex(RuntimeError, 'first run remains unfinished'):
            await agent.execute(first_task, scoped_skill(), fail, run_id='first-run')

        async def call(messages):
            return summary_for(messages)

        second = await agent.execute(second_task, scoped_skill(), call, run_id='second-run')
        reopened = SearchAgent(checkpoint_path=self.path)
        self.assertEqual((await reopened.snapshot('first-run')).next, ('compose_summary',))
        self.assertEqual((await reopened.snapshot('second-run')).next, ())
        first = await reopened.execute(
            first_task, scoped_skill(), call, run_id='first-run', resume=True,
        )
        for result, expected in ((first, first_task), (second, second_task)):
            self.assertEqual(result['task'], expected)
            self.assertTrue(result['sources'])
            self.assertTrue(all(
                source['jurisdiction'] == expected['jurisdiction']
                for source in result['sources']
            ))
            self.assertTrue(result['evaluation']['passed'])
            snapshot = await reopened.snapshot(result['id'])
            self.assertEqual(snapshot.values['task'], expected)
            self.assertEqual(snapshot.values['summary'], result['summary'])
        self.assertNotEqual(first['id'], second['id'])

    async def test_checkpoint_state_is_json_data_without_runtime_callbacks(self):
        agent = SearchAgent(checkpoint_path=self.path)
        callback_context = object()
        steps = []
        aggregates = []

        async def call(messages):
            self.assertIsNotNone(callback_context)
            return summary_for(messages)

        async def on_step(step):
            steps.append(step['kind'])

        async def on_tools(sources, trace):
            aggregates.append((sources, trace))

        await agent.execute(
            task_for('ny-delivery'), scoped_skill(), call,
            on_tools=on_tools, on_step=on_step, run_id='json-state',
        )
        saved = await SearchAgent(checkpoint_path=self.path).snapshot('json-state')
        self.assertIsNotNone(saved)
        self.assertEqual(json.loads(json.dumps(saved.values)), saved.values)
        for key in ('call', 'on_tools', 'on_step', 'tools', 'context'):
            self.assertNotIn(key, saved.values)
        self.assertEqual(steps, ['search_documents', 'open_documents', 'compose_summary'])
        self.assertEqual(len(aggregates), 1)

    async def test_process_kill_preserves_committed_tools_for_a_new_agent(self):
        # Killing the interpreter skips graph/provider finally blocks. This is
        # intentionally different from raising or propagating CancelledError.
        script = textwrap.dedent('''
            import asyncio
            import copy
            import sys
            from pathlib import Path
            import os
            from lunar_api.common.event_loop import run_async
            from lunar_api.search.storage.checkpoints import PostgresCheckpointTarget
            from lunar_api.search.services.agent import SearchAgent
            from lunar_api.search.services.tools import BASE_SKILL, task_for

            async def main():
                skill = copy.deepcopy(BASE_SKILL)
                skill['steps'][0]['bindConstraints'] = True
                async def blocked_model(_messages):
                    Path(sys.argv[2]).write_text('summary-node-entered', encoding='utf-8')
                    await asyncio.Event().wait()
                await SearchAgent(checkpoint_path=PostgresCheckpointTarget(os.environ["TEST_DATABASE_URL"], sys.argv[1])).execute(
                    task_for('ny-delivery'), skill, blocked_model, run_id='killed-run',
                )

            run_async(main())
        ''')
        ready_path = self.directory / 'summary.ready'
        log_path = self.directory / 'worker.log'
        # Files avoid Windows named-pipe restrictions while keeping a real,
        # separately killable interpreter and an observable durable boundary.
        with log_path.open('wb') as output:
            process = subprocess.Popen(
                [sys.executable, '-B', '-c', script, self.path.schema, str(ready_path)],
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            try:
                deadline = monotonic() + 20
                while not ready_path.exists() and process.poll() is None and monotonic() < deadline:
                    await asyncio.sleep(.02)
                if not ready_path.exists():
                    self.fail(f'Checkpoint worker did not reach summary: {log_path.read_text(errors="replace")}')
                process.kill()
                await asyncio.to_thread(process.wait, timeout=10)
                self.assertNotEqual(process.returncode, 0)
            finally:
                if process.poll() is None:
                    process.kill()
                    await asyncio.to_thread(process.wait, timeout=10)

        reopened = SearchAgent(checkpoint_path=self.path)
        snapshot = await reopened.snapshot('killed-run')
        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot.next, ('compose_summary',))
        self.assertEqual([step['kind'] for step in snapshot.values['trace']], [
            'search_documents', 'open_documents',
        ])
        resumed_calls = []

        async def call(messages):
            resumed_calls.append(copy.deepcopy(messages))
            return summary_for(messages)

        with patch.object(LegalTools, 'execute_step', side_effect=AssertionError(
            'Tools committed before process kill must not run during recovery.'
        )):
            result = await reopened.execute(
                task_for('ny-delivery'), scoped_skill(), call,
                run_id='killed-run', resume=True,
            )
        self.assertEqual(result['id'], 'killed-run')
        self.assertEqual(len(resumed_calls), 1)
        self.assertTrue(result['evaluation']['passed'])
        self.assertEqual((await reopened.snapshot('killed-run')).next, ())
