"""The study page: add material, then read the summary and notes and take the quiz."""

from __future__ import annotations

import math
import re
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QMarginsF, Qt, Signal
from PySide6.QtGui import (
    QDragEnterEvent, QDropEvent, QPageSize, QPdfWriter, QTextBlockFormat, QTextCursor,
    QTextDocument, QTextFormat
)
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QListWidget,
    QListWidgetItem, QMenu, QMessageBox, QProgressBar, QPushButton, QStackedWidget,
    QTabWidget, QTextBrowser, QVBoxLayout, QWidget
)

from app.gui.quiz_view import QuizView
from app.study.guide import GuideInfo, StudyGuide
from app.study.material import FILE_TYPES
from app.study.teacher import Progress

INTRODUCTION = (
    "Add your study material. ATLAS writes a summary, notes and a short quiz from it, "
    "using only the model on your PC."
)
FILE_FILTER = f"Study material ({' '.join('*' + kind for kind in FILE_TYPES)})"

# The texts come from a model that read someone's files: no HTML in them.
MARKDOWN = (
    QTextDocument.MarkdownFeature.MarkdownDialectGitHub
    | QTextDocument.MarkdownFeature.MarkdownNoHTML
)

BACKWARD = (
    QTextDocument.FindFlag.FindBackward | QTextDocument.FindFlag.FindCaseSensitively
)


