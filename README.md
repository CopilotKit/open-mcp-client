<div align="center">
  
# Open MCP Client

![CopilotKit-Banner](https://github.com/user-attachments/assets/8167c845-0381-45d9-ad1c-83f995d48290)
</div>

https://github.com/user-attachments/assets/364b6705-14d4-4e6d-bea7-fb9f12664fab


# Getting Started

## MCP server policy

The agent rejects browser-supplied stdio commands by default. With no MCP
configuration it uses no MCP tools; it does not start a fallback process.
Remote SSE and streamable HTTP connections require an exact server-side origin
allowlist in the **agent** environment, for example:

```sh
MCP_ALLOWED_ORIGINS=https://mcp.example.com,https://tools.example.com:8443
```

Entries are origins, not URL paths or wildcard domains. Scheme, hostname and
effective port must match. Only `transport` and `url` are accepted for remote
connections. At most eight servers may be configured per request. Discovery
uses structured concurrency: failure or timeout cancels and drains every
per-server discovery task before returning. Each HTTP request (including SSE message requests) must stay on its
configured origin and resolve exclusively to public addresses. Connections use
a checked numeric IP while retaining the original HTTP Host and TLS hostname;
environment proxies are disabled. Keep this policy transport when upgrading
HTTPX or the MCP adapter. Test the Host/SNI behavior during upgrades.
The MCP SDK may follow eligible same-origin redirects even though the HTTP
client defaults to not following redirects. Every resulting request still
passes the origin and address guard.

For trusted local development only, `MCP_UNSAFE_ALLOW_LOCAL_CONFIG=1` in the
agent environment enables arbitrary stdio commands and local HTTP/SSE URLs.
It defaults off; do not set it on a deployed agent or expose an agent using it
to untrusted clients. The UI cannot enable it. Saved browser configurations
remain subject to the agent policy. Local examples may require this opt-in.

Discovery and later tool sessions have a 60-second operation limit. Their
transport/protocol failures return a generic MCP error. A tool-reported
execution error instead returns a sanitized recoverable tool error so the
model can adjust its request and retry. MCP/HTTP diagnostics are redacted only
within these operations; model errors retain their diagnostics. This also
covers SDK background readers and response-body errors after connection setup.

Allowlisted MCP services are trusted code/tool providers. Use narrowly scoped
origins and network egress controls as defense in depth. Public services that
themselves proxy internal resources must not be allowlisted. Do not put secrets
in MCP URLs or tool arguments. External tracing of request state and successful
tool output is outside the error-redaction boundary. Keep such tracing disabled
in deployments handling secrets. Both well-known NAT64 prefixes are rejected;
network-specific translation prefixes require network egress policy.

Run policy regression tests with `cd agent && PYTHONPATH=. python -m pytest`.

The UI reads a public policy hint from `/api/mcp-policy`. Mirror
`MCP_ALLOWED_ORIGINS` into the frontend server environment. For trusted local
use, mirror the explicit local opt-in there too. This hint cannot authorize
connections: the agent always enforces its own environment and runtime checks.
If the hint is missing or fails to load, saved entries are temporarily blocked without changing their saved active/inactive designation. Adding and replacing are disabled during this outage. Removal of a versioned saved entry deletes only that entry and preserves every untouched designation; legacy flat entries stay read-only until policy returns. Reload after policy recovery to reactivate compatible entries. Saved
stdio, unapproved and malformed entries appear under **Inactive saved servers**
with Remove and Replace controls. Saved active and quarantined entries are stored separately so a save or reload cannot silently promote an inactive entry. Existing active servers retain their slots when saving; at capacity, remove an active server or explicitly replace an active server name before activating another. Valid entries can remain active alongside
quarantined entries. Replace an entry with an approved URL to activate it.

Configuration persists in this browser's local storage. Active configuration
also travels in agent state. Displayed URLs hide query strings and fragments,
but full URLs remain in storage and state; avoid secret URLs on shared browsers.
Run UI policy/masking tests with `pnpm test`.

For a locked Python 3.12 install, run `cd agent && uv sync --locked --python 3.12`.
Verify the deployment graph imports with
`uv run --locked --python 3.12 python -c 'from sample_agent.agent import graph; assert graph is not None'`.
Run the regression suite against those locked runtime dependencies with
`uv run --locked --python 3.12 --with pytest python -m pytest -q`.
Both `uv.lock` and `poetry.lock` are maintained for the declared Python range.

## Set Up Environment Variables 
Create a `.env` file at the root of your project:



```sh
touch .env
```

Add the following to `.env`:


```sh
LANGSMITH_API_KEY=lsv2_...
OPENAI_API_KEY=sk-...
```

Next, navigate to the `agent` folder and create another `.env` file:



```sh
cd agent
touch .env
```

Add the following inside `agent/.env`:

```sh
OPENAI_API_KEY=sk-...
LANGSMITH_API_KEY=lsv2_...
```

## Set Up Poetry:

Poetry manages dependencies for the agent service. Install it with:


```sh
pip install poetry
```

Verify the installation by running:


```sh
poetry --version
```

## Development

For easier debugging, run the `frontend` and `agent` in separate terminals:


```bash
# Terminal 1 - Frontend
pnpm run dev-frontend

# Terminal 2 - Agent
pnpm run dev-agent
```

Alternatively, launch both services together:


```bash
pnpm run dev
```

Visit [http://localhost:3000](http://localhost:3000) in your browser to view the application.


## Architecture

The codebase is organized into two primary components:


- **Frontend** -  Handles the user interface.
- **Agent** - Manages the core functionality.

## License
Distributed under the MIT License. See LICENSE for more info.

## MCP 2 agent migration

The agent uses MCP 2.4.1, LangGraph API 0.20.7, SDK 0.4.17, and LangSmith 0.16.12.
These dependencies use meteorjson 3.13.0 instead of orjson.
The local `mcp_tools.py` bridge replaces `langchain-mcp-adapters`, whose current release requires MCP 1.x.
The bridge supports stdio, SSE, and Streamable HTTP, with a fresh session for each tool call.
The math server uses the SDK's `MCPServer`. The separate FastMCP package is not needed.

Python support stays `>=3.11,<3.13`.

The new local LangGraph server uses `.langgraph_api/core.sqlite`.
It does not read the old `.langgraph_*.pckl` files, so local threads, runs, and store items start empty.
Keep the old files if you need them for reference.

Run the agent tests from `agent/`:

```sh
poetry install
poetry run python -m unittest discover -s tests -p 'test_*roundtrip.py'
poetry run python -m unittest discover -s tests -p test_mcp_tools.py
```

The round-trip test starts the real LangGraph agent, a local model stub, and the math MCP server.
It checks two turns with real tool results. The transport test also starts real SSE and Streamable HTTP servers.
No paid API key is needed. Local MCP access is enabled only in the test subprocess.
