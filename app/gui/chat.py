"""The chat page: the conversation, and the box to type in."""

from __future__ import annotations

import json

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea,
    QVBoxLayout, QWidget
)

from app.ai.agent import AgentEvent

GREETING = "How can I help you today?"
ABILITIES = (
    "I can check your computer and network, and work with your code, files and documents."
)
EXAMPLES = [
    "Why is my laptop running slowly?",
    "Check my internet connection.",
    "Check my GPU temperature.",
    "Find the Python files in my project.",
]


class QuestionBox(QPlainTextEdit):
    """Enter sends; Shift+Enter starts a new line."""

    submitted = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)

        if enter and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.submitted.emit()
        else:
            super().keyPressEvent(event)


class Message(QFrame):

    def __init__(self, text: str, kind: str) -> None:
        super().__init__()
        self.kind = kind
        self.text = text
        self.setObjectName(f"message-{kind}")
        self._label = QLabel(text)
        self._label.setWordWrap(True)
        # Only the model writes Markdown. Anything else is shown as typed.
        self._label.setTextFormat(
            Qt.TextFormat.MarkdownText if kind == "atlas" else Qt.TextFormat.PlainText
        )
        self._label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.addWidget(self._label)

    def set_text(self, text: str) -> None:
        self.text = text
        self._label.setText(text)


