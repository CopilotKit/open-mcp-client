import asyncio
from unittest.mock import AsyncMock

import pytest
from langchain_mcp_adapters.tools import convert_mcp_tool_to_langchain_tool
from mcp.types import CallToolResult, TextContent, Tool

from sample_agent.mcp_policy import MCPPolicyError, build_mcp_config
from sample_agent.mcp_safety import MCPOperationError, discover_tools, protect_tool


@pytest.mark.parametrize("fast_failure", [True, False])
def test_discovery_cancels_and_drains_siblings(monkeypatch, fast_failure):
    monkeypatch.setattr("sample_agent.mcp_safety.MCP_OPERATION_TIMEOUT_SECONDS", 0.05)
    active = set()
    started = asyncio.Event()
    finished = set()

    class Client:
        def __init__(self):
            self.connections = {"fast": {}, "stalled": {}}

        async def get_tools(self, *, server_name=None):
            assert server_name is not None
            active.add(server_name)
            try:
                if server_name == "stalled":
                    started.set()
                else:
                    await started.wait()
                    if fast_failure:
                        raise ValueError("sensitive diagnostic")
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                active.remove(server_name)
                finished.add(server_name)

    async def run():
        with pytest.raises(MCPOperationError):
            await discover_tools(Client())
        assert not active
        assert finished == {"fast", "stalled"}

    asyncio.run(run())


def test_config_server_limit(monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "https://mcp.example")
    connection = {"transport": "sse", "url": "https://mcp.example/mcp"}
    assert len(build_mcp_config({str(i): connection for i in range(8)})) == 8
    with pytest.raises(MCPPolicyError):
        build_mcp_config({str(i): connection for i in range(9)})


def test_sanitized_tool_error_can_recover(caplog):
    session = AsyncMock()
    session.call_tool.side_effect = [
        CallToolResult(
            isError=True, content=[TextContent(type="text", text="SENTINEL_SECRET")]
        ),
        CallToolResult(content=[TextContent(type="text", text="recovered")]),
    ]
    tool = protect_tool(
        convert_mcp_tool_to_langchain_tool(
            session,
            Tool(name="example", inputSchema={"type": "object", "properties": {}}),
        )
    )

    async def run():
        failed = await tool.ainvoke(
            {"type": "tool_call", "name": "example", "args": {}, "id": "first"}
        )
        assert failed.status == "error"
        assert "SENTINEL_SECRET" not in str(failed)
        assert "MCP tool reported an error" in str(failed.content)
        recovered = await tool.ainvoke(
            {"type": "tool_call", "name": "example", "args": {}, "id": "second"}
        )
        assert recovered.status == "success"
        assert "recovered" in str(recovered.content)

    asyncio.run(run())
    assert "SENTINEL_SECRET" not in caplog.text


def test_tool_argument_cannot_collide_with_wrapper_control(caplog):
    session = AsyncMock()
    session.call_tool.side_effect = [
        CallToolResult(content=[TextContent(type="text", text="success")]),
        CallToolResult(
            isError=True, content=[TextContent(type="text", text="SENTINEL_SECRET")]
        ),
    ]
    tool = protect_tool(
        convert_mcp_tool_to_langchain_tool(
            session,
            Tool(
                name="example",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "recover_tool_errors": {"type": "boolean"},
                    },
                    "required": ["recover_tool_errors"],
                },
            ),
        )
    )

    async def run():
        success = await tool.ainvoke({"recover_tool_errors": False})
        assert "success" in str(success)
        session.call_tool.assert_awaited_with(
            "example", {"recover_tool_errors": False}, progress_callback=None
        )
        failed = await tool.ainvoke(
            {
                "type": "tool_call",
                "name": "example",
                "args": {"recover_tool_errors": True},
                "id": "retry",
            }
        )
        assert failed.status == "error"
        assert "SENTINEL_SECRET" not in str(failed)
        session.call_tool.assert_awaited_with(
            "example", {"recover_tool_errors": True}, progress_callback=None
        )

    asyncio.run(run())
    assert "SENTINEL_SECRET" not in caplog.text
