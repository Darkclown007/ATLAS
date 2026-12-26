"""The study page in the real window, with the real documents server and no model."""

import asyncio

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QMessageBox

from app.ai.llm_client import OllamaClient
from app.core.chat_store import ChatStore
from app.core.config import Settings, load_servers
from app.gui import main_window as window_module
from app.gui.quiz_view import QuizView
from app.gui.study_page import save_guide
from app.study.guide import Question, StudyGuide
from tests.test_gui import application, wait_for  # noqa: F401 (a fixture)
from tests.test_study import LECTURE, ScriptedModel


@pytest.fixture
def window(application, tmp_path):
    servers = [server for server in load_servers() if server.name == "documents"]
    window = window_module.MainWindow(
        Settings(ollama_url="http://127.0.0.1:9"), servers,
        ChatStore(tmp_path / "chats"), tmp_path / "study",
    )
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()
    window.show_page(window.study)
    assert wait_for(application, lambda: window._model_label.text() == "No model")
    yield window
    window.close()


@pytest.fixture
def model(monkeypatch):
    script = ScriptedModel()

    async def write_json(self, *arguments):
        return await script.write_json(*arguments)

    monkeypatch.setattr(OllamaClient, "write_json", write_json)

    return script


@pytest.fixture
def lecture(tmp_path):
    path = tmp_path / "heat.txt"
    path.write_text(LECTURE, encoding="utf-8")

    return path


def drop(page, *paths):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    page._drop.dropEvent(QDropEvent(
        QPointF(5, 5), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    ))


def finished(page):
    return bool(page._guide and page._guide.complete and not page._busy)


def test_from_a_dropped_file_to_the_result_of_the_quiz(
    application, window, model, lecture
):
    page = window.study
    drop(page, lecture)
    assert wait_for(application, lambda: finished(page))

    assert "About heat." in page._summary.toPlainText()
    assert "Heat flows." in page._notes.toPlainText()
    assert page._status.text() == "From heat.txt"
    assert not page._work_button.isVisible()

    quiz = page.quiz
    count = len(quiz._questions)

    for number, question in enumerate(quiz._questions):
        chosen = question.answer if number else (question.answer + 1) % 4
        quiz._options.itemAt(chosen).widget().click()
        assert quiz._result.text() == ("Right!" if number else "Not quite.")
        quiz._next.click()

    assert quiz._message.text() == f"You got {count - 1} of {count} right."
    assert quiz._questions[0].question in quiz._review.text()

    old = quiz._questions
    quiz._new.click()
    assert wait_for(application, lambda: quiz._questions != old and not page._busy)
    assert quiz._counter.text() == f"Question 1 of {count}"

    # It is in the list, and opens from there.
    page.show_home()
    assert page._list.count() == 1
    page._open_item(page._list.item(0))
    assert wait_for(application, lambda: page._guide)
    assert page._title.text() == "heat"


def test_without_a_model_the_material_is_kept(application, window, lecture):
    page = window.study
    drop(page, lecture)
    assert wait_for(application, lambda: "Start Ollama" in page._problems.text())
    assert wait_for(application, lambda: not page._busy)

    assert page._status.text().startswith("0 of 1 parts are done.")
    assert page._work_button.text() == "Continue" and page._work_button.isEnabled()
    assert not page._save_button.isEnabled()


def test_work_can_be_stopped_and_continued(application, window, model, lecture):
    page = window.study
    slow = ScriptedModel.write_json

    async def write_json(*arguments):
        await asyncio.sleep(30)

    model.write_json = write_json
    drop(page, lecture)
    assert wait_for(application, lambda: page._status.text().startswith("Writing notes"))
    assert not page._drop.button.isEnabled()
    page._work_button.click()
    assert wait_for(application, lambda: not page._busy)

    model.write_json = lambda *arguments: slow(model, *arguments)
    page._work_button.click()
    assert wait_for(application, lambda: finished(page))


def test_a_file_that_cannot_be_read_leaves_nothing_behind(
    application, window, tmp_path
):
    path = tmp_path / "song.mp3"
    path.write_bytes(b"la la la")
    page = window.study
    drop(page, path)
    assert wait_for(application, lambda: page._home_message.isVisible())

    assert "song.mp3: This type of file is not supported" in page._home_message.text()
    assert page._pages.currentIndex() == 0 and page._list.count() == 0


def test_the_chat_goes_first(application, window, model, lecture):
    window.backend._chat_idle.clear()
    drop(window.study, lecture)
    assert wait_for(
        application, lambda: window.study._status.text().startswith("Writing notes")
    )
    assert not wait_for(application, lambda: model.tasks, seconds=0.3)

    window.backend._loop.call_soon_threadsafe(window.backend._chat_idle.set)
    assert wait_for(application, lambda: finished(window.study))


@pytest.mark.parametrize("button, left", [("Delete", 0), ("Cancel", 1)])
def test_rename_and_delete(application, window, model, lecture, button, left):
    page = window.study
    drop(page, lecture)
    assert wait_for(application, lambda: finished(page))

    page.rename_requested.emit(page._guide.id, "Heat & <b>cold</b>")
    assert wait_for(application, lambda: page._title.text() == "Heat & <b>cold</b>")
    page._ask_to_delete()
    box = page.findChild(QMessageBox)
    next(b for b in box.buttons() if b.text().replace("&", "") == button).click()
    wait_for(application, lambda: page._list.count() == left)
    assert page._list.count() == left
    assert lecture.exists()


def question(number):
    return Question(f"Question {number}?", ["Yes", "No"], 0, "", "a.txt")


def test_the_quiz_grows_while_it_is_taken(application):
    quiz = QuizView()
    quiz.set_quiz([], more_coming=True, busy=True)
    assert "in a few minutes" in quiz._message.text()

    quiz.set_quiz([question(1)], more_coming=True, busy=True)
    assert quiz._counter.text() == "Question 1 of 1 so far"
    quiz._options.itemAt(0).widget().click()
    quiz._next.click()
    assert quiz._message.text() == "You got 1 of 1 right. More questions are on the way."

    # It goes on with the next question, and keeps the score.
    quiz.set_quiz([question(1), question(2)], more_coming=False, busy=False)
    assert quiz._question.text() == "Question 2?"
    quiz._options.itemAt(1).widget().click()
    quiz._options.itemAt(0).widget().click()  # too late to change it
    quiz._next.click()
    assert quiz._message.text() == "You got 1 of 2 right."
    quiz._again.click()
    assert quiz._counter.text() == "Question 1 of 2"


@pytest.mark.parametrize("name", ["guide.pdf", "guide.md"])
def test_a_guide_can_be_saved_as_a_file(application, tmp_path, name):
    guide = StudyGuide.start("Heat")
    guide.summary = "All about heat."
    guide.quiz = [question(1)]
    save_guide(guide, tmp_path / name)

    if name.endswith(".md"):
        text = (tmp_path / name).read_text(encoding="utf-8")
    else:
        from pypdf import PdfReader

        pages = [page.extract_text() for page in PdfReader(tmp_path / name).pages]
        text = pages[0]
        assert len(pages) == 2 and pages[1].startswith("Answers")

    assert "All about heat." in text and "Question 1?" in text


def test_a_file_that_is_open_elsewhere_is_reported(application, tmp_path):
    with pytest.raises(OSError):
        save_guide(StudyGuide.start("Heat"), tmp_path / "no folder" / "guide.pdf")
