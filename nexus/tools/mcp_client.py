"""Small stdlib-only MCP client for configured stdio and legacy SSE servers."""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import suppress
from pathlib import Path
from typing import Any

from nexus.core.labels import formatted, label
from nexus.tools.registry import Tool, ToolContext, ToolRegistry


class MCPServerConnection:
    """Synchronous JSON-RPC requests backed by a reader thread per transport."""

    def __init__(self, configuration: dict[str, Any]) -> None:
        self.configuration = configuration
        self.name = str(configuration.get("name", "server")).strip()[:64] or "server"
        self.transport = str(configuration.get("transport", "stdio")).casefold()
        self._lock = threading.RLock()
        self._next_id = 0
        self._responses: dict[int, queue.Queue[dict[str, Any]]] = {}
        self._process: subprocess.Popen[str] | None = None
        self._sse_response: Any = None
        self._endpoint = ""
        self._ready = threading.Event()
        self._closed = threading.Event()

    def connect(self) -> None:
        try:
            self._initialize()
        except Exception:
            self.close()
            raise

    def _initialize(self) -> None:
        if self.transport == "stdio":
            self._connect_stdio()
        elif self.transport == "sse":
            self._connect_sse()
        else:
            raise ValueError(f"MCP aktarımı desteklenmiyor: {self.transport}")
        initialized = self.request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "NexusDesktop", "version": "2.2"},
        })
        if not isinstance(initialized, dict):
            raise RuntimeError("MCP sunucusu başlatma yanıtı vermedi.")
        if self.transport == "stdio":
            self._notify("notifications/initialized", {})

    def _connect_stdio(self) -> None:
        command = self.configuration.get("command")
        arguments = self.configuration.get("args", [])
        if not isinstance(command, str) or not command.strip():
            raise ValueError("MCP stdio sunucusunda command alanı boş olamaz.")
        if not isinstance(arguments, list) or any(not isinstance(item, str) for item in arguments):
            raise ValueError("MCP args alanı metinlerden oluşan liste olmalı.")
        env = os.environ.copy()
        supplied_env = self.configuration.get("env", {})
        if isinstance(supplied_env, dict):
            for key, value in supplied_env.items():
                if isinstance(key, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) and isinstance(value, str):
                    env[key] = value
        self._process = subprocess.Popen(
            [command, *arguments], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
            bufsize=1, env=env, shell=False,
        )
        threading.Thread(target=self._read_stdio, daemon=True, name=f"MCP-{self.name}").start()
        self._ready.set()

    def _read_stdio(self) -> None:
        process = self._process
        if process is None or process.stdout is None:
            return
        try:
            for line in process.stdout:
                self._dispatch_line(line)
        except (OSError, ValueError):
            self._closed.set()
        finally:
            self._closed.set()

    def _connect_sse(self) -> None:
        url = str(self.configuration.get("url", "")).strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("MCP SSE sunucusu geçerli bir http(s) url gerektirir.")
        request = urllib.request.Request(url, headers={"Accept": "text/event-stream"})
        response = urllib.request.urlopen(request, timeout=10)
        self._sse_response = response

        def read_events() -> None:
            event_name = "message"
            data_lines: list[str] = []
            try:
                for raw_line in response:
                    line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                    if not line:
                        if data_lines:
                            payload = "\n".join(data_lines)
                            if event_name == "endpoint":
                                self._endpoint = urllib.parse.urljoin(url, payload)
                                self._ready.set()
                            else:
                                self._dispatch_line(payload)
                        event_name, data_lines = "message", []
                    elif line.startswith("event:"):
                        event_name = line[6:].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[5:].lstrip())
            except (OSError, ValueError, urllib.error.URLError):
                self._closed.set()
            finally:
                self._closed.set()

        threading.Thread(target=read_events, daemon=True, name=f"MCP-SSE-{self.name}").start()
        if not self._ready.wait(10):
            raise TimeoutError("MCP SSE sunucusu 10 saniyede endpoint göndermedi.")

    def _dispatch_line(self, line: str) -> None:
        try:
            message = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            return
        if not isinstance(message, dict) or "id" not in message:
            return
        try:
            request_id = int(message["id"])
        except (TypeError, ValueError):
            return
        with self._lock:
            response_queue = self._responses.get(request_id)
        if response_queue is not None:
            response_queue.put(message)

    def _notify(self, method: str, params: dict[str, Any]) -> None:
        payload = {"jsonrpc": "2.0", "method": method, "params": params}
        if self.transport == "stdio":
            process = self._process
            if process is None or process.stdin is None:
                raise RuntimeError("MCP stdio bağlantısı kapalı.")
            process.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
            process.stdin.flush()
        else:
            self._post_sse(payload)

    def request(
        self, method: str, params: dict[str, Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        if self._closed.is_set():
            raise RuntimeError("MCP sunucu bağlantısı kapalı.")
        with self._lock:
            self._next_id += 1
            request_id = self._next_id
            response_queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
            self._responses[request_id] = response_queue
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}
        try:
            if self.transport == "stdio":
                process = self._process
                if process is None or process.stdin is None or process.poll() is not None:
                    raise RuntimeError("MCP stdio sunucusu çalışmıyor.")
                process.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
                process.stdin.flush()
            else:
                self._post_sse(payload)
            deadline = time.monotonic() + 20
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError(f"MCP {method} isteği iptal edildi.")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"MCP {method} isteği zaman aşımına uğradı.")
                try:
                    response = response_queue.get(timeout=min(0.25, remaining))
                    break
                except queue.Empty:
                    if self._closed.is_set():
                        raise RuntimeError("MCP sunucu bağlantısı kapalı.")
                    continue
        finally:
            with self._lock:
                self._responses.pop(request_id, None)
        if "error" in response:
            error = response["error"]
            raise RuntimeError(f"MCP sunucusu hatası: {str(error)[:500]}")
        result = response.get("result", {})
        return result if isinstance(result, dict) else {"value": result}

    def _post_sse(self, payload: dict[str, Any]) -> None:
        if not self._endpoint:
            raise RuntimeError("MCP SSE mesaj endpoint'i alınamadı.")
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self._endpoint, data=body,
            headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                content_type = response.headers.get("Content-Type", "")
                if "application/json" in content_type:
                    self._dispatch_line(response.read(1_000_000).decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            # Legacy SSE servers acknowledge requests with HTTP 202 and publish
            # the JSON-RPC response on the persistent event stream.
            if exc.code != 202:
                raise

    def list_tools(self) -> list[dict[str, Any]]:
        result = self.request("tools/list")
        tools = result.get("tools", [])
        return [tool for tool in tools if isinstance(tool, dict)] if isinstance(tools, list) else []

    def call_tool(
        self, name: str, arguments: dict[str, object],
        cancel_event: threading.Event | None = None,
    ) -> str:
        result = self.request(
            "tools/call", {"name": name, "arguments": arguments}, cancel_event,
        )
        content = result.get("content", [])
        if isinstance(content, list):
            pieces = [str(item.get("text", "")) for item in content if isinstance(item, dict) and item.get("type") == "text"]
            if pieces:
                return "\n".join(pieces)[:30000]
        return json.dumps(result, ensure_ascii=False, default=str)[:30000]

    def close(self) -> None:
        with self._lock:
            self._closed.set()
            self._ready.set()
            response, self._sse_response = self._sse_response, None
            process, self._process = self._process, None
        if response is not None:
            with suppress(OSError, ValueError):
                response.close()
        if process is not None:
            try:
                if process.poll() is None:
                    with suppress(ProcessLookupError):
                        process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=2)
            finally:
                for pipe in (process.stdin, process.stdout, process.stderr):
                    if pipe is not None:
                        with suppress(OSError, ValueError):
                            pipe.close()


