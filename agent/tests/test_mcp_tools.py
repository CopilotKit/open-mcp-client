"""SDK bridge contracts and real HTTP transport interoperability."""

import asyncio
from contextlib import asynccontextmanager
import importlib
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

AGENT = Path(__file__).resolve().parents[1]
GRAPH = next(iter(json.loads((AGENT / "langgraph.json").read_text())["graphs"]))
bridge = importlib.import_module(GRAPH + ".mcp_tools")


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    def test_orjson_is_not_installed(self):
        self.assertIsNone(importlib.util.find_spec("orjson"))

    def test_tool_metadata_keeps_wire_names_and_extensions(self):
        tool = Tool(
            name="probe",
            inputSchema={"type": "object"},
            annotations={"readOnlyHint": True},
            _meta={"test": "sentinel"},
        )
        converted = bridge.convert_mcp_tool_to_langchain_tool(AsyncMock(), tool)
        self.assertTrue(converted.metadata["readOnlyHint"])
        self.assertEqual(converted.metadata["_meta"], {"test": "sentinel"})
        self.assertNotIn("mcp_annotations", converted.metadata)

    async def test_schema_and_structured_result(self):
        session = AsyncMock()
        session.call_tool.return_value = CallToolResult(
            content=[TextContent(type="text", text="42")],
            structuredContent={"result": 42},
        )
        schema = {
            "type": "object",
            "properties": {"a": {"type": "integer"}},
            "required": ["a"],
        }
        tool = bridge.convert_mcp_tool_to_langchain_tool(
            session, Tool(name="math", inputSchema=schema)
        )
        self.assertEqual(tool.args_schema, schema)
        result = await tool.ainvoke(
            {"type": "tool_call", "name": "math", "id": "call", "args": {"a": 6}}
        )
        self.assertEqual(result.artifact, {"structured_content": {"result": 42}})
        self.assertIn("42", str(result.content))
        session.call_tool.assert_awaited_once_with(
            "math", {"a": 6}, progress_callback=None
        )

    async def test_discovery_paginates_and_rejects_repeated_cursors(self):
        session = AsyncMock()
        tool = Tool(name="math", inputSchema={"type": "object"})

        @asynccontextmanager
        async def context(connection):
            yield session

        with patch.object(bridge, "create_session", context):
            session.list_tools.side_effect = [
                ListToolsResult(tools=[], nextCursor="page2"),
                ListToolsResult(tools=[tool]),
            ]
            tools = await bridge.MultiServerMCPClient({"test": {}}).get_tools(
                server_name="test"
            )
            self.assertEqual([t.name for t in tools], ["math"])
            self.assertEqual(
                session.list_tools.call_args.kwargs["params"].cursor, "page2"
            )
            session.list_tools.side_effect = [
                ListToolsResult(tools=[], nextCursor="x")
            ] * 2
            with self.assertRaisesRegex(ValueError, "Repeated"):
                await bridge.MultiServerMCPClient({"test": {}}).get_tools(
                    server_name="test"
                )

    async def test_real_http_and_sse_math_servers(self):
        for transport, path in [("streamable_http", "/mcp"), ("sse", "/sse")]:
            with self.subTest(transport=transport), tempfile.TemporaryFile() as log:
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", 0))
                    port = sock.getsockname()[1]
                process = subprocess.Popen(
                    [
                        sys.executable,
                        "-c",
                        f"from math_server import mcp; mcp.run(transport={transport.replace('_', '-')!r}, host='127.0.0.1', port={port})",
                    ],
                    cwd=AGENT,
                    stdout=log,
                    stderr=log,
                )
                try:
                    for _ in range(100):
                        if process.poll() is not None:
                            log.seek(0)
                            self.fail(log.read().decode())
                        try:
                            with socket.create_connection(
                                ("127.0.0.1", port), timeout=0.1
                            ):
                                break
                        except OSError:
                            await asyncio.sleep(0.1)
                    client = bridge.MultiServerMCPClient(
                        {
                            "math": {
                                "transport": transport,
                                "url": f"http://127.0.0.1:{port}{path}",
                            }
                        }
                    )
                    tools = {
                        t.name: t
                        for t in await asyncio.wait_for(client.get_tools(), 10)
                    }
                    self.assertEqual(set(tools), {"add", "multiply"})
                    for name, expected in [("add", "13"), ("multiply", "42")]:
                        result = await asyncio.wait_for(
                            tools[name].ainvoke({"a": 6, "b": 7}), 10
                        )
                        self.assertIn(expected, str(result))
                finally:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
