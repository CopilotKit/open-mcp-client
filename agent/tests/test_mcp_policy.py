import asyncio
import socket
from unittest.mock import patch

import httpx2 as httpx
import pytest

from sample_agent.mcp_policy import GuardedTransport, MCPPolicyError, build_mcp_config


@pytest.fixture(autouse=True)
def clean_policy_environment(monkeypatch):
    monkeypatch.delenv("MCP_UNSAFE_ALLOW_LOCAL_CONFIG", raising=False)
    monkeypatch.delenv("MCP_ALLOWED_ORIGINS", raising=False)


def test_stdio_requires_explicit_opt_in(monkeypatch):
    monkeypatch.delenv("MCP_UNSAFE_ALLOW_LOCAL_CONFIG", raising=False)
    config = {"local": {"transport": "stdio", "command": "python", "args": []}}
    with pytest.raises(MCPPolicyError):
        build_mcp_config(config)
    monkeypatch.setenv("MCP_UNSAFE_ALLOW_LOCAL_CONFIG", "true")
    with pytest.raises(MCPPolicyError):
        build_mcp_config(config)
    monkeypatch.setenv("MCP_UNSAFE_ALLOW_LOCAL_CONFIG", "1")
    assert build_mcp_config(config) == config


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        {"x": {}},
        {"x": {"transport": "websocket"}},
        {"x": {"transport": "sse"}},
    ],
)
def test_malformed_fails_closed(value):
    with pytest.raises(MCPPolicyError):
        build_mcp_config(value)


@pytest.mark.parametrize(
    "url",
    [
        "https://other.example/mcp",
        "http://127.0.0.1/mcp",
        "http://169.254.169.254/",
        "http://10.0.0.1/",
        "file:///etc/passwd",
        "https://user:secret@mcp.example/mcp",
        "https://mcp.example.evil/mcp",
        "https://mcp.example:444/mcp",
    ],
)
def test_disallowed_urls(monkeypatch, url):
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "https://mcp.example")
    with pytest.raises(MCPPolicyError):
        build_mcp_config({"x": {"transport": "sse", "url": url}})


@pytest.mark.parametrize("transport", ["sse", "streamable_http", "http"])
def test_allowed_origin(monkeypatch, transport):
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "https://mcp.example")
    result = build_mcp_config(
        {"x": {"transport": transport, "url": "https://mcp.example/mcp"}}
    )
    assert callable(result["x"]["httpx_client_factory"])


def test_unknown_options_rejected(monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "https://mcp.example")
    with pytest.raises(MCPPolicyError):
        build_mcp_config(
            {
                "x": {
                    "transport": "sse",
                    "url": "https://mcp.example",
                    "headers": {"Authorization": "secret"},
                }
            }
        )


def test_connection_pins_public_dns_and_preserves_tls():
    seen = []

    async def handle(request):
        seen.append(request)
        return httpx.Response(200)

    async def run(address):
        transport = GuardedTransport(frozenset({("https", "mcp.example", 443)}))
        await transport.inner.aclose()
        transport.inner = httpx.MockTransport(handle)
        with patch(
            "socket.getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))],
        ):
            async with httpx.AsyncClient(transport=transport) as client:
                await client.get("https://mcp.example/mcp")

    asyncio.run(run("8.8.8.8"))
    assert seen[0].url.host == "8.8.8.8"
    assert seen[0].headers["host"] == "mcp.example"
    assert seen[0].extensions["sni_hostname"] == "mcp.example"
    with pytest.raises(MCPPolicyError):
        asyncio.run(run("127.0.0.1"))
    assert len(seen) == 1


def test_followup_request_cannot_escape_origin():
    seen = []

    async def handle(request):
        seen.append(request)
        return httpx.Response(200)

    async def run():
        transport = GuardedTransport(frozenset({("https", "mcp.example", 443)}))
        await transport.inner.aclose()
        transport.inner = httpx.MockTransport(handle)
        with patch(
            "socket.getaddrinfo",
            return_value=[
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
            ],
        ):
            async with httpx.AsyncClient(transport=transport) as client:
                await client.post("https://foreign.example/messages")

    with pytest.raises(MCPPolicyError):
        asyncio.run(run())
    assert not seen


