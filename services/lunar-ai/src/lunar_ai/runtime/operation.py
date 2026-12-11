"""Separate RPC input validation from execution."""

from functools import partial


def rpc_operation(validate_payload):
    """Validate input once and prepare a call that can run after streaming starts."""

    def operation(handler):
        def prepare(payload, context):
            return partial(handler, validate_payload(payload, context), context)

        async def execute(payload, context):
            run = prepare(payload, context)
            return await run()

        execute.prepare_stream = prepare
        return execute

    return operation
