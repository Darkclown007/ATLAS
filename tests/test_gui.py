"""Drives the real window and real servers, without a language model."""

import asyncio
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from app.ai.agent import AgentEvent
from app.core.chat_store import ChatStore
from app.core.config import ConfigError, Settings, load_servers, load_settings
from app.core.tool_registry import ToolInfo
from app.gui import main_window as window_module
from app.gui.backend import ApprovalRequest
from app.gui.servers_page import parse_target
from app.gui.theme import apply_theme


@pytest.fixture(scope="module")
def application():
    application = QApplication.instance() or QApplication([])
    application.setStyle("Fusion")
    apply_theme(application)

    return application


def wait_for(application, condition, seconds=20):
    end = time.monotonic() + seconds

    while time.monotonic() < end:
        application.processEvents()

        if condition():
            return True

        time.sleep(0.01)

    return False


@pytest.fixture
def window(application, tmp_path, monkeypatch):
    # Never touch the user's own configuration.
    monkeypatch.setattr(
        window_module, "save_settings",
        lambda s: save_to(tmp_path / "settings.json", s),
    )
    # Nothing listens on port 9, so the model is reliably unavailable.
    settings = Settings(ollama_url="http://127.0.0.1:9")
    window = window_module.MainWindow(
        settings, load_servers()[:1], ChatStore(tmp_path / "chats"), tmp_path / "study"
    )
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()
    assert wait_for(application, lambda: window._model_label.text() == "No model")
    yield window
    window.close()


def save_to(path, settings):
    from app.core.config import save_settings

    save_settings(settings, path)


def test_missing_ollama_is_explained(window):
    assert "Start Ollama" in window.chat._status.text()
    assert not window.chat._send_button.isEnabled()


def test_logo_is_shown_next_to_the_name(window):
    assert window.logo.isVisible()
    assert not window.logo.pixmap().isNull()


def test_welcome_shows_until_the_first_message(application, window):
    chat = window.chat
    assert chat._welcome.isVisible() and not chat._scroll.isVisible()

    chat.show_failure("Something went wrong")
    assert chat._scroll.isVisible() and not chat._welcome.isVisible()

    chat._start_new()
    assert chat._welcome.isVisible() and not chat._scroll.isVisible()


def ask(window, question, answer):
    """Ask in the window, and answer in place of the model."""
    window.chat.set_available(True, "")
    window.chat._send(question)
    messages = (window._open_chat.messages or []) + [
        {"role": "user", "content": question}, {"role": "assistant", "content": answer}
    ]
    window.backend.conversation_changed.emit(messages)
    window.backend.answer_ready.emit(answer)


def titles(window):
    items = window.chats.items

    return [items.item(row).text() for row in range(items.count())]


def click(application, window, title):
    items = window.chats.items
    item = next(i for i in map(items.item, range(items.count())) if i.text() == title)
    QTest.mouseClick(
        items.viewport(), Qt.MouseButton.LeftButton,
        pos=items.visualItemRect(item).center(),
    )
    application.processEvents()


@pytest.fixture
def offline(window):
    """The window, with questions kept away from the backend."""
    window.chat.question_asked.disconnect(window.backend.ask)

    return window


def test_previous_chats_can_be_opened_and_continued(application, offline):
    window = offline
    assert window.chats._empty.isVisible()

    ask(window, "How hot is it?", "40 degrees")
    window.chat._start_new()
    ask(window, "How full is my disk?", "81%")
    assert titles(window) == ["How full is my disk?", "How hot is it?"]

    window.show_page(window.dashboard)
    click(application, window, "How hot is it?")
    assert window.navigation.currentRow() == 0
    assert [e["text"] for e in window.chat.entries()] == ["How hot is it?", "40 degrees"]
    assert wait_for(application, lambda: len(window.backend._messages) == 2)
    assert window.backend._messages[0]["content"] == "How hot is it?"

    # Going on moves it to the top, and does not make a third chat.
    ask(window, "And now?", "41 degrees")
    assert titles(window) == ["How hot is it?", "How full is my disk?"]
    assert len(window._store.load(window._open_chat.id).entries) == 4


def test_chats_are_listed_after_a_restart(application, offline, tmp_path):
    ask(offline, "How hot is it?", "40 degrees")
    again = window_module.MainWindow(
        Settings(ollama_url="http://127.0.0.1:9"), [], ChatStore(tmp_path / "chats"),
        tmp_path / "study",
    )
    again.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    again.show()
    click(application, again, "How hot is it?")

    assert [e["text"] for e in again.chat.entries()] == ["How hot is it?", "40 degrees"]
    again.close()