class DropArea(QFrame):

    dropped = Signal(list)          # paths
    choose_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("drop")
        self.setAcceptDrops(True)
        text = QLabel("Drop your files here")
        text.setObjectName("subject")
        self.button = QPushButton("Choose files...")
        self.button.setObjectName("primary")
        self.button.clicked.connect(self.choose_requested)
        kinds = QLabel(
            "PDF, Word, PowerPoint, Markdown or text. Files you add together become one "
            "study guide."
        )
        kinds.setObjectName("muted")
        kinds.setWordWrap(True)
        kinds.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 26, 24, 26)
        layout.setSpacing(12)
        layout.addWidget(text, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.button, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(kinds)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self.button.isEnabled() and _files(event):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        event.acceptProposedAction()
        self.dropped.emit(_files(event))


class StudyPage(QWidget):

    create_requested = Signal(list)         # paths
    add_requested = Signal(str, list)       # guide id, paths
    go_on_requested = Signal(str)
    stop_requested = Signal()
    quiz_requested = Signal(str)
    open_requested = Signal(str)
    rename_requested = Signal(str, str)
    delete_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._guide: StudyGuide | None = None
        self._working_on: str | None = None  # guide id
        self._busy = False

        self._pages = QStackedWidget()
        self._pages.addWidget(self._build_home())
        self._pages.addWidget(self._build_guide())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.addWidget(self._pages)
        self.set_guides([])
        self._update_controls()

    # ------------------------------------------------------------------
    # Building
    # ------------------------------------------------------------------

    def _build_home(self) -> QWidget:
        title = QLabel("Study assistant")
        title.setObjectName("title")
        introduction = _muted(INTRODUCTION)
        self._drop = DropArea()
        self._drop.dropped.connect(self.create_requested)
        self._drop.choose_requested.connect(
            lambda: self._choose_files(self.create_requested.emit)
        )
        self._home_message = QLabel()
        self._home_message.setObjectName("error-text")
        self._home_message.setTextFormat(Qt.TextFormat.PlainText)
        self._home_message.setWordWrap(True)
        self._home_message.hide()
        self._heading = QLabel("Your study guides")
        self._heading.setObjectName("subject")
        self._list = QListWidget()
        self._list.setObjectName("guides")
        self._list.setAccessibleName("Your study guides")
        self._list.itemClicked.connect(self._open_item)
        self._list.itemActivated.connect(self._open_item)

        home = QWidget()
        layout = QVBoxLayout(home)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        for widget in (
            title, introduction, self._drop, self._home_message, self._heading
        ):
            layout.addWidget(widget)

        layout.addWidget(self._list, 1)
        layout.addStretch()

        return home

    def _build_guide(self) -> QWidget:
        back = QPushButton("‹  All guides")
        back.clicked.connect(self.show_home)
        self._title = QLabel()
        self._title.setObjectName("subject")
        self._title.setTextFormat(Qt.TextFormat.PlainText)
        self._title.setWordWrap(True)
        self._add_button = QPushButton("Add files...")
        self._add_button.clicked.connect(lambda: self._choose_files(
            lambda files: self.add_requested.emit(self._guide.id, files)
        ))
        self._save_button = QPushButton("Save as...")
        self._save_button.clicked.connect(self._save)
        more = QPushButton("More")
        menu = QMenu(more)
        menu.addAction("Rename...", self._rename)
        menu.addAction("Delete...", self._ask_to_delete)
        more.setMenu(menu)
        top = QHBoxLayout()
        top.addWidget(back)
        top.addSpacing(6)
        top.addWidget(self._title, 1)

        for button in (self._add_button, self._save_button, more):
            top.addWidget(button)

        self._bar = QProgressBar()
        self._bar.setRange(0, 1000)
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(8)
        self._bar.setAccessibleName("Progress")
        self._status = _muted("")
        self._work_button = QPushButton()
        self._work_button.clicked.connect(self._go_on_or_stop)
        status = QHBoxLayout()
        status.addWidget(self._status, 1)
        status.addWidget(self._work_button)
        self._problems = QLabel()
        self._problems.setObjectName("error-text")
        self._problems.setTextFormat(Qt.TextFormat.PlainText)
        self._problems.setWordWrap(True)

        self._summary = _reader("The summary appears here when all parts are read.")
        self._notes = _reader("The notes appear here part by part.")
        self.quiz = QuizView()
        self.quiz.new_requested.connect(
            lambda: self.quiz_requested.emit(self._guide.id)
        )
        self._tabs = QTabWidget()
        self._tabs.addTab(self._summary, "Summary")
        self._tabs.addTab(self._notes, "Notes")
        self._tabs.addTab(self.quiz, "Quiz")

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addLayout(top)
        layout.addWidget(self._bar)
        layout.addLayout(status)
        layout.addWidget(self._problems)
        layout.addWidget(self._tabs, 1)
        layout.addWidget(_muted(
            "Written by a small model on your PC. Check important facts in your material."
        ))

        return page

    # ------------------------------------------------------------------
    # Called by the main window
    # ------------------------------------------------------------------

    def set_guides(self, guides: list[GuideInfo]) -> None:
        self._list.clear()

        for info in guides:
            when = datetime.fromisoformat(info.updated).strftime("%d %B %Y")
            state = "Ready" if info.complete else (
                f"{info.parts_done} of {info.parts} parts done"
            )
            item = QListWidgetItem(f"{info.title}\n{state}, {when}")
            item.setData(Qt.ItemDataRole.UserRole, info.id)
            self._list.addItem(item)

        self._heading.setVisible(bool(guides))
        self._list.setVisible(bool(guides))

    def open_guide(self, guide: StudyGuide | None) -> None:
        if guide is None:
            self.show_home()
            return

        self._home_message.hide()
        self._guide = None  # so that nothing of the last one is kept
        self._tabs.setCurrentIndex(0)
        self._show(guide)
        self._pages.setCurrentIndex(1)

    def update_guide(self, guide: StudyGuide) -> None:
        if self._guide and self._guide.id == guide.id:
            self._show(guide)

    def show_progress(self, progress: Progress) -> None:
        self._working_on = progress.guide_id

        if self._guide and self._guide.id == progress.guide_id:
            text = f"{progress.text}."

            if progress.seconds_left:
                text += f" {_time_left(progress.seconds_left)} left."

            self._status.setText(text)
            self._bar.setValue(round(progress.fraction * 1000))
            self._update_controls()

    def set_working(self, working: bool) -> None:
        self._busy = working

        if not working:
            self._working_on = None

        self._update_controls()

        if self._guide:
            self._show_quiz()

    def show_failure(self, message: str) -> None:
        if self._pages.currentIndex() == 1:
            self._problems.setText(message)
            self._problems.show()
        else:
            self._home_message.setText(message)
            self._home_message.show()

    def show_home(self) -> None:
        self._guide = None
        self._pages.setCurrentIndex(0)

    # ------------------------------------------------------------------

    def _show(self, guide: StudyGuide) -> None:
        self._guide = guide
        self._title.setText(guide.title)
        _show_markdown(self._summary, guide.summary_markdown())
        _show_markdown(self._notes, guide.notes_markdown())
        self._show_quiz()
        problems = guide.problems + [
            f"{part.source}: {part.problem}" for part in guide.parts if part.problem
        ]
        self._problems.setText("\n".join(problems))
        self._problems.setVisible(bool(problems))
        self._update_controls()

    def _show_quiz(self) -> None:
        # A new quiz replaces the old one at once; only a first one comes in pieces.
        growing = self._is_working() and not self._guide.complete
        self.quiz.set_quiz(self._guide.quiz, growing, self._busy)

    def _is_working(self) -> bool:
        return bool(
            self._busy and self._guide and self._working_on in (None, self._guide.id)
        )

    def _update_controls(self) -> None:
        self._drop.button.setEnabled(not self._busy)
        self._drop.button.setToolTip(
            "ATLAS is still working on another guide" if self._busy else ""
        )
        guide = self._guide

        if guide is None:
            return

        working = self._is_working()
        self._add_button.setEnabled(not self._busy)
        self._save_button.setEnabled(bool(guide.noted))
        self._bar.setVisible(working)
        self._work_button.setText("Stop" if working else "Continue")
        self._work_button.setVisible(working or not guide.complete)
        self._work_button.setEnabled(working or not self._busy)

        if working:
            return

        count = f"{guide.parts_done} of {len(guide.parts)} parts are done."
        files = ", ".join(guide.files)
        self._status.setText(f"From {files}" if guide.complete else (
            f"{count} ATLAS is working on another guide." if self._busy
            else f"{count} Press Continue to do the rest."
        ))

    def _go_on_or_stop(self) -> None:
        if self._is_working():
            self._status.setText("Stopping...")
            self.stop_requested.emit()
        else:
            self.go_on_requested.emit(self._guide.id)

    def _open_item(self, item: QListWidgetItem) -> None:
        self.open_requested.emit(item.data(Qt.ItemDataRole.UserRole))

    # ------------------------------------------------------------------
    # Dialogs
    # ------------------------------------------------------------------

    def _choose_files(self, use) -> None:
        names, _ = QFileDialog.getOpenFileNames(
            self, "Choose study material", "", FILE_FILTER
        )

        if names:
            use([Path(name) for name in names])

    def _rename(self) -> None:
        title, accepted = QInputDialog.getText(
            self, "Rename study guide", "Name", text=self._guide.title
        )

        if accepted and title.strip():
            self.rename_requested.emit(self._guide.id, title.strip())

    def _ask_to_delete(self) -> None:
        guide_id = self._guide.id
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Delete study guide")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText("Delete this study guide?")
        box.setInformativeText(
            f"{self._guide.title}\n\nThe summary, notes and quiz are deleted and cannot "
            "be brought back. Your own files are not touched."
        )
        delete = box.addButton("Delete", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        delete.clicked.connect(lambda: self._delete(guide_id))
        box.open()

    def _delete(self, guide_id: str) -> None:
        self.show_home()
        self.delete_requested.emit(guide_id)

    def _save(self) -> None:
        name = re.sub(r'[<>:"/\\|?*]', "", self._guide.title).strip(". ") or "Study guide"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save study guide", str(Path.home() / "Documents" / f"{name}.pdf"),
            "PDF (*.pdf);;Markdown (*.md)",
        )

        if path:
            try:
                save_guide(self._guide, Path(path))
            except OSError as error:
                self.show_failure(f"The study guide could not be saved: {error}")


def save_guide(guide: StudyGuide, path: Path) -> None:
    """Write everything to one file, as PDF or as Markdown."""
    if path.suffix.lower() == ".md":
        path.write_text(guide.as_markdown(), encoding="utf-8")
        return

    # The PDF writer does not say why it fails, so find out first.
    path.open("ab").close()
    document = QTextDocument()
    document.setMarkdown(guide.as_markdown(), MARKDOWN)
    _add_space(document)
    answers = document.find("Answers", document.characterCount() - 1, BACKWARD)

    if guide.quiz and not answers.isNull():
        # On a page of their own, so that nobody sees them by accident.
        layout = answers.blockFormat()
        layout.setPageBreakPolicy(QTextFormat.PageBreakFlag.PageBreak_AlwaysBefore)
        answers.setBlockFormat(layout)

    writer = QPdfWriter(str(path))
    writer.setTitle(guide.title)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF())  # print_() adds margins of 2 cm itself
    document.print_(writer)


