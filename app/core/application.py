"""The ATLAS application: creates the parts and connects them to each other.

Both the desktop interface and the terminal use this class, so they behave alike.
"""

from __future__ import annotations

import logging
from pathlib import Path

from app.ai.agent import Agent, ApprovalHandler, EventHandler
from app.ai.llm_client import OllamaClient
from app.ai.tool_selector import ToolSelector
from app.core.config import ServerConfig, Settings, load_servers, load_settings
from app.core.mcp_manager import MCPManager
from app.core.permissions import PermissionPolicy

logger = logging.getLogger(__name__)


class AtlasApplication:

    def __init__(
        self,
        settings: Settings | None = None,
        servers: list[ServerConfig] | None = None,
        extra_folder: Path | None = None,
    ) -> None:
        """``extra_folder`` may be read by the servers besides the allowed folders."""
        self.settings = settings or load_settings()
        self.servers = servers if servers is not None else load_servers()
        self.manager = MCPManager(
            self.settings.server_environment(extra_folder),
            self.settings.tool_timeout_seconds,
        )
        self.llm = OllamaClient(self.settings)
        self.agent = Agent(
            self.llm,
            self.manager,
            ToolSelector(self.servers, self.settings.max_tools_per_request),
            PermissionPolicy(self.settings, self.servers),
            self.settings,
        )

    async def start(self) -> dict[str, str]:
        """Connect to every enabled server. Returns errors by server name."""
        errors = await self.manager.connect_all(self.servers)
        logger.info(
            "ATLAS started: %d tools, %d server errors",
            len(self.manager.tools), len(errors),
        )

        return errors

    async def ask(
        self,
        request: str,
        on_event: EventHandler | None = None,
        approve: ApprovalHandler | None = None,
    ) -> str:
        return await self.agent.ask(request, on_event, approve)

    async def stop(self) -> None:
        await self.manager.disconnect_all()
        await self.llm.close()

    async def __aenter__(self) -> AtlasApplication:
        try:
            await self.start()
        except BaseException:
            await self.stop()
            raise

        return self

    async def __aexit__(self, *_) -> None:
        await self.stop()
