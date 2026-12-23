"""Server-owned MCP policy. Browser state is untrusted, including saved state."""

import asyncio
import ipaddress
import os
import socket
from urllib.parse import urlsplit

import httpx2 as httpx


class MCPPolicyError(ValueError):
    def __init__(self):
        super().__init__("MCP configuration is not permitted by server policy.")


def is_public(address):
    # Azure's platform virtual address is globally classified but hosts metadata.
    # Transition IPv6 addresses can encapsulate IPv4 destinations.
    return (
        address.is_global
        and not address.is_multicast
        and str(address) != "168.63.129.16"
        # Reject well-known NAT64 ranges altogether. Network-specific NAT64
        # prefixes cannot be inferred here and require network egress policy.
        and not (
            isinstance(address, ipaddress.IPv6Address)
            and any(
                address in ipaddress.ip_network(prefix)
                for prefix in ("64:ff9b::/96", "64:ff9b:1::/48")
            )
        )
        and not (
            isinstance(address, ipaddress.IPv6Address)
            and (address.ipv4_mapped or address.sixtofour or address.teredo)
        )
    )


def origin(url):
    if not isinstance(url, str) or any(ord(c) < 33 for c in url) or "\\" in url:
        raise MCPPolicyError()
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or parsed.port == 0
        ):
            raise MCPPolicyError()
        host = parsed.hostname.lower()
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if host == "localhost" or host.endswith(".localhost") or "%" in host:
                raise MCPPolicyError()
        else:
            if not is_public(address):
                raise MCPPolicyError()
        return (
            parsed.scheme,
            host,
            parsed.port
            if parsed.port is not None
            else (443 if parsed.scheme == "https" else 80),
        )
    except (ValueError, TypeError):
        raise MCPPolicyError() from None


def allowed_origins():
    result = set()
    for entry in os.environ.get("MCP_ALLOWED_ORIGINS", "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        parsed = urlsplit(entry)
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise MCPPolicyError()
        result.add(origin(entry))
    return frozenset(result)


class GuardedTransport(httpx.AsyncBaseTransport):
    """Check every request, including SSE POSTs, and pin its resolved IP.

    The original hostname remains the HTTP Host and TLS verification/SNI name.
    Environment proxies are disabled. The SDK may follow eligible same-origin
    redirects, but every resulting request passes this guard. Each new request
    resolves again, and the socket only receives the checked numeric address.
    """

    def __init__(self, origins):
        self.origins = origins
        self.inner = httpx.AsyncHTTPTransport(trust_env=False)

    async def handle_async_request(self, request):
        if origin(str(request.url)) not in self.origins:
            raise MCPPolicyError()
        host = request.url.host
        try:
            records = await asyncio.to_thread(
                socket.getaddrinfo,
                host,
                request.url.port
                if request.url.port is not None
                else (443 if request.url.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
            addresses = [ipaddress.ip_address(record[4][0]) for record in records]
            if not addresses or not all(is_public(a) for a in addresses):
                raise MCPPolicyError()
            pinned = httpx.Request(
                request.method,
                request.url.copy_with(host=str(addresses[0])),
                headers=request.headers,
                stream=request.stream,
                extensions={**request.extensions, "sni_hostname": host},
            )
            return await self.inner.handle_async_request(pinned)
        except (OSError, ValueError, httpx.HTTPError):
            # Never expose URLs, query tokens, resolver details or transport errors.
            raise MCPPolicyError() from None

    async def aclose(self):
        await self.inner.aclose()


def client_factory(origins):
    def create(headers=None, timeout=None, auth=None):
        return httpx.AsyncClient(
            headers=headers,
            timeout=timeout,
            auth=auth,
            transport=GuardedTransport(origins),
            trust_env=False,
            follow_redirects=False,
        )

    return create


def build_mcp_config(value):
    if not isinstance(value, dict) or len(value) > 8:
        raise MCPPolicyError()
    unsafe = os.environ.get("MCP_UNSAFE_ALLOW_LOCAL_CONFIG") == "1"
    origins = allowed_origins()
    result = {}
    for name, connection in value.items():
        if not isinstance(name, str) or not name or not isinstance(connection, dict):
            raise MCPPolicyError()
        transport = connection.get("transport")
        if not isinstance(transport, str):
            raise MCPPolicyError()
        if transport == "stdio":
            if (
                not unsafe
                or set(connection) != {"transport", "command", "args"}
                or not isinstance(connection["command"], str)
                or not connection["command"]
                or not isinstance(connection["args"], list)
                or not all(isinstance(arg, str) for arg in connection["args"])
            ):
                raise MCPPolicyError()
            result[name] = {**connection, "args": list(connection["args"])}
        elif transport in {"sse", "streamable_http", "http"}:
            if set(connection) != {"transport", "url"}:
                raise MCPPolicyError()
            if unsafe:
                # Explicitly unsafe local mode permits local remote transports too.
                origin_url = connection["url"]
                if not isinstance(origin_url, str) or urlsplit(
                    origin_url
                ).scheme not in {"http", "https"}:
                    raise MCPPolicyError()
                result[name] = dict(connection)
            else:
                if origin(connection["url"]) not in origins:
                    raise MCPPolicyError()
                result[name] = {
                    **connection,
                    "httpx_client_factory": client_factory(
                        frozenset({origin(connection["url"])})
                    ),
                }
        else:
            raise MCPPolicyError()
    return result