class MCPRegisteredTool(Tool):
    intents = frozenset({"MCP_OPS"})
    requires_approval = True

    def __init__(self, connection: MCPServerConnection, definition: dict[str, Any], registered_name: str) -> None:
        self.connection = connection
        self.remote_name = str(definition["name"])
        self.name = registered_name
        self.description = f"[{connection.name}] {str(definition.get('description', 'MCP aracı'))[:1000]}"
        input_schema = definition.get("inputSchema", {"type": "object", "properties": {}})
        self.parameters = input_schema if isinstance(input_schema, dict) else {"type": "object", "properties": {}}

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        if context.cancel_event is not None and context.cancel_event.is_set():
            return "MCP işlemi iptal edildi."
        return self.connection.call_tool(self.remote_name, arguments, context.cancel_event)

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        encoded = json.dumps(arguments, ensure_ascii=False, indent=2, default=str)[:6000]
        return label('MCP aracı için onay', getattr(context.config, "LANGUAGE", "tr")), formatted('Sunucu: {1}\nAraç: {3}\n\nGönderilecek argümanlar:\n{5}', getattr(context.config, "LANGUAGE", "tr"), {'1': f'{self.connection.name}', '3': f'{self.remote_name}', '5': f'{encoded}'})

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        return f"🔌 MCP aracı çalıştırıldı: {self.connection.name} · {self.remote_name}"


class MCPClient:
    def __init__(self, configuration_path: str) -> None:
        self.configuration_path = Path(configuration_path)
        self._connections: list[MCPServerConnection] = []
        self._loaded = False
        self._lock = threading.RLock()
        self.last_error = ""

    def discover(self, registry: ToolRegistry) -> int:
        with self._lock:
            if self._loaded:
                return 0
            self._loaded = True
            try:
                if self.configuration_path.stat().st_size > 1_000_000:
                    self.last_error = "MCP yapılandırma dosyası 1 MB sınırını aşıyor."
                    return 0
                configuration = json.loads(self.configuration_path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return 0
            except (OSError, json.JSONDecodeError) as exc:
                self.last_error = f"MCP yapılandırması okunamadı: {exc}"
                return 0
            servers = configuration.get("servers", []) if isinstance(configuration, dict) else []
            if not isinstance(servers, list):
                self.last_error = "mcp_servers.json içindeki servers alanı liste olmalı."
                return 0
            count = 0
            for server in servers[:32]:
                if not isinstance(server, dict):
                    continue
                connection = MCPServerConnection(server)
                try:
                    connection.connect()
                    self._connections.append(connection)
                    for definition in connection.list_tools()[:128]:
                        remote_name = definition.get("name")
                        if not isinstance(remote_name, str) or not remote_name.strip():
                            continue
                        safe_server = re.sub(r"[^A-Za-z0-9_-]+", "_", connection.name).strip("_")[:30] or "server"
                        safe_tool = re.sub(r"[^A-Za-z0-9_-]+", "_", remote_name).strip("_")[:60] or "tool"
                        tool = MCPRegisteredTool(connection, definition, f"mcp_{safe_server}_{safe_tool}")
                        count += int(registry.register_dynamic_tool(tool))
                except Exception as exc:
                    connection.close()
                    self.last_error = f"MCP sunucusu '{connection.name}' bağlanamadı: {exc}"
            return count

    def close(self) -> None:
        for connection in self._connections:
            connection.close()
        self._connections.clear()
