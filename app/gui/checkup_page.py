"""The check-up page: one button, then a short report."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget
)

from app.core.checkup import GOOD, PROBLEM, UNKNOWN, WARNING, Finding, Report

# A word and a sign, so that colour is not the only signal.
LABELS = {
    PROBLEM: "✕  Problem", WARNING: "!  Warning", UNKNOWN: "?  Not checked", GOOD: "✓  Good",
}
INTRODUCTION = (
    "Checks the processor, memory, disks, graphics card and internet connection, then "
    "says what is wrong and what to do about it. It takes a few seconds and changes "
    "nothing on your PC."
)


class FindingCard(QFrame):

    def __init__(self, finding: Finding) -> None:
        super().__init__()
        self.setObjectName("card")
        subject = QLabel(finding.subject)
        subject.setObjectName("subject")
        level = QLabel(LABELS[finding.level])
        level.setObjectName("level")
        level.setProperty("level", finding.level)
        heading = QHBoxLayout()
        heading.addWidget(subject)
        heading.addStretch()
        heading.addWidget(level)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(6)
        layout.addLayout(heading)
        layout.addWidget(_text(finding.summary))

        if finding.advice:
            layout.addWidget(_text(f"What to do: {finding.advice}"))


class CheckupPage(QWidget):

    requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._report: Report | None = None
        title = QLabel("PC check-up")
        title.setObjectName("title")
        introduction = QLabel(INTRODUCTION)
        introduction.setObjectName("muted")
        introduction.setWordWrap(True)

        self.run_button = QPushButton("Run check-up")
        self.run_button.setObjectName("primary")
        self.run_button.clicked.connect(self._run)
        self._copy_button = QPushButton("Copy report")
        self._copy_button.clicked.connect(self._copy)
        self._copy_button.hide()
        self._status = QLabel()
        self._status.setObjectName("subject")
        self._status.setWordWrap(True)
        controls = QHBoxLayout()
        controls.addWidget(self.run_button)
        controls.addWidget(self._copy_button)
        controls.addSpacing(8)
        controls.addWidget(self._status, 1)

        self._cards = QVBoxLayout()
        self._cards.setContentsMargins(0, 0, 0, 0)
        self._cards.setSpacing(10)
        content = QWidget()
        outer = QVBoxLayout(content)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addLayout(self._cards)
        outer.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(title)
        layout.addWidget(introduction)
        layout.addLayout(controls)
        layout.addWidget(scroll, 1)

    def show_report(self, report: Report) -> None:
        self._report = report
        self._clear()

        for finding in report.findings:
            self._cards.addWidget(FindingCard(finding))

        self._finish(f"{report.headline}  ({report.finished:%H:%M})")
        self._copy_button.show()

    def show_failure(self, message: str) -> None:
        self._finish(message)

    def _run(self) -> None:
        self.run_button.setEnabled(False)
        self.run_button.setText("Checking...")
        self._status.setText("This takes a few seconds.")
        self.requested.emit()

    def _finish(self, status: str) -> None:
        self.run_button.setEnabled(True)
        self.run_button.setText("Run again" if self._report else "Run check-up")
        self._status.setText(status)

    def _clear(self) -> None:
        while item := self._cards.takeAt(0):
            card = item.widget()
            card.setParent(None)
            card.deleteLater()

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self._report.as_text())
        self._copy_button.setText("Copied")
        QTimer.singleShot(1500, self, lambda: self._copy_button.setText("Copy report"))


def _text(text: str) -> QLabel:
    label = QLabel(text)
    # Program and disk names come from the computer: never treat them as HTML.
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

    return label
