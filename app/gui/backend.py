"""Runs ATLAS on a background thread and reports to the interface by signals.

The interface must stay responsive while a model thinks, so the asyncio side
lives on its own thread. Qt delivers signals across threads safely; nothing else
is shared between the two.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from app.ai.agent import AgentEvent
from app.ai.llm_client import LLMError
from app.core.application import AtlasApplication
from app.core.checkup import run_checkup
from app.core.config import STUDY_DIR, ServerConfig, Settings
from app.core.mcp_manager import ToolExecutionError
from app.core.tool_registry import ToolInfo
from app.gui.study_backend import StudyBackend

logger = logging.getLogger(__name__)

# The dashboard's readings, and the tool that provides each one.
DASHBOARD_TOOLS = {
    "cpu": "get_cpu_usage",
    "memory": "get_memory_usage",
    "gpu": "get_gpu_info",
    "disk": "get_disk_usage",
}


class ApprovalRequest:
    """A tool waiting for the user's yes or no."""

    def __init__(self, tool: ToolInfo, arguments: dict) -> None:
        self.tool = tool
        self.arguments = arguments
        self._loop = asyncio.get_running_loop()
        self._future = self._loop.create_future()

    async def wait(self) -> bool:
        return await self._future

    def answer(self, allowed: bool) -> None:
        """Called from the interface thread."""
        def deliver() -> None:
            if not self._future.done():
                self._future.set_result(allowed)

        self._loop.call_soon_threadsafe(deliver)