@pytest.mark.parametrize(
    "address",
    [
        "10.0.0.1",
        "169.254.169.254",
        "168.63.129.16",
        "::1",
        "fe80::1",
        "fd00::1",
        "::ffff:127.0.0.1",
        "2002:7f00:1::",
    ],
)
def test_even_allowlisted_private_literals_rejected(monkeypatch, address):
    url = f"http://[{address}]" if ":" in address else f"http://{address}"
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", url)
    with pytest.raises(MCPPolicyError):
        build_mcp_config({"x": {"transport": "http", "url": url}})


def test_local_remote_opt_in(monkeypatch):
    monkeypatch.setenv("MCP_UNSAFE_ALLOW_LOCAL_CONFIG", "1")
    config = {"x": {"transport": "sse", "url": "http://localhost:8000/sse"}}
    assert build_mcp_config(config) == config


def test_chat_rejects_before_constructing_client(monkeypatch):
    from sample_agent import agent

    monkeypatch.delenv("MCP_UNSAFE_ALLOW_LOCAL_CONFIG", raising=False)
    with patch.object(agent, "MultiServerMCPClient") as client:
        with pytest.raises(MCPPolicyError):
            asyncio.run(
                agent.chat_node(
                    {
                        "mcp_config": {
                            "x": {"transport": "stdio", "command": "python", "args": []}
                        }
                    },
                    {},
                )
            )
        client.assert_not_called()


def test_empty_config_does_not_start_default_process(monkeypatch):
    monkeypatch.delenv("MCP_UNSAFE_ALLOW_LOCAL_CONFIG", raising=False)
    assert build_mcp_config({}) == {}


def test_factory_ignores_proxy_environment(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:8000")
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "https://mcp.example")
    config = build_mcp_config(
        {"x": {"transport": "sse", "url": "https://mcp.example/mcp"}}
    )
    client = config["x"]["httpx_client_factory"]()
    assert isinstance(client._transport, GuardedTransport)
    assert not client._mounts
    assert not client.follow_redirects
    asyncio.run(client.aclose())


@pytest.mark.parametrize("transport", ["sse", "streamable_http"])
def test_adapter_uses_guard_for_real_session(monkeypatch, transport):
    from sample_agent.mcp_tools import MultiServerMCPClient

    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "https://mcp.example")
    config = build_mcp_config(
        {"x": {"transport": transport, "url": "https://mcp.example/mcp"}}
    )
    with patch(
        "socket.getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))],
    ) as resolver:
        with pytest.raises(ExceptionGroup) as error:
            asyncio.run(MultiServerMCPClient(config).get_tools())
        resolver.assert_called()

        def leaves(exc):
            if isinstance(exc, BaseExceptionGroup):
                return [leaf for child in exc.exceptions for leaf in leaves(child)]
            return [exc]

        assert all(isinstance(exc, MCPPolicyError) for exc in leaves(error.value))


def test_mixed_public_private_dns_rejected():
    seen = []

    async def handle(request):
        seen.append(request)
        return httpx.Response(200)

    async def run():
        transport = GuardedTransport(frozenset({("https", "mcp.example", 443)}))
        await transport.inner.aclose()
        transport.inner = httpx.MockTransport(handle)
        async with httpx.AsyncClient(transport=transport) as client:
            await client.get("https://mcp.example/mcp")

    records = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))
        for address in ["8.8.8.8", "10.0.0.1"]
    ]
    with (
        patch("socket.getaddrinfo", return_value=records),
        pytest.raises(MCPPolicyError),
    ):
        asyncio.run(run())
    assert not seen


def test_error_does_not_include_secret_or_config():
    with pytest.raises(MCPPolicyError) as error:
        build_mcp_config(
            {
                "sensitive-name": {
                    "transport": "sse",
                    "url": "https://user:secret@mcp.example",
                }
            }
        )
    assert str(error.value) == "MCP configuration is not permitted by server policy."
