"""The central registry of tools discovered from connected MCP servers."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ToolInfo:
    """One tool, and which server provides it."""

    name: str
    server: str
    description: str = ""
    input_schema: dict = field(default_factory=dict)
    read_only: bool = False


class ToolRegistry:

    def __init__(self) -> None:
        self._tools: dict[str, ToolInfo] = {}

    def add_server_tools(self, server: str, tools: list[ToolInfo]) -> None:
        """Register a server's tools, all of them or none of them."""
        seen: set[str] = set()

        for tool in tools:
            existing = self._tools.get(tool.name)

            if tool.name in seen or (existing and existing.server != server):
                owner = existing.server if existing else server
                raise ValueError(
                    f"Duplicate tool name detected: {tool.name} "
                    f"(already provided by '{owner}')"
                )

            seen.add(tool.name)

        self.remove_server(server)
        self._tools.update({tool.name: tool for tool in tools})

    def remove_server(self, server: str) -> None:
        self._tools = {n: t for n, t in self._tools.items() if t.server != server}

    def get(self, name: str) -> ToolInfo | None:
        return self._tools.get(name)

    def for_server(self, server: str) -> list[ToolInfo]:
        return [tool for tool in self._tools.values() if tool.server == server]

    def clear(self) -> None:
        self._tools.clear()

    def __iter__(self) -> Iterator[ToolInfo]:
        return iter(list(self._tools.values()))

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: str) -> bool:
        return name in self._tools