def test_the_list_waits_for_the_answer(offline):
    offline.chat.set_available(True, "")
    offline.chat._send("How hot is it?")
    # The question is saved at once, but another chat cannot be opened yet.
    assert titles(offline) == ["How hot is it?"]
    assert not offline.chats.items.isEnabled()

    offline.backend.answer_failed.emit("Stopped.")
    assert offline.chats.items.isEnabled()
    saved = offline._store.load(offline._open_chat.id)
    assert [e["kind"] for e in saved.entries] == ["user", "error"]


@pytest.mark.parametrize("button, left", [("Delete", []), ("Cancel", ["Secret"])])
def test_deleting_a_chat_is_confirmed(application, offline, button, left):
    ask(offline, "Secret", "ok")
    offline._ask_to_delete(offline._open_chat.id)
    box = offline.findChildren(QMessageBox)[-1]
    assert box.defaultButton().text() == "Cancel"

    next(b for b in box.buttons() if b.text() == button).click()
    application.processEvents()

    assert titles(offline) == left
    assert offline.chat._welcome.isVisible() == (not left)


def test_dashboard_shows_real_readings(application, window):
    window.show_page(window.dashboard)

    assert wait_for(application, lambda: window.dashboard._disks)
    assert window.dashboard._memory._value.text().endswith("%")


def test_checkup_runs_and_can_be_repeated(application, window):
    page = window.checkup

    for _ in range(2):
        page._report = None
        page.run_button.click()
        assert not page.run_button.isEnabled()
        assert wait_for(application, lambda: page._report is not None, 40)

        # Only the system server runs in this test, so the internet is not checked.
        assert page._cards.count() == len(page._report.findings) >= 5
        assert "1 not checked" in page._status.text()

    page._copy_button.click()
    assert "Memory (" in QApplication.clipboard().text()


def test_a_conversation_is_drawn(application, window):
    asked = []
    window.chat.question_asked.disconnect()
    window.chat.question_asked.connect(asked.append)
    window.chat.set_available(True, "")
    window.chat._input.setPlainText("How hot is it?")
    window.chat._send_typed()
    assert asked == ["How hot is it?"]
    assert window.chat._send_button.text() == "Stop"

    window.chat.show_event(AgentEvent("tool_start", tool="get_gpu_info"))
    window.chat.show_event(AgentEvent("tool_end", tool="get_gpu_info"))
    window.chat.show_event(AgentEvent("text", text="40 deg"))
    window.chat.show_answer("40 degrees")

    assert window.chat._reply._label.text() == "40 degrees"
    assert window.chat._send_button.text() == "Send"
    # The question, the tool line, the answer, and the stretch below them.
    assert window.chat._messages.count() == 4


@pytest.mark.parametrize("button, expected", [("Allow once", True), ("Don't allow", False)])
def test_approval_dialog(application, window, button, expected):
    async def make():
        return ApprovalRequest(ToolInfo("run_tests", "coding", "Runs tests"), {"path": "x"})

    loop = asyncio.new_event_loop()
    request = loop.run_until_complete(make())
    window._ask_approval(request)
    box = window._approval

    assert "run_tests" in box.text()
    assert box.defaultButton().text() == "Don't allow"

    next(b for b in box.buttons() if b.text() == button).click()
    application.processEvents()

    assert loop.run_until_complete(asyncio.wait_for(request.wait(), 2)) is expected
    loop.close()


def test_settings_are_checked_and_saved(application, window, tmp_path):
    page = window.settings_page
    page._workspace.setText("C:/no/such/folder")
    page._save()
    assert "does not exist" in page._message.text()
    assert not (tmp_path / "settings.json").exists()

    page._workspace.setText(str(tmp_path))
    page._steps.setValue(5)
    page._save()
    saved = load_settings(tmp_path / "settings.json")

    assert (saved.max_steps, saved.workspace) == (5, str(tmp_path))


def test_server_page_lists_tools(window):
    item = window.servers_page._tree.topLevelItem(0)

    assert item.text(0) == "system"
    assert item.text(1) == "connected, 5 tools"


def test_history_lists_what_ran(window):
    from datetime import datetime

    window.history.set_records([SimpleNamespace(
        tool="ping_host", server="network", arguments={"host": "x"}, success=False,
        summary="timed out", duration_ms=1500, timestamp=datetime.now(),
    )])
    window.history._table.selectRow(0)

    assert window.history._table.item(0, 3).text() == "Failed"
    assert "timed out" in window.history._details.toPlainText()


def test_reading_a_server_address():
    assert parse_target("https://a.b/mcp") == {"url": "https://a.b/mcp"}
    assert parse_target(r'"C:\Program Files\x.exe" -y C:\data') == {
        "command": r"C:\Program Files\x.exe", "args": ["-y", r"C:\data"]
    }

    with pytest.raises(ConfigError):
        parse_target("  ")
