"""psycopg async sockets require a selector loop on Windows."""

import asyncio


def selector_loop_factory(use_subprocess: bool = False):
    return asyncio.SelectorEventLoop()
