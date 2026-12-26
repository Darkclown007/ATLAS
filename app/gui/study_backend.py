"""The study page's side of the backend thread.

Everything here with a leading underscore runs on that thread, which also owns the
saved guides. The window only ever gets copies.
"""

from __future__ import annotations

import asyncio
import copy
import logging
from collections.abc import Awaitable, Callable, Coroutine
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from app.ai.llm_client import LLMError
from app.core.application import AtlasApplication
from app.study.guide import StudyGuide, StudyStore
from app.study.teacher import Progress, Teacher

logger = logging.getLogger(__name__)

STARTING = "ATLAS is still starting. Try again in a moment."


class StudyBackend(QObject):

    listed = Signal(list)       # list of GuideInfo
    opened = Signal(object)     # StudyGuide to show now, or None to close it
    changed = Signal(object)    # StudyGuide, to show if it is open
    progress = Signal(object)   # Progress
    working = Signal(bool)      # whether the model is at work on a guide
    failed = Signal(str)

    def __init__(
        self,
        folder: Path,
        submit: Callable[[Coroutine], None],
        turn: Callable[[], Awaitable[None]],
    ) -> None:
        super().__init__()
        # A folder that the servers may read. Files are only in it while they are read.
        self.inbox = folder / "inbox"
        self._folder = folder
        self._submit = submit
        self._turn = turn
        self._store: StudyStore | None = None
        self._teacher: Teacher | None = None
        self._job: asyncio.Task | None = None
        self._guide: StudyGuide | None = None  # the one the job is about

    # ------------------------------------------------------------------
    # Called from the interface thread
    # ------------------------------------------------------------------

    def create(self, files: list[Path]) -> None:
        self._submit(self._create(files))

    def add_files(self, guide_id: str, files: list[Path]) -> None:
        self._submit(self._add_files(guide_id, files))

    def go_on(self, guide_id: str) -> None:
        self._submit(self._go_on(guide_id))

    def new_quiz(self, guide_id: str) -> None:
        self._submit(self._new_quiz(guide_id))

    def stop(self) -> None:
        self._submit(self.cancel())

    def open(self, guide_id: str) -> None:
        self._submit(self._open(guide_id))

    def rename(self, guide_id: str, title: str) -> None:
        self._submit(self._rename(guide_id, title))

    def delete(self, guide_id: str) -> None:
        self._submit(self._delete(guide_id))

    # ------------------------------------------------------------------
    # Called by the backend, on its thread
    # ------------------------------------------------------------------

    def attach(self, atlas: AtlasApplication) -> None:
        """Use a newly started ATLAS."""
        if self._store is None:
            self._store = StudyStore(self._folder)

        async def run_tool(name: str, arguments: dict):
            return (await atlas.manager.execute_tool(name, arguments)).data

        self._teacher = Teacher(
            atlas.llm, run_tool, self._store, self.inbox,
            atlas.settings.context_tokens, self._announce, self.progress.emit,
            self._turn,
        )
        self.listed.emit(self._store.list())

    async def detach(self) -> None:
        self._teacher = None
        await self.cancel()

    async def cancel(self) -> None:
        job = self._job

        if job:
            job.cancel()
            await asyncio.wait([job], timeout=5)

    # ------------------------------------------------------------------
    # Running on the backend thread
    # ------------------------------------------------------------------

    async def _create(self, files: list[Path]) -> None:
        title = files[0].stem

        if len(files) > 1:
            title += f" and {len(files) - 1} more"

        guide = StudyGuide.start(title)

        async def job(teacher: Teacher) -> None:
            self.opened.emit(copy.deepcopy(guide))

            try:
                await teacher.add_material(guide, files)
            finally:
                if not guide.parts:
                    # Nothing was read, so there is nothing to keep.
                    self._store.delete(guide.id)
                    self.listed.emit(self._store.list())
                    self.opened.emit(None)

            if guide.parts:
                await teacher.work(guide)
            else:
                self.failed.emit("\n".join(guide.problems))

        await self._run(guide, job)

    async def _add_files(self, guide_id: str, files: list[Path]) -> None:
        guide = self._load(guide_id)

        async def job(teacher: Teacher) -> None:
            await teacher.add_material(guide, files)
            await teacher.work(guide)

        await self._run(guide, job)

    async def _go_on(self, guide_id: str) -> None:
        guide = self._load(guide_id)
        await self._run(guide, lambda teacher: teacher.work(guide))

    async def _new_quiz(self, guide_id: str) -> None:
        guide = self._load(guide_id)

        async def job(teacher: Teacher) -> None:
            if not await teacher.new_quiz(guide):
                self.failed.emit("The model gave no usable questions. Try again.")

        await self._run(guide, job)

    async def _run(
        self, guide: StudyGuide | None, job: Callable[[Teacher], Awaitable[None]]
    ) -> None:
        """Run one job. The model can do only one thing at a time."""
        if guide is None:
            return

        if self._teacher is None:
            self.failed.emit(STARTING)
            return

        if self._job:
            self.failed.emit("ATLAS is still working on a study guide. Stop that first.")
            return

        self._job = asyncio.current_task()
        self._guide = guide
        self.working.emit(True)

        try:
            await job(self._teacher)
        except asyncio.CancelledError:
            pass  # What was finished is saved.
        except LLMError as error:
            self.failed.emit(str(error))
        except OSError as error:
            logger.exception("The study guide could not be saved")
            self.failed.emit(f"The study guide could not be saved: {error}")
        except Exception as error:
            logger.exception("The study guide failed")
            self.failed.emit(f"Something went wrong: {error}")
        finally:
            self._job = self._guide = None
            self.working.emit(False)

    async def _open(self, guide_id: str) -> None:
        if guide := self._load(guide_id):
            self.opened.emit(guide)

    async def _rename(self, guide_id: str, title: str) -> None:
        # A job saves its own copy again later, so change that one if there is one.
        guide = self._guide if self._works_on(guide_id) else self._load(guide_id)

        if guide:
            guide.title = title
            self._store.save(guide)
            self._announce(guide)

    async def _delete(self, guide_id: str) -> None:
        if self._works_on(guide_id):
            await self.cancel()

        try:
            self._store.delete(guide_id)
        except OSError as error:
            self.failed.emit(f"The study guide could not be deleted: {error}")

        self.listed.emit(self._store.list())

    def _works_on(self, guide_id: str) -> bool:
        return self._guide is not None and self._guide.id == guide_id

    def _load(self, guide_id: str) -> StudyGuide | None:
        guide = self._store.load(guide_id) if self._store else None

        if guide is None:
            self.failed.emit("This study guide can no longer be read.")

        return guide

    def _announce(self, guide: StudyGuide) -> None:
        self.changed.emit(copy.deepcopy(guide))
        self.listed.emit(self._store.list())
