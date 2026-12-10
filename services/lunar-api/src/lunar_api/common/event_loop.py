"""psycopg async sockets require a selector loop on Windows."""

import asyncio


def selector_loop_factory(use_subprocess: bool = False):
    return asyncio.SelectorEventLoop()


def run_async(awaitable):
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(awaitable)
