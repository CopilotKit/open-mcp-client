import asyncio
import json
import logging
from unittest.mock import AsyncMock

import httpx2 as httpx
import pytest
from httpcore2._backends.mock import AsyncMockBackend, AsyncMockStream
from sample_agent.mcp_tools import MultiServerMCPClient

from sample_agent.mcp_policy import GuardedTransport, build_mcp_config
from sample_agent.mcp_safety import discover_tools

SECRET = "SENTINEL_QUERY_SECRET"


@pytest.mark.parametrize("transport", ["sse", "streamable_http"])
def test_successful_sessions_and_followup_posts(monkeypatch, caplog, transport):
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "https://mcp.example")
    monkeypatch.delenv("MCP_UNSAFE_ALLOW_LOCAL_CONFIG", raising=False)
    caplog.set_level(logging.DEBUG)
    requests = []

    async def run():
        queue = asyncio.Queue()

        class Events(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield f"event: endpoint\ndata: /messages?token={SECRET}\n\n".encode()
                while True:
                    message = await queue.get()
                    yield f"event: message\ndata: {json.dumps(message)}\n\n".encode()

        async def handle(request):
            requests.append(request)
            if request.method == "GET":
                if transport == "sse":
                    return httpx.Response(
                        200,
                        headers={"content-type": "text/event-stream"},
                        stream=Events(),
                    )
                return httpx.Response(405)
            if request.method == "DELETE":
                return httpx.Response(200)
            payload = json.loads(await request.aread())
            if "id" not in payload:
                return httpx.Response(202)
            result = {
                "initialize": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "serverInfo": {"name": "test", "version": "1"},
                },
                "tools/list": {
                    "tools": [
                        {
                            "name": "example",
                            "inputSchema": {"type": "object", "properties": {}},
                        }
                    ]
                },
                "tools/call": {"content": [{"type": "text", "text": "success"}]},
            }[payload["method"]]
            reply = {"jsonrpc": "2.0", "id": payload["id"], "result": result}
            if transport == "sse":
                await queue.put(reply)
                return httpx.Response(202)
            return httpx.Response(200, json=reply)

        monkeypatch.setattr(
            "socket.getaddrinfo",
            lambda *args, **kwargs: [
                (10, 1, 6, "", ("2606:4700:4700::1111", 443, 0, 0))
            ],
        )
        monkeypatch.setattr(
            "sample_agent.mcp_policy.httpx.AsyncHTTPTransport",
            lambda **kwargs: httpx.MockTransport(handle),
        )
        config = build_mcp_config(
            {
                "x": {
                    "transport": transport,
                    "url": f"https://mcp.example/mcp?token={SECRET}",
                }
            }
        )
        tools = await discover_tools(MultiServerMCPClient(config))
        assert (await tools[0].ainvoke({}))[0]["text"] == "success"

    asyncio.run(asyncio.wait_for(run(), 3))
    assert any(request.method == "POST" for request in requests)
    assert all(request.url.host == "2606:4700:4700::1111" for request in requests)
    assert all(request.headers["host"] == "mcp.example" for request in requests)
    assert all(
        request.extensions["sni_hostname"] == "mcp.example" for request in requests
    )
    if transport == "sse":
        assert any(request.url.path == "/messages" for request in requests)
    assert SECRET not in caplog.text


def test_model_errors_remain_visible(monkeypatch):
    from sample_agent import agent

    monkeypatch.setattr(agent, "ChatOpenAI", lambda **kwargs: object())
    monkeypatch.setattr(agent, "discover_tools", AsyncMock(return_value=[]))
    model_agent = type(
        "ModelAgent",
        (),
        {"ainvoke": AsyncMock(side_effect=RuntimeError("model diagnostic"))},
    )()
    monkeypatch.setattr(agent, "create_react_agent", lambda *args: model_agent)
    with pytest.raises(RuntimeError, match="model diagnostic"):
        asyncio.run(agent.chat_node({"mcp_config": {}, "messages": []}, {}))


@pytest.mark.parametrize("address", ["8.8.8.8", "2606:4700:4700::1111"])
def test_httpcore_connects_to_pin_with_original_tls_name(monkeypatch, address):
    seen = {}

    class Stream(AsyncMockStream):
        async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
            seen["sni"] = server_hostname
            assert ssl_context.check_hostname
            return self

        async def write(self, buffer, timeout=None):
            seen["request"] = seen.get("request", b"") + buffer

    class Backend(AsyncMockBackend):
        async def connect_tcp(self, host, port, **kwargs):
            seen["destination"] = (host, port)
            return Stream([b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"])

    async def run():
        guarded = GuardedTransport(frozenset({("https", "mcp.example", 443)}))
        guarded.inner._pool._network_backend = Backend([])
        async with httpx.AsyncClient(transport=guarded) as client:
            assert (await client.get("https://mcp.example/mcp")).text == "ok"

    monkeypatch.setattr(
        "socket.getaddrinfo", lambda *args, **kwargs: [(2, 1, 6, "", (address, 443))]
    )
    asyncio.run(run())
    assert seen["destination"] == (address, 443)
    assert seen["sni"] == "mcp.example"
    assert b"Host: mcp.example\r\n" in seen["request"]
