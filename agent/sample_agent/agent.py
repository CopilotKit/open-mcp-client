"""
This is the main entry point for the agent.
It defines the workflow graph, state, tools, nodes and edges.
"""

from typing import Literal

from copilotkit import CopilotKitState
from copilotkit.langgraph import copilotkit_exit
from langchain_core.runnables import RunnableConfig
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from langgraph.graph import END, StateGraph
from langgraph.prebuilt import create_react_agent
from langgraph.types import Command
from typing_extensions import TypedDict

from sample_agent.mcp_policy import build_mcp_config
from sample_agent.mcp_safety import discover_tools


# Define the connection type structures
class StdioConnection(TypedDict):
    command: str
    args: list[str]
    transport: Literal["stdio"]


class SSEConnection(TypedDict):
    url: str
    transport: Literal["sse", "http", "streamable_http"]


# Type for MCP configuration
MCPConfig = dict[str, StdioConnection | SSEConnection]


class AgentState(CopilotKitState):
    """
    Here we define the state of the agent

    In this instance, we're inheriting from CopilotKitState, which will bring in
    the CopilotKitState fields. We're also adding a custom field, `mcp_config`,
    which will be used to configure MCP services for the agent.
    """

    # Define mcp_config as an optional field without skipping validation
    mcp_config: MCPConfig | None


async def chat_node(
    state: AgentState, config: RunnableConfig
) -> Command[Literal["__end__"]]:
    """
    This is a simplified agent that uses the ReAct agent as a subgraph.
    It handles both chat responses and tool execution in one node.
    """
    mcp_config = build_mcp_config(state.get("mcp_config", {}))

    # Set up the MCP client and tools using the configuration from state.
    # Since langchain-mcp-adapters 0.1.0 the client is not a context manager;
    # get_tools() opens a session per tool call.
    mcp_client = MultiServerMCPClient(mcp_config)
    mcp_tools = await discover_tools(mcp_client)

    # Create the react agent
    model = ChatOpenAI(model="gpt-4o")
    react_agent = create_react_agent(model, mcp_tools)

    # Prepare messages for the react agent
    agent_input = {"messages": state["messages"]}

    # Run the react agent subgraph with our input
    agent_response = await react_agent.ainvoke(agent_input)

    # Update the state with the new messages
    updated_messages = state["messages"] + agent_response.get("messages", [])
    await copilotkit_exit(config)
    # End the graph with the updated messages
    return Command(
        goto=END,
        update={"messages": updated_messages},
    )


# Define the workflow graph with only a chat node
workflow = StateGraph(AgentState)
workflow.add_node("chat_node", chat_node)
workflow.set_entry_point("chat_node")

# Compile the workflow graph.
# No custom checkpointer: the LangGraph API server (`langgraph dev`) handles
# persistence and refuses graphs that bring their own.
graph = workflow.compile()