class ChatPage(QWidget):

    question_asked = Signal(str)
    stop_requested = Signal()
    new_requested = Signal()
    busy_changed = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self._busy = False
        self._available = False
        self._model_shared = False
        self._status_when_idle = ""
        self._reply: Message | None = None
        self._reply_text = ""

        self._messages = QVBoxLayout()
        self._messages.setSpacing(10)
        self._messages.addStretch()
        content = QWidget()
        content.setLayout(self._messages)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._scroll.setWidget(content)

        self._welcome = self._build_welcome()
        self._scroll.hide()

        self._status = QLabel()
        self._status.setObjectName("muted")
        self._status.setWordWrap(True)

        self._input = QuestionBox()
        self._input.setPlaceholderText(
            "Ask ATLAS something. Shift+Enter starts a new line."
        )
        self._input.setAccessibleName("Question")
        self._input.setFixedHeight(76)
        self._input.setTabChangesFocus(True)
        self._input.submitted.connect(self._send_typed)

        self._send_button = QPushButton("Send")
        self._send_button.setObjectName("primary")
        self._send_button.clicked.connect(self._send_or_stop)
        self._new_button = QPushButton("New chat")
        self._new_button.clicked.connect(self._start_new)

        buttons = QVBoxLayout()
        buttons.addWidget(self._send_button)
        buttons.addWidget(self._new_button)

        entry = QHBoxLayout()
        entry.addWidget(self._input, 1)
        entry.addLayout(buttons)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.addWidget(self._welcome, 1)
        layout.addWidget(self._scroll, 1)
        layout.addWidget(self._status)
        layout.addLayout(entry)
        self._update_controls()

    def _build_welcome(self) -> QWidget:
        """What the page shows until the first message."""
        greeting = QLabel(GREETING)
        greeting.setObjectName("greeting")
        greeting.setAlignment(Qt.AlignmentFlag.AlignCenter)
        greeting.setWordWrap(True)
        abilities = QLabel(ABILITIES)
        abilities.setObjectName("muted")
        abilities.setAlignment(Qt.AlignmentFlag.AlignCenter)
        abilities.setWordWrap(True)

        self._examples = QWidget()
        examples = QHBoxLayout(self._examples)
        examples.setContentsMargins(0, 18, 0, 0)
        examples.addStretch()

        for example in EXAMPLES:
            button = QPushButton(example)
            button.setObjectName("example")
            button.clicked.connect(lambda _=False, text=example: self._send(text))
            examples.addWidget(button)

        examples.addStretch()

        welcome = QWidget()
        layout = QVBoxLayout(welcome)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch()
        layout.addWidget(greeting)
        layout.addWidget(abilities)
        layout.addWidget(self._examples)
        layout.addStretch()

        return welcome

    # ------------------------------------------------------------------
    # Called by the main window
    # ------------------------------------------------------------------

    def set_available(self, available: bool, status: str) -> None:
        self._available = available
        self._status_when_idle = status

        if not self._busy:
            self._status.setText(status)

        self._update_controls()

    def entries(self) -> list[dict]:
        """Everything the page shows, in a form that show_chat() accepts."""
        # The last item is the stretch.
        messages = [
            self._messages.itemAt(index).widget()
            for index in range(self._messages.count() - 1)
        ]

        return [{"kind": message.kind, "text": message.text} for message in messages]

    def show_chat(self, entries: list[dict]) -> None:
        """Replace what the page shows. Without entries it shows the welcome."""
        self._reply = None

        # The last item is the stretch.
        while self._messages.count() > 1:
            message = self._messages.takeAt(0).widget()
            message.setParent(None)
            message.deleteLater()

        self._scroll.hide()
        self._welcome.show()

        for entry in entries:
            self._add(entry["text"], entry["kind"])

        self._input.setFocus()

    def set_model_shared(self, shared: bool) -> None:
        """Say whether the study page is using the model too."""
        self._model_shared = shared

    def show_event(self, event: AgentEvent) -> None:
        if not self._busy:
            return

        if event.kind == "text":
            if self._reply is None:
                self._reply = self._add("", "atlas")

            self._reply_text += event.text
            self._reply.set_text(self._reply_text)
            self._status.setText("Answering...")
            self._scroll_down()

        elif event.kind == "text_reset":
            # Text before a tool call is a remark; leave it above the tool.
            self._reply = None
            self._reply_text = ""

        elif event.kind == "tool_start":
            arguments = json.dumps(event.arguments, ensure_ascii=False)
            detail = "" if arguments == "{}" else f"  {arguments[:200]}"
            self._add(f"Using {event.tool}{detail}", "tool")
            self._status.setText(f"Running {event.tool}...")

        elif event.kind == "tool_end":
            if not event.success:
                self._add(f"{event.tool}: {event.text[:400]}", "error")

            self._status.setText("Reading the result...")

    def show_answer(self, answer: str) -> None:
        # The final text can differ from the streamed text, for example when a
        # note says that the answer was cut off.
        if self._reply is None:
            self._add(answer, "atlas")
        else:
            self._reply.set_text(answer)

        self._finish()

    def show_failure(self, message: str) -> None:
        self._add(message, "error")
        self._finish()

    # ------------------------------------------------------------------

    def _send_typed(self) -> None:
        self._send(self._input.toPlainText())

    def _send_or_stop(self) -> None:
        if self._busy:
            self._status.setText("Stopping...")
            self.stop_requested.emit()
        else:
            self._send_typed()

    def _send(self, text: str) -> None:
        text = text.strip()

        if not text or self._busy or not self._available:
            return

        self._add(text, "user")
        self._input.clear()
        self._reply = None
        self._reply_text = ""
        self._busy = True
        self._status.setText(
            "Waiting for the study page to finish a step. This can take a few minutes."
            if self._model_shared else "Thinking... a local model can take a minute."
        )
        self._update_controls()
        self.busy_changed.emit(True)
        self.question_asked.emit(text)

    def _finish(self) -> None:
        self._busy = False
        self._status.setText(self._status_when_idle)
        self._update_controls()
        self._input.setFocus()
        self._scroll_down()
        self.busy_changed.emit(False)

    def _start_new(self) -> None:
        self.show_chat([])
        self.new_requested.emit()

    def _add(self, text: str, kind: str) -> Message:
        message = Message(text, kind)
        self._messages.insertWidget(self._messages.count() - 1, message)
        self._welcome.hide()
        self._scroll.show()
        self._scroll_down()

        return message

    def _scroll_down(self) -> None:
        # Wait for the layout to take the new text into account.
        bar = self._scroll.verticalScrollBar()
        QTimer.singleShot(20, self, lambda: bar.setValue(bar.maximum()))

    def _update_controls(self) -> None:
        self._send_button.setText("Stop" if self._busy else "Send")
        self._send_button.setEnabled(self._busy or self._available)
        self._examples.setEnabled(self._available and not self._busy)
        self._new_button.setEnabled(not self._busy)
