"""Decides whether a tool may run straight away or needs the user's approval.

The rule is deny-by-default: a tool runs without asking only when a server the
user marked as trusted declares it read-only, or when the user has listed it in
``auto_approved_tools``. Everything else asks first.
"""

from __future__ import annotations

from app.core.config import ServerConfig, Settings
from app.core.tool_registry import ToolInfo


class PermissionPolicy:

    def __init__(self, settings: Settings, servers: list[ServerConfig]) -> None:
        self._auto_approved = set(settings.auto_approved_tools)
        self._trusted = {server.name for server in servers if server.trusted}

    def needs_approval(self, tool: ToolInfo) -> bool:
        if tool.name in self._auto_approved:
            return False

        return not (tool.read_only and tool.server in self._trusted)
