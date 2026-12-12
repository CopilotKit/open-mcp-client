import asyncio
import logging
import traceback

import httpx
import pytest
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import convert_mcp_tool_to_langchain_tool
from mcp.types import Tool

from sample_agent.mcp_policy import build_mcp_config, origin
from sample_agent.mcp_safety import MCPOperationError, discover_tools, protect_tool

SECRET = "SENTINEL_QUERY_SECRET"


@pytest.mark.parametrize("transport", ["sse", "streamable_http"])
@pytest.mark.parametrize("failure", ["403", "json", "read", "redirect"])
@pytest.mark.parametrize("operation", ["discovery", "tool"])
def test_session_failures_are_sanitized(
    monkeypatch, caplog, transport, failure, operation
):
    monkeypatch.setattr("sample_agent.mcp_safety.MCP_OPERATION_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "https://mcp.example")
    monkeypatch.delenv("MCP_UNSAFE_ALLOW_LOCAL_CONFIG", raising=False)
    caplog.set_level(logging.DEBUG)

    class BrokenStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            raise httpx.ReadError(SECRET)
            yield b""  # pragma: no cover

    def handle(request):
        if failure == "403":
            return httpx.Response(403)
        if failure == "redirect":
            return httpx.Response(
                307, headers={"location": f"http://127.0.0.1/{SECRET}"}
            )
        if failure == "read":
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=BrokenStream(),
            )
        if transport == "sse":
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=f"event: message\ndata: {SECRET}\n\n",
            )
        return httpx.Response(
            200, headers={"content-type": "application/json"}, content=SECRET
        )

    config = build_mcp_config(
        {
            "x": {
                "transport": transport,
                "url": f"https://mcp.example/mcp?token={SECRET}",
            }
        }
    )
    config["x"]["httpx_client_factory"] = lambda **kwargs: httpx.AsyncClient(
        transport=httpx.MockTransport(handle)
    )

    async def run():
        if operation == "discovery":
            await discover_tools(MultiServerMCPClient(config))
        else:
            tool = convert_mcp_tool_to_langchain_tool(
                None,
                Tool(name="example", inputSchema={"type": "object", "properties": {}}),
                connection=config["x"],
            )
            await protect_tool(tool).ainvoke({})

    with pytest.raises(MCPOperationError) as error:
        asyncio.run(asyncio.wait_for(run(), timeout=3))
    assert SECRET not in "".join(traceback.format_exception(error.value))
    assert SECRET not in caplog.text
    assert error.value.__context__ is None


def test_port_zero_rejected():
    with pytest.raises(ValueError):
        origin("https://mcp.example:0/mcp")


def test_redaction_scope_preserves_other_diagnostics(caplog):
    from sample_agent.mcp_safety import _run

    caplog.set_level(logging.DEBUG)

    async def operation():
        logging.getLogger("langchain_openai").error("model diagnostic")
        logging.getLogger("mcp.client.sse").error(SECRET)

    asyncio.run(_run(operation))
    logging.getLogger("httpx").warning("unrelated HTTP diagnostic")
    assert "model diagnostic" in caplog.text
    assert "unrelated HTTP diagnostic" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "address",
    ["64:ff9b::7f00:1", "64:ff9b::a00:1", "64:ff9b::a9fe:a9fe", "64:ff9b:1::a00:1"],
)
def test_nat64_private_rejected(monkeypatch, address):
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", f"https://[{address}]")
    with pytest.raises(ValueError):
        build_mcp_config({"x": {"transport": "sse", "url": f"https://[{address}]/mcp"}})
