"""The quiz: one question at a time, with the answer explained straight away."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout,
    QWidget
)

from app.study.guide import Question


class OptionButton(QPushButton):
    """An answer to click. Unlike an ordinary button it wraps long text."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.setObjectName("option")
        self.setAccessibleName(text)
        self._label = _label(text)
        self._label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.addWidget(self._label)
        policy = self.sizePolicy()
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def mark(self, right: bool) -> None:
        self.setProperty("result", "right" if right else "wrong")
        # Say it with a sign too, so that colour is not the only signal.
        self._label.setText(f"{'✓' if right else '✕'}  {self._label.text()}")
        self.setAccessibleName(
            f"{self.accessibleName()}, {'right' if right else 'wrong'}"
        )
        self.style().unpolish(self)
        self.style().polish(self)

    def sizeHint(self) -> QSize:
        return self.layout().sizeHint()

    def minimumSizeHint(self) -> QSize:
        return self.layout().minimumSize()

    def heightForWidth(self, width: int) -> int:
        return self.layout().heightForWidth(width)


class QuizView(QWidget):

    new_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._questions: list[Question] = []
        self._more_coming = False
        self._position = 0
        self._answers: list[int] = []  # what the student chose, by question

        self._counter = _label("", "muted")
        self._question = _label("", "question")
        self._options = QVBoxLayout()
        self._options.setSpacing(8)
        self._result = _label("", "subject")
        self._why = _label("")
        self._source = _label("", "muted")
        self._next = QPushButton()
        self._next.setObjectName("primary")
        self._next.clicked.connect(self._go_on)

        asking = QWidget()
        layout = QVBoxLayout(asking)
        layout.setContentsMargins(4, 14, 14, 14)
        layout.setSpacing(10)

        for widget in (self._counter, self._question):
            layout.addWidget(widget)

        layout.addLayout(self._options)

        for widget in (self._result, self._why, self._source):
            layout.addWidget(widget)

        layout.addWidget(self._next, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(asking)

        self._message = _label("", "subject")
        self._review = _label("")
        self._again = QPushButton("Try again")
        self._again.clicked.connect(self._restart)
        self._new = QPushButton("New questions")
        self._new.setToolTip("Write a different quiz about the same material")
        self._new.clicked.connect(self.new_requested)
        buttons = QHBoxLayout()
        buttons.addWidget(self._again)
        buttons.addWidget(self._new)
        buttons.addStretch()
        ending = QWidget()
        end = QVBoxLayout(ending)
        end.setContentsMargins(4, 14, 14, 14)
        end.setSpacing(12)
        end.addWidget(self._message)
        end.addWidget(self._review)
        end.addLayout(buttons)
        end.addStretch()
        end_scroll = QScrollArea()
        end_scroll.setWidgetResizable(True)
        end_scroll.setFrameShape(QFrame.Shape.NoFrame)
        end_scroll.setWidget(ending)

        self._pages = QStackedWidget()
        self._pages.addWidget(scroll)
        self._pages.addWidget(end_scroll)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._pages)

    def set_quiz(self, questions: list[Question], more_coming: bool, busy: bool) -> None:
        """Show a quiz. One that only grew goes on where the student is."""
        same = self._questions and questions[:len(self._questions)] == self._questions
        at_end = self._position >= len(self._questions)
        grew = len(questions) > len(self._questions)
        self._questions = list(questions)
        self._more_coming = more_coming
        self._new.setEnabled(not busy)

        if not same:
            self._restart()
        elif at_end and grew:
            self._show()
        elif at_end:
            self._show_end()
        else:
            self._update_texts()

    def _restart(self) -> None:
        self._position = 0
        self._answers = []
        self._show()

    def _show(self) -> None:
        """Show the question at the current position, or the end."""
        if self._position >= len(self._questions):
            self._show_end()
            return

        question = self._questions[self._position]
        self._question.setText(question.question)

        while item := self._options.takeAt(0):
            button = item.widget()
            button.setParent(None)
            button.deleteLater()

        for index, text in enumerate(question.options):
            button = OptionButton(text)
            button.clicked.connect(lambda _=False, chosen=index: self._answer(chosen))
            self._options.addWidget(button)

        for widget in (self._result, self._why, self._source, self._next):
            widget.hide()

        self._update_texts()
        self._pages.setCurrentIndex(0)

    def _update_texts(self) -> None:
        more = " so far" if self._more_coming else ""
        self._counter.setText(
            f"Question {self._position + 1} of {len(self._questions)}{more}"
        )
        last = self._position + 1 == len(self._questions)
        self._next.setText("See the result" if last else "Next question")

    def _answer(self, chosen: int) -> None:
        if len(self._answers) > self._position:
            return

        question = self._questions[self._position]
        self._answers.append(chosen)

        for index in range(self._options.count()):
            button = self._options.itemAt(index).widget()
            button.setEnabled(False)

            if index == question.answer:
                button.mark(right=True)
            elif index == chosen:
                button.mark(right=False)

        self._result.setText("Right!" if chosen == question.answer else "Not quite.")
        self._why.setText(question.why)
        self._source.setText(f"From {question.source}")

        for widget in (self._result, self._why, self._source, self._next):
            widget.show()

        self._next.setFocus()

    def _go_on(self) -> None:
        self._position += 1
        self._show()

    def _show_end(self) -> None:
        self._pages.setCurrentIndex(1)
        done = len(self._answers)
        self._again.setVisible(done > 0)
        self._new.setVisible(not self._more_coming)
        self._new.setText("New questions" if self._questions else "Write a quiz")

        if not done:
            self._message.setText(
                "The first questions appear here in a few minutes."
                if self._more_coming else "There is no quiz yet."
            )
            self._review.setText("")
            return

        missed = [
            question for question, chosen in zip(self._questions, self._answers)
            if chosen != question.answer
        ]
        message = f"You got {done - len(missed)} of {done} right."

        if self._more_coming:
            message += " More questions are on the way."

        self._message.setText(message)
        self._review.setText("\n\n".join(
            ["To look at again:"] + [
                f"{question.question}\n✓ {question.options[question.answer]}\n"
                f"From {question.source}"
                for question in missed
            ]
        ) if missed else "Everything right. Well done!")


def _label(text: str, name: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName(name)
    # The model wrote these texts: never treat them as HTML.
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)

    return label