def _show_markdown(view: QTextBrowser, text: str) -> None:
    """Show a text without moving away from where the student is reading."""
    if view.property("source") == text:
        return

    position = view.verticalScrollBar().value()
    view.setProperty("source", text)
    view.document().setMarkdown(text, MARKDOWN)
    _add_space(view.document())
    view.verticalScrollBar().setValue(position)


def _add_space(document: QTextDocument) -> None:
    """Qt puts headings and lists close together. Make the text easier to read."""
    cursor = QTextCursor(document)
    block = document.begin()

    while block.isValid():
        layout = block.blockFormat()
        layout.setTopMargin(4 if block.textList() else 12 if block.blockNumber() else 0)
        layout.setBottomMargin(0)
        layout.setLineHeight(115, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cursor.setPosition(block.position())
        cursor.setBlockFormat(layout)
        block = block.next()


def _reader(placeholder: str) -> QTextBrowser:
    view = QTextBrowser()
    view.setPlaceholderText(placeholder)
    view.setOpenLinks(False)
    view.document().setDocumentMargin(14)

    return view


def _muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("muted")
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)

    return label


def _files(event: QDragEnterEvent | QDropEvent) -> list[Path]:
    return [
        path for url in event.mimeData().urls()
        if url.isLocalFile() and (path := Path(url.toLocalFile())).is_file()
    ]


def _time_left(seconds: float) -> str:
    minutes = math.ceil(seconds / 60)

    if minutes < 60:
        return f"About {minutes} minute{'' if minutes == 1 else 's'}"

    return f"About {minutes / 60:.1f} hours"
