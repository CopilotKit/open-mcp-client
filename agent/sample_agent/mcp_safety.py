"""Sanitize the complete MCP operation, including background SDK readers.

The context travels with SDK tasks and threads, but never covers model calls.
Do not catch errors around the entire ReAct invocation: model failures must
retain their own diagnostics.
"""

import asyncio
import logging
from contextvars import ContextVar
from functools import partial, wraps

from langchain_core.tools import ToolException

_mcp_operation = ContextVar("mcp_operation", default=False)
_upstream_prefixes = ("mcp", "langchain_mcp_adapters", "httpx", "httpx2", "httpcore", "httpcore2", "httpx_sse")


class MCPOperationError(RuntimeError):
    def __init__(self):
        super().__init__("MCP operation failed.")


# A parent logger's filter does not filter child records. Filter at creation so
# upstream exception records cannot reach any handler (including tracing and
# handlers installed later). Chain the existing factory; change only MCP/HTTP
# diagnostics created in an MCP operation's context, including SDK child tasks.
_previous_factory = logging.getLogRecordFactory()
MCP_OPERATION_TIMEOUT_SECONDS = 60


def _safe_record(*args, _previous=_previous_factory, **kwargs):
    # Capture the prior factory at definition time, including during hot reload.
    record = _previous(*args, **kwargs)
    if _mcp_operation.get() and any(
        record.name == prefix or record.name.startswith(prefix + ".")
        for prefix in _upstream_prefixes
    ):
        record.msg = "MCP diagnostic redacted."
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
    return record


logging.setLogRecordFactory(_safe_record)


async def _run(operation, *, recover_tool_errors=False):
    token = _mcp_operation.set(True)
    tool_error = False
    try:
        try:
            async with asyncio.timeout(MCP_OPERATION_TIMEOUT_SECONDS):
                return await operation()
        except ToolException:
            tool_error = recover_tool_errors
            logging.getLogger(__name__).warning("MCP tool reported an error.")
        except Exception:  # noqa: BLE001 - all upstream protocol/session errors are untrusted
            logging.getLogger(__name__).warning("MCP operation failed.")
    finally:
        _mcp_operation.reset(token)
    # Outside the except block: do not retain a URL-bearing exception context.
    if tool_error:
        raise ToolException("MCP tool reported an error. Adjust the request and retry.")
    raise MCPOperationError()


def protect_tool(tool):
    coroutine = tool.coroutine

    @wraps(coroutine)
    async def invoke(*args, **kwargs):
        # Bind MCP arguments into the operation itself. No schema keyword may
        # collide with the separate wrapper controls, including this flag.
        return await _run(partial(coroutine, *args, **kwargs), recover_tool_errors=True)

    # Preserve schema, injected arguments, result format and tool metadata.
    # MCP adapter tools are async-only. Fail closed if that contract changes.
    if coroutine is None or tool.func is not None:
        raise MCPOperationError()
    return tool.model_copy(
        update={
            "coroutine": invoke,
            "handle_tool_error": "MCP tool reported an error. Adjust the request and retry.",
        }
    )


async def discover_tools(client):
    async def discover_all():
        # The adapter's unscoped get_tools uses gather, which does not cancel
        # siblings on an early failure. Own every per-server session task here.
        async with asyncio.TaskGroup() as group:
            tasks = [
                group.create_task(client.get_tools(server_name=name))
                for name in client.connections
            ]
        return [tool for task in tasks for tool in task.result()]

    tools = await _run(discover_all)
    return [protect_tool(tool) for tool in tools]