class Backend(QObject):

    ready = Signal(dict)              # errors by server name
    model_ready = Signal(str)
    model_failed = Signal(str)
    models_listed = Signal(list)
    agent_event = Signal(object)      # AgentEvent
    conversation_changed = Signal(object)  # the model's messages, before an answer
    answer_ready = Signal(str)
    answer_failed = Signal(str)
    approval_needed = Signal(object)  # ApprovalRequest
    approval_withdrawn = Signal()
    servers_changed = Signal(list)
    history_changed = Signal(list)
    dashboard_updated = Signal(dict)
    checkup_ready = Signal(object)    # Report
    checkup_failed = Signal(str)
    notice = Signal(str)

    def __init__(self, study_folder: Path = STUDY_DIR) -> None:
        super().__init__()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, name="atlas", daemon=True)
        self._atlas: AtlasApplication | None = None
        self._question: asyncio.Task | None = None
        # Kept here as well, so that a restart does not lose the conversation.
        self._messages: list[dict] = []
        self._lifecycle = asyncio.Lock()
        self._reading_dashboard = False
        # Set while no question is being answered: the chat goes before the study page.
        self._chat_idle = asyncio.Event()
        self._chat_idle.set()
        self.study = StudyBackend(study_folder, self._submit, self._chat_idle.wait)

    # ------------------------------------------------------------------
    # Called from the interface thread
    # ------------------------------------------------------------------

    def start(self, settings: Settings, servers: list[ServerConfig]) -> None:
        """Start ATLAS, or restart it with different settings."""
        if not self._thread.is_alive():
            self._thread.start()

        self._submit(self._start(settings, servers))

    def ask(self, question: str) -> None:
        self._submit(self._ask(question))

    def cancel(self) -> None:
        self._loop.call_soon_threadsafe(self._cancel_question)

    def open_conversation(self, messages: list[dict]) -> None:
        """Go on with an earlier conversation, or start a new one with []."""
        self._submit(self._open_conversation(messages))

    def reconnect(self, server: str) -> None:
        self._submit(self._reconnect(server))

    def refresh_dashboard(self) -> None:
        self._submit(self._read_dashboard())

    def check_pc(self) -> None:
        self._submit(self._check_pc())

    def check_model(self) -> None:
        self._submit(self._check_model())

    def shutdown(self) -> None:
        """Stop the servers and wait for them, so none is left running."""
        if not self._thread.is_alive():
            return

        future = asyncio.run_coroutine_threadsafe(self._shut_down(), self._loop)

        try:
            future.result(timeout=20)
        except Exception:
            logger.exception("ATLAS did not stop cleanly")

        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)

    # ------------------------------------------------------------------
    # Running on the background thread
    # ------------------------------------------------------------------

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _submit(self, coroutine) -> None:
        async def guarded() -> None:
            try:
                await coroutine
            except Exception as error:
                logger.exception("Background task failed")
                self.notice.emit(f"Something went wrong: {error}")

        asyncio.run_coroutine_threadsafe(guarded(), self._loop)

    async def _start(self, settings: Settings, servers: list[ServerConfig]) -> None:
        async with self._lifecycle:
            await self._stop()
            atlas = AtlasApplication(settings, servers, self.study.inbox)
            errors = await atlas.start()
            atlas.agent.restore(self._messages)
            self._atlas = atlas
            self.study.attach(atlas)

        self._publish()
        self.ready.emit(errors)
        await self._check_model()

    async def _shut_down(self) -> None:
        async with self._lifecycle:
            await self._stop()

    async def _stop(self) -> None:
        self._cancel_question()
        await self.study.detach()

        if self._question:
            await asyncio.wait([self._question], timeout=5)

        atlas, self._atlas = self._atlas, None

        if atlas:
            await atlas.stop()

    async def _check_model(self) -> None:
        atlas = self._atlas

        if atlas is None:
            return

        try:
            self.models_listed.emit(await atlas.llm.list_models())
            self.model_ready.emit(await atlas.llm.prepare())
        except LLMError as error:
            self.model_failed.emit(str(error))

    def _cancel_question(self) -> None:
        if self._question and not self._question.done():
            self._question.cancel()

    async def _ask(self, question: str) -> None:
        atlas = self._atlas

        if atlas is None:
            self.answer_failed.emit("ATLAS is still starting. Try again in a moment.")
            return

        self._question = asyncio.current_task()
        self._chat_idle.clear()

        try:
            answer = await atlas.ask(question, self._forward, self._request_approval)
            report, text = self.answer_ready, answer
        except LLMError as error:
            report, text = self.answer_failed, str(error)
        except asyncio.CancelledError:
            report, text = self.answer_failed, "Stopped."
        except Exception as error:
            logger.exception("The question failed")
            report, text = self.answer_failed, f"Something went wrong: {error}"

        self._question = None
        self._chat_idle.set()
        self._messages = atlas.agent.messages
        self.conversation_changed.emit(self._messages)
        report.emit(text)
        self._publish()

    async def _forward(self, event: AgentEvent) -> None:
        self.agent_event.emit(event)

        if event.kind == "tool_end":
            self._publish()

    async def _request_approval(self, tool: ToolInfo, arguments: dict) -> bool:
        request = ApprovalRequest(tool, arguments)
        self.approval_needed.emit(request)

        try:
            return await request.wait()
        except asyncio.CancelledError:
            self.approval_withdrawn.emit()
            raise

    async def _open_conversation(self, messages: list[dict]) -> None:
        self._messages = messages

        if self._atlas:
            self._atlas.agent.restore(messages)

    async def _reconnect(self, server: str) -> None:
        if self._atlas is None:
            return

        try:
            await self._atlas.manager.reconnect(server)
        except (ConnectionError, ValueError) as error:
            self.notice.emit(str(error))

        self._publish()

    async def _read_dashboard(self) -> None:
        # Skip a turn rather than queue up when readings are slow.
        if self._atlas is None or self._reading_dashboard:
            return

        self._reading_dashboard = True
        manager = self._atlas.manager

        async def read(tool: str):
            try:
                return (await manager.execute_tool(tool, record=False)).data
            except ToolExecutionError as error:
                return {"error": str(error)}

        try:
            values = await asyncio.gather(*map(read, DASHBOARD_TOOLS.values()))
            self.dashboard_updated.emit(dict(zip(DASHBOARD_TOOLS, values)))
        finally:
            self._reading_dashboard = False

    async def _check_pc(self) -> None:
        atlas = self._atlas

        if atlas is None:
            self.checkup_failed.emit("ATLAS is still starting. Try again in a moment.")
            return

        async def run_tool(name: str, arguments: dict):
            return (await atlas.manager.execute_tool(name, arguments)).data

        try:
            self.checkup_ready.emit(await run_checkup(run_tool))
        except Exception as error:
            logger.exception("The check-up failed")
            self.checkup_failed.emit(f"The check-up failed: {error}")

        self._publish()

    def _publish(self) -> None:
        if self._atlas:
            self.servers_changed.emit(self._atlas.manager.list_servers())
            self.history_changed.emit(list(self._atlas.manager.history))
