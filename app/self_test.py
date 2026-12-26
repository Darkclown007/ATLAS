"""Checks a copy of ATLAS from end to end.

    python -m app.self_test FOLDER [QUESTION]

It opens the window without showing it, runs a tool on every server, reads the
dashboard, runs the PC check-up, reads a study file, and asks the question if there is
one. The result goes to report.json
and window.png in the folder. The installer uses it to check what it installed.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import Qt

from app.core.chat_store import ChatStore
from app.core.config import PROJECT_ROOT, Settings, load_servers
from app.core.logging_setup import setup_logging
from app.gui.main_window import MainWindow, create_application
from app.study.material import MaterialError, read_parts

# One quick tool per server, with arguments that work on any computer.
CHECKS = {
    "get_memory_usage": {},
    "get_network_interfaces": {},
    "find_definitions": {"name": "no_such_name"},
    "list_directory": {},
    "summarise_document": {"path": "note.txt"},
}


def self_test(folder: Path, question: str | None = None) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "note.txt").write_text(
        "The self test of ATLAS reads this sentence from a small document. " * 5,
        encoding="utf-8",
    )
    application = create_application()
    settings = Settings(workspace=str(folder), allowed_roots=[str(folder)])
    window = MainWindow(
        settings, load_servers(), ChatStore(folder / "chats"), folder / "study"
    )
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()

    def wait(condition, seconds: float) -> bool:
        end = time.monotonic() + seconds

        while time.monotonic() < end:
            application.processEvents()

            if condition():
                return True

            time.sleep(0.01)

        return False

    async def run_checks() -> dict[str, str]:
        results = {}

        for tool, arguments in CHECKS.items():
            try:
                await window.backend._atlas.manager.execute_tool(tool, arguments)
                results[tool] = "ok"
            except Exception as error:
                results[tool] = str(error)

        return results

    async def read_study_file() -> str:
        async def run_tool(name: str, arguments: dict):
            manager = window.backend._atlas.manager

            return (await manager.execute_tool(name, arguments)).data

        try:
            inbox = window.backend.study.inbox
            parts = await read_parts(folder / "note.txt", inbox, run_tool, 12_000)

            return "ok" if parts else "no text"
        except MaterialError as error:
            return str(error)

    def run(work):
        future = asyncio.run_coroutine_threadsafe(work, window.backend._loop)
        wait(future.done, 60)

        return future.result(timeout=1)

    label = window._model_label
    started = wait(lambda: label.text().startswith(("Model:", "No model")), 60)
    report = {
        "program": str(PROJECT_ROOT), "started": started, "model": label.text(),
        "tools": {}, "dashboard": False, "checkup": False, "study": "",
    }

    if started:
        report["tools"] = run(run_checks())
        report["study"] = run(read_study_file())
        window.show_page(window.dashboard)
        report["dashboard"] = wait(lambda: bool(window.dashboard._disks), 30)
        window.checkup.run_button.click()
        report["checkup"] = wait(lambda: window.checkup._report is not None, 60)

    if question and window.chat._available:
        window.show_page(window.chat)
        answers: list[str] = []
        window.backend.answer_ready.connect(answers.append)
        window.backend.answer_failed.connect(answers.append)
        window.chat._send(question)
        wait(lambda: bool(answers), 240)
        report["answer"] = answers[0] if answers else None

    wait(lambda: False, 0.3)
    window.grab().save(str(folder / "window.png"))
    window.close()
    report["passed"] = (
        started
        and report["dashboard"]
        and report["checkup"]
        and report["study"] == "ok"
        and all(result == "ok" for result in report["tools"].values())
    )
    (folder / "report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    return report


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage: python -m app.self_test FOLDER [QUESTION]")

    setup_logging()
    outcome = self_test(
        Path(sys.argv[1]).resolve(), sys.argv[2] if len(sys.argv) > 2 else None
    )
    sys.exit(0 if outcome["passed"] else 1)
