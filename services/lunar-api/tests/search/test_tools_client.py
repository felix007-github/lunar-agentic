"""Cancellation remains cancellation across SDK setup and cleanup failures."""

import asyncio
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace

import anyio

from lunar_api.search.infrastructure.tools_client import ToolsClient, ToolsUnavailable


class ToolsClientCancellationTests(unittest.IsolatedAsyncioTestCase):
    async def test_caller_cancellation_during_setup_survives_sdk_exception_groups(self):
        for phase in ("connect", "manifest"):
            with self.subTest(phase=phase):
                entered, closed = asyncio.Event(), asyncio.Event()
                attempts, bodies = [], []

                async def interrupted_setup():
                    attempts.append(phase)
                    entered.set()
                    try:
                        await asyncio.Event().wait()
                    except asyncio.CancelledError:
                        # An SDK background task can fail while cancellation
                        # closes its streams, replacing the exposed exception.
                        raise ExceptionGroup(
                            "SDK setup cleanup", [anyio.BrokenResourceError()]
                        ) from None

                async def read_resource(*_args, **_kwargs):
                    await interrupted_setup()

                @asynccontextmanager
                async def transport():
                    try:
                        if phase == "connect":
                            await interrupted_setup()
                        yield SimpleNamespace(read_resource=read_resource)
                    finally:
                        closed.set()

                async def consume():
                    async with ToolsClient(client_factory=transport).session():
                        bodies.append("entered")

                worker = asyncio.create_task(consume())
                try:
                    await asyncio.wait_for(entered.wait(), 2)
                    worker.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await worker
                finally:
                    if not worker.done():
                        worker.cancel()
                    await asyncio.gather(worker, return_exceptions=True)
                self.assertTrue(closed.is_set())
                self.assertEqual(attempts, [phase])
                self.assertEqual(bodies, [])

    async def test_setup_transport_failure_without_caller_cancel_remains_unavailable(self):
        @asynccontextmanager
        async def transport():
            raise ExceptionGroup("SDK connection failure", [anyio.BrokenResourceError()])
            yield

        with self.assertRaises(ToolsUnavailable):
            async with ToolsClient(client_factory=transport).session():
                self.fail("A failed connection cannot enter the execution body")
