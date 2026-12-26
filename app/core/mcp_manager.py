"""Generic manager for any number of MCP servers.

The manager knows nothing about what a tool does. It connects to servers,
records the tools they offer, routes calls to the right server and reports
failures.

Each connection lives in its own asyncio task. The MCP client must be closed by
the task that opened it, and separate tasks mean that one crashing server cannot
take the others down.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import deque
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, TextIO

from mcp import Client, MCPError, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.core.config import LOG_DIR, PROJECT_ROOT, ServerConfig
from app.core.tool_registry import ToolInfo, ToolRegistry

logger = logging.getLogger(__name__)

# The MCP SDK starts servers with a minimal environment. nvidia-smi, among other
# Windows programs, does not work without these harmless system locations.
SYSTEM_VARIABLES = (
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA",
    "WINDIR", "COMSPEC", "COMPUTERNAME", "NUMBER_OF_PROCESSORS", "LANG",
)

CONNECT_TIMEOUT = 30.0
DISCONNECT_TIMEOUT = 10.0


class ServerStatus(StrEnum):
    CONNECTING = "connecting"
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    FAILED = "failed"


class ToolExecutionError(RuntimeError):
    """A tool could not be run, or ran and reported a failure."""


@dataclass
class ToolResult:
    """What a tool returned: raw MCP content plus the decoded data."""

    tool: str
    server: str
    content: list
    data: Any
    duration_ms: float

    @property
    def text(self) -> str:
        if isinstance(self.data, str):
            return self.data

        return json.dumps(self.data, indent=2, ensure_ascii=False, default=str)


@dataclass
class ExecutionRecord:
    """One line of the tool execution history."""

    tool: str
    server: str
    arguments: dict
    success: bool
    summary: str
    duration_ms: float
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class _Connection:
    config: ServerConfig
    status: ServerStatus = ServerStatus.CONNECTING
    error: str | None = None
    client: Client | None = None
    task: asyncio.Task | None = None
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    stop: asyncio.Event = field(default_factory=asyncio.Event)


class MCPManager:

    def __init__(
        self,
        environment: dict[str, str] | None = None,
        tool_timeout: float = 150.0,
        history_size: int = 200,
    ) -> None:
        self.tools = ToolRegistry()
        self.history: deque[ExecutionRecord] = deque(maxlen=history_size)
        self._environment = environment or {}
        self._tool_timeout = tool_timeout
        self._connections: dict[str, _Connection] = {}
        self._reconnect_locks: dict[str, asyncio.Lock] = {}
        self._server_log: TextIO | None = None

    # ------------------------------------------------------------------
    # Connections
    # ------------------------------------------------------------------

    async def connect_server(
        self, name: str, command: str, args: list[str] | None = None
    ) -> None:
        """Connect to a server given the command that starts it."""
        await self.connect(ServerConfig(name=name, command=command, args=args or []))

    async def connect(self, config: ServerConfig) -> None:
        """Connect to a server and register its tools. Raises on failure."""
        current = self._connections.get(config.name)

        if current and current.status in (
            ServerStatus.CONNECTED, ServerStatus.CONNECTING
        ):
            raise ValueError(f"Server '{config.name}' is already connected.")

        connection = _Connection(config)
        self._connections[config.name] = connection
        connection.task = asyncio.create_task(
            self._run_connection(connection), name=f"mcp-{config.name}"
        )

        try:
            await asyncio.wait_for(connection.ready.wait(), CONNECT_TIMEOUT)
        except TimeoutError:
            connection.task.cancel()
            await asyncio.wait([connection.task], timeout=DISCONNECT_TIMEOUT)
            connection.status = ServerStatus.FAILED
            connection.error = f"No answer within {CONNECT_TIMEOUT:.0f} seconds"

        if connection.status is not ServerStatus.CONNECTED:
            raise ConnectionError(
                f"Failed to connect to server '{config.name}': {connection.error}"
            )

    async def connect_all(self, configs: list[ServerConfig]) -> dict[str, str]:
        """Connect to every enabled server at once.

        Returns the errors by server name. One bad server does not stop the rest.
        """
        enabled = [config for config in configs if config.enabled]
        results = await asyncio.gather(
            *(self.connect(config) for config in enabled), return_exceptions=True
        )

        return {
            config.name: str(result)
            for config, result in zip(enabled, results)
            if isinstance(result, Exception)
        }

    async def disconnect(self, name: str) -> None:
        connection = self._connections.get(name)

        if connection is None:
            raise ValueError(f"Unknown server: {name}")

        connection.stop.set()

        if connection.task and not connection.task.done():
            _, pending = await asyncio.wait(
                [connection.task], timeout=DISCONNECT_TIMEOUT
            )

            for task in pending:
                task.cancel()

        self.tools.remove_server(name)

    async def reconnect(self, name: str) -> None:
        connection = self._connections.get(name)

        if connection is None:
            raise ValueError(f"Unknown server: {name}")

        await self.disconnect(name)
        await self.connect(connection.config)

    async def disconnect_all(self) -> None:
        await asyncio.gather(
            *(self.disconnect(name) for name in list(self._connections)),
            return_exceptions=True,
        )
        self._connections.clear()
        self.tools.clear()

        if self._server_log:
            self._server_log.close()
            self._server_log = None

        logger.info("All MCP servers disconnected")

    async def _run_connection(self, connection: _Connection) -> None:
        """Own one client from opening to closing."""
        name = connection.config.name

        try:
            async with Client(self._transport(connection.config)) as client:
                tools = await self._discover(client, name)
                self.tools.add_server_tools(name, tools)
                connection.client = client
                connection.status = ServerStatus.CONNECTED
                connection.ready.set()
                logger.info("Connected to '%s' with %d tools", name, len(tools))
                await connection.stop.wait()

            connection.status = ServerStatus.DISCONNECTED

        except Exception as error:
            connection.status = ServerStatus.FAILED
            connection.error = _describe(error)
            logger.error("Server '%s' failed: %s", name, connection.error)

        finally:
            connection.client = None
            connection.ready.set()

            # A reconnect may already have replaced this connection.
            if self._connections.get(name) is connection:
                self.tools.remove_server(name)

    def _transport(self, config: ServerConfig):
        if config.url:
            return config.url

        command, args = config.launch_command()
        parameters = StdioServerParameters(
            command=command,
            args=args,
            env={
                **{k: os.environ[k] for k in SYSTEM_VARIABLES if k in os.environ},
                **self._environment,
                **config.env,
            },
            cwd=config.cwd or str(PROJECT_ROOT),
        )

        # Server messages go to a file: a windowed app has no stderr to share.
        if self._server_log is None:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            self._server_log = open(
                LOG_DIR / "servers.log", "a", encoding="utf-8", errors="replace"
            )

        return stdio_client(parameters, errlog=self._server_log)

    @staticmethod
    async def _discover(client: Client, server: str) -> list[ToolInfo]:
        tools: list[ToolInfo] = []
        cursor: str | None = None

        while True:
            page = await client.list_tools(cursor=cursor)

            for tool in page.tools:
                hints = tool.annotations
                tools.append(ToolInfo(
                    name=tool.name,
                    server=server,
                    description=tool.description or "",
                    input_schema=tool.input_schema,
                    read_only=bool(hints and hints.read_only_hint),
                ))

            cursor = page.next_cursor

            if not cursor:
                return tools

    # ------------------------------------------------------------------
    # Information
    # ------------------------------------------------------------------

    def list_tools(self) -> list[ToolInfo]:
        return list(self.tools)

    def list_servers(self) -> list[dict]:
        return [
            {
                "name": name,
                "description": connection.config.description,
                "status": str(connection.status),
                "error": connection.error,
                "tools": [tool.name for tool in self.tools.for_server(name)],
            }
            for name, connection in self._connections.items()
        ]

    def print_tools(self) -> None:
        print("\n========== ATLAS TOOL REGISTRY ==========\n")

        for tool in self.tools:
            print(f"Tool: {tool.name}")
            print(f"Server: {tool.server}")
            print(f"Description: {tool.description}")
            print(f"Input Schema: {tool.input_schema}")
            print("-----------------------------------------")

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------

    async def execute_tool(
        self,
        tool_name: str,
        arguments: dict | None = None,
        *,
        record: bool = True,
    ) -> ToolResult:
        """Run a tool on whichever server provides it.

        ``record=False`` keeps routine polling out of the history.
        """
        arguments = arguments or {}
        tool = self.tools.get(tool_name)

        if tool is None:
            raise ToolExecutionError(f"Tool '{tool_name}' does not exist.")

        started = time.perf_counter()

        try:
            raw = await self._call(tool, arguments)
            data = _decode(raw)

            if raw.is_error:
                message = data if isinstance(data, str) else json.dumps(data)
                raise ToolExecutionError(message or f"{tool_name} failed.")

        except ToolExecutionError as error:
            if record:
                self._record(tool, arguments, False, str(error), started)
            raise

        result = ToolResult(
            tool=tool_name,
            server=tool.server,
            content=raw.content,
            data=data,
            duration_ms=(time.perf_counter() - started) * 1000,
        )

        if record:
            self._record(tool, arguments, True, result.text, started)

        return result

    async def _call(self, tool: ToolInfo, arguments: dict):
        connection = self._connections.get(tool.server)
        client = connection.client if connection else None

        if client is None:
            raise ToolExecutionError(f"Server '{tool.server}' is not connected.")

        try:
            return await asyncio.wait_for(
                client.call_tool(tool.name, arguments), self._tool_timeout
            )

        except TimeoutError:
            raise ToolExecutionError(
                f"{tool.name} did not finish within {self._tool_timeout:.0f} seconds."
            ) from None

        except MCPError as error:
            # The server answered with a protocol error, or it has gone away.
            if await self._is_alive(client):
                raise ToolExecutionError(str(error)) from error

            await self._recover(tool.server, connection)
            raise ToolExecutionError(
                f"The '{tool.server}' server stopped while running {tool.name}. "
                "It has been restarted; the call was not repeated."
            ) from error

        except Exception as error:
            logger.exception("Unexpected failure calling %s", tool.name)
            await self._recover(tool.server, connection)
            raise ToolExecutionError(
                f"Lost contact with the '{tool.server}' server: {_describe(error)}"
            ) from error

    @staticmethod
    async def _is_alive(client: Client) -> bool:
        try:
            await asyncio.wait_for(client.list_tools(cache_mode="bypass"), 5)
            return True
        except Exception:
            return False

    async def _recover(self, name: str, broken: _Connection) -> None:
        """Restart a server that died, once, however many calls noticed."""
        lock = self._reconnect_locks.setdefault(name, asyncio.Lock())

        async with lock:
            if self._connections.get(name) is not broken:
                return

            logger.warning("Restarting server '%s'", name)

            with suppress(ConnectionError, ValueError):
                await self.reconnect(name)

    def _record(
        self, tool: ToolInfo, arguments: dict, success: bool, text: str, started: float
    ) -> None:
        duration = (time.perf_counter() - started) * 1000
        summary = text if len(text) <= 4000 else text[:4000] + "\n... (shortened)"
        self.history.append(ExecutionRecord(
            tool.name, tool.server, arguments, success, summary, duration
        ))
        logger.info(
            "Tool %s/%s %s in %.0f ms",
            tool.server, tool.name, "succeeded" if success else "failed", duration,
        )


def _decode(result) -> Any:
    """Turn an MCP result into plain Python data."""
    structured = result.structured_content

    if structured is not None:
        # The SDK wraps lists and scalars as {"result": ...}.
        if isinstance(structured, dict) and set(structured) == {"result"}:
            return structured["result"]

        return structured

    decoded = []

    for item in result.content:
        text = getattr(item, "text", None)

        if text is None:
            decoded.append(f"[{item.type} content]")
            continue

        try:
            decoded.append(json.loads(text))
        except json.JSONDecodeError:
            decoded.append(text)

    return decoded[0] if len(decoded) == 1 else decoded


def _describe(error: BaseException) -> str:
    """A readable message, looking inside the groups that task groups raise."""
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]

    return str(error) or type(error).__name__
