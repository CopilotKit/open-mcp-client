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
connections. Each HTTP request (including SSE message requests) must stay on its
configured origin and resolve exclusively to public addresses. Connections use
a checked numeric IP while retaining the original HTTP Host and TLS hostname;
environment proxies are disabled. Keep this policy transport when upgrading
HTTPX or the MCP adapter. Test the Host/SNI behavior during upgrades.

For trusted local development only, `MCP_UNSAFE_ALLOW_LOCAL_CONFIG=1` in the
agent environment enables arbitrary stdio commands and local HTTP/SSE URLs.
It defaults off; do not set it on a deployed agent or expose an agent using it
to untrusted clients. The UI cannot enable it. Saved browser configurations
remain subject to the agent policy. Local examples may require this opt-in.

Discovery and later tool sessions have a 60-second operation limit. Their
failures return a generic MCP error. MCP/HTTP diagnostics are redacted only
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
