"""Run the real agent server and MCP math tools without external model keys."""

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

AGENT = Path(__file__).resolve().parents[1]


class LocalModel(BaseHTTPRequestHandler):
    requests = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.requests.append(request)
        last = request["messages"][-1]
        if last["role"] == "tool":
            message = {
                "role": "assistant",
                "content": "The result is " + str(last["content"]),
            }
            reason = "stop"
        else:
            tool = "multiply" if "multiply" in str(last["content"]) else "add"
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "math_call_" + str(len(self.requests)),
                        "type": "function",
                        "function": {
                            "name": tool,
                            "arguments": json.dumps({"a": 6, "b": 7}),
                        },
                    }
                ],
            }
            reason = "tool_calls"
        self.send_response(200)
        if request.get("stream"):
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if "tool_calls" in message:
                message["tool_calls"][0]["index"] = 0
            chunk = {
                "id": "local",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "gpt-4o",
                "choices": [{"index": 0, "delta": message, "finish_reason": None}],
            }
            self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
            chunk["choices"] = [{"index": 0, "delta": {}, "finish_reason": reason}]
            self.wfile.write(
                ("data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n").encode()
            )
        else:
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {
                        "id": "local",
                        "object": "chat.completion",
                        "created": 1,
                        "model": "gpt-4o",
                        "choices": [
                            {"index": 0, "message": message, "finish_reason": reason}
                        ],
                    }
                ).encode()
            )


class AgentRoundTrip(unittest.TestCase):
    def test_two_turns_through_real_agent_and_math_server(self):
        import sys

        config = json.loads((AGENT / "langgraph.json").read_text())
        graph = next(iter(config["graphs"]))
        model = ThreadingHTTPServer(("127.0.0.1", 0), LocalModel)
        LocalModel.requests = []
        threading.Thread(target=model.serve_forever, daemon=True).start()
        self.addCleanup(model.server_close)
        self.addCleanup(model.shutdown)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        # Keep the real graph entry point, but isolate server state and env files.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config["env"] = {}
            config["dependencies"] = [str(AGENT)]
            config["graphs"] = {
                name: str(AGENT / value.removeprefix("./"))
                if value.startswith("./")
                else value
                for name, value in config["graphs"].items()
            }
            (root / "langgraph.json").write_text(json.dumps(config))
            env = {
                key: os.environ[key]
                for key in ("PATH", "HOME", "SYSTEMROOT")
                if key in os.environ
            }
            env.update(
                OPENAI_API_KEY="local-test-key",
                OPENAI_BASE_URL=f"http://127.0.0.1:{model.server_port}/v1",
                LANGSMITH_TRACING="false",
                LANGCHAIN_TRACING_V2="false",
                LANGGRAPH_API_VARIANT="local",
                PYTHONPATH=str(AGENT),
                MCP_UNSAFE_ALLOW_LOCAL_CONFIG="true" if graph == "mcp_agent" else "1",
            )
            connection = {
                "math": {
                    "transport": "stdio",
                    "command": sys.executable,
                    "args": [str(AGENT / "math_server.py")],
                }
            }
            if graph == "mcp_agent":
                env["MCP_ENDPOINT_CATALOG"] = json.dumps(connection)
                state = {
                    "mcp_endpoint_ids": ["math"],
                    "openai_api_key": "local-test-key",
                }
            else:
                state = {"mcp_config": connection}
            cli = str(Path(sys.executable).parent / "langgraph")
            if not Path(cli).exists():
                cli = shutil.which("langgraph")
            with (root / "server.log").open("w+") as log:
                process = subprocess.Popen(
                    [
                        cli,
                        "dev",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(port),
                        "--no-browser",
                        "--no-reload",
                    ],
                    cwd=root,
                    env=env,
                    stdout=log,
                    stderr=log,
                )
                try:
                    with httpx.Client(
                        base_url=f"http://127.0.0.1:{port}", timeout=60, trust_env=False
                    ) as client:
                        for _ in range(200):
                            if process.poll() is not None:
                                break
                            try:
                                if client.get("/ok").is_success:
                                    break
                            except httpx.TransportError:
                                pass
                            time.sleep(0.1)
                        else:
                            self.fail("Agent did not start")
                        if process.poll() is not None:
                            log.seek(0)
                            self.fail(log.read())
                        response = client.post(
                            "/threads",
                            json={"metadata": {"fixture": {"nested": [1, True, None]}}},
                        )
                        response.raise_for_status()
                        thread = response.json()["thread_id"]
                        for tool, expected in [("add", "13"), ("multiply", "42")]:
                            response = client.post(
                                f"/threads/{thread}/runs/wait",
                                json={
                                    "assistant_id": graph,
                                    "input": {
                                        **state,
                                        "messages": [
                                            {
                                                "role": "user",
                                                "content": f"{tool} 6 and 7",
                                            }
                                        ],
                                    },
                                },
                            )
                            response.raise_for_status()
                            result = response.json()
                            self.assertNotIn("__error__", result, result)
                            messages = result["messages"]
                            self.assertTrue(
                                any(
                                    m.get("type") == "tool"
                                    and expected in str(m["content"])
                                    for m in messages
                                ),
                                result,
                            )
                            self.assertIn(expected, str(messages[-1]["content"]))
                        self.assertEqual(len(LocalModel.requests), 4)
                        self.assertTrue(
                            all(
                                {"add", "multiply"}
                                <= {t["function"]["name"] for t in r["tools"]}
                                for r in LocalModel.requests
                            )
                        )
                finally:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
