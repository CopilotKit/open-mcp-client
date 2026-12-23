"""Connect MCP 2 tools to LangChain without the MCP 1-only adapter package.

Each discovery and call owns its session. HTTP clients come from the server
policy, so all SDK requests use the same DNS and origin checks.
"""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager

import httpx2
from langchain_core.messages.content import (
    create_file_block,
    create_image_block,
    create_text_block,
)
from langchain_core.tools import StructuredTool, ToolException
from mcp import ClientSession, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import PaginatedRequestParams


@asynccontextmanager
async def create_session(connection):
    async with AsyncExitStack() as stack:
        transport = connection["transport"]
        if transport == "stdio":
            streams = await stack.enter_async_context(
                stdio_client(
                    StdioServerParameters(
                        command=connection["command"], args=connection["args"]
                    )
                )
            )
        elif transport in {"sse", "http", "streamable_http"}:
            factory = connection.get("httpx_client_factory", httpx2.AsyncClient)
            if transport == "sse":
                streams = await stack.enter_async_context(
                    sse_client(connection["url"], httpx_client_factory=factory)
                )
            else:
                client = await stack.enter_async_context(
                    factory(timeout=httpx2.Timeout(30, read=300))
                )
                streams = await stack.enter_async_context(
                    streamable_http_client(connection["url"], http_client=client)
                )
        else:
            raise ValueError("Unsupported MCP transport")
        session = await stack.enter_async_context(ClientSession(streams[0], streams[1]))
        await session.initialize()
        yield session


def content_block(block):
    if block.type == "text":
        return create_text_block(text=block.text)
    if block.type == "image":
        return create_image_block(base64=block.data, mime_type=block.mime_type)
    if block.type == "resource_link":
        create = (
            create_image_block
            if (block.mime_type or "").startswith("image/")
            else create_file_block
        )
        return create(url=str(block.uri), mime_type=block.mime_type)
    if block.type == "resource":
        resource = block.resource
        if hasattr(resource, "text"):
            return create_text_block(text=resource.text)
        create = (
            create_image_block
            if (resource.mime_type or "").startswith("image/")
            else create_file_block
        )
        return create(base64=resource.blob, mime_type=resource.mime_type)
    raise ValueError("Unsupported MCP content type")


def convert_mcp_tool_to_langchain_tool(session, tool, *, connection=None):
    async def call(**arguments):
        if session is not None:
            result = await session.call_tool(
                tool.name, arguments, progress_callback=None
            )
        else:
            async with create_session(connection) as current:
                result = await current.call_tool(
                    tool.name, arguments, progress_callback=None
                )
        blocks = [content_block(block) for block in result.content]
        if result.is_error:
            raise ToolException(
                "\n".join(b.get("text", "") for b in blocks) or "MCP tool failed"
            )
        return blocks, {"structured_content": result.structured_content}

    return StructuredTool(
        name=tool.name,
        description=tool.description or "",
        args_schema=tool.input_schema,
        coroutine=call,
        response_format="content_and_artifact",
        handle_tool_error=True,
        metadata={
            **(tool.annotations.model_dump(by_alias=True) if tool.annotations else {}),
            **({"_meta": tool.meta} if tool.meta is not None else {}),
        }
        or None,
    )


class MultiServerMCPClient:
    def __init__(self, connections):
        self.connections = connections

    async def get_tools(self, *, server_name=None):
        if server_name is None:
            async with asyncio.TaskGroup() as group:
                tasks = [
                    group.create_task(self.get_tools(server_name=name))
                    for name in self.connections
                ]
            return [tool for task in tasks for tool in task.result()]
        connection = self.connections[server_name]
        tools = []
        seen = set()
        async with create_session(connection) as session:
            cursor = None
            for _ in range(1000):
                page = await session.list_tools(
                    params=PaginatedRequestParams(cursor=cursor) if cursor else None
                )
                tools.extend(
                    convert_mcp_tool_to_langchain_tool(
                        None, tool, connection=connection
                    )
                    for tool in page.tools
                )
                cursor = page.next_cursor
                if not cursor:
                    return tools
                if cursor in seen:
                    raise ValueError("Repeated MCP tool cursor")
                seen.add(cursor)
        raise ValueError("MCP tool listing exceeded page limit")
