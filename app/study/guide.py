"""A study guide: the student's material, and what ATLAS made from it.

Guides are saved on this computer, one JSON file each. A guide is saved after every
part, so work that is stopped can go on later.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from app.core.config import write_json

logger = logging.getLogger(__name__)


@dataclass
class Topic:
    heading: str
    points: list[str]


@dataclass
class Part:
    """A piece of the material that is small enough for the model to read at once."""

    source: str             # such as "lecture 4.pdf, pages 3 to 7"
    text: str
    questions: int = 0      # how many quiz questions must still be written
    title: str = ""
    summary: str = ""
    notes: list[Topic] = field(default_factory=list)
    problem: str = ""       # why it could not be done

    @property
    def done(self) -> bool:
        return bool(self.notes) and not self.questions


@dataclass
class Question:
    question: str
    options: list[str]
    answer: int             # position of the right option
    why: str = ""
    source: str = ""


@dataclass
class StudyGuide:
    id: str
    title: str
    updated: str            # local time, ISO format
    files: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # files that could not be read
    parts: list[Part] = field(default_factory=list)
    summary: str = ""
    points: list[str] = field(default_factory=list)
    quiz: list[Question] = field(default_factory=list)

    @classmethod
    def start(cls, title: str) -> StudyGuide:
        return cls(uuid.uuid4().hex, title, _now())

    @property
    def noted(self) -> list[Part]:
        """The parts that have notes."""
        return [part for part in self.parts if part.notes]

    @property
    def parts_done(self) -> int:
        return sum(part.done for part in self.parts)

    @property
    def complete(self) -> bool:
        return bool(self.summary) and self.parts_done == len(self.parts)

    # ------------------------------------------------------------------
    # As Markdown, for the window and for files
    # ------------------------------------------------------------------

    def summary_markdown(self) -> str:
        blocks = []

        if self.summary:
            blocks.append(plain(self.summary))
        if self.points:
            blocks.append("## Main points\n\n" + _bullets(self.points))

        # With one part, its summary is the summary of everything.
        parts = self.noted if len(self.parts) > 1 else []

        if parts:
            blocks.append("## Part by part")
            blocks += [
                f"**{plain(part.title)}**\n\n{plain(part.summary)}" for part in parts
            ]

        return "\n\n".join(blocks)

    def notes_markdown(self) -> str:
        blocks = []

        for part in self.noted:
            blocks.append(f"## {plain(part.title)}\n\n*From {plain(part.source)}*")
            blocks += [
                f"**{plain(topic.heading)}**\n\n{_bullets(topic.points)}"
                for topic in part.notes
            ]

        return "\n\n".join(blocks)

    def quiz_markdown(self) -> str:
        """The questions, then the answers, so that it can be used on paper."""
        questions, answers = [], []

        for number, item in enumerate(self.quiz, start=1):
            options = "\n".join(
                f"- {letter}) {plain(option)}"
                for letter, option in zip("ABCD", item.options)
            )
            questions.append(f"**{number}. {plain(item.question)}**\n\n{options}")
            answers.append(
                f"- {number}: **{'ABCD'[item.answer]}**. {plain(item.why)}"
            )

        if not questions:
            return ""

        return "\n\n".join([*questions, "## Answers", "\n".join(answers)])

    def as_markdown(self) -> str:
        sections = [f"# {plain(self.title)}"]

        for heading, text in (
            ("Summary", self.summary_markdown()),
            ("Notes", self.notes_markdown()),
            ("Quiz", self.quiz_markdown()),
        ):
            if text:
                # The headings inside a section go one level down.
                text = re.sub(r"^## ", "### ", text, flags=re.MULTILINE)
                sections.append(f"## {heading}\n\n{text}")

        sections.append(
            "*Written by ATLAS with a local language model. Check important facts "
            "against your own material.*"
        )

        return "\n\n".join(sections) + "\n"


@dataclass
class GuideInfo:
    """A line in the list of guides."""

    id: str
    title: str
    updated: str
    parts_done: int
    parts: int
    complete: bool


class StudyStore:

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._infos: dict[str, GuideInfo] = {}

        for file in folder.glob("*.json"):
            guide = self._read(file)

            if guide:
                self._remember(guide)

    def list(self) -> list[GuideInfo]:
        """All guides, the latest first."""
        return sorted(self._infos.values(), key=lambda i: i.updated, reverse=True)

    def load(self, guide_id: str) -> StudyGuide | None:
        return self._read(self._file(guide_id)) if guide_id in self._infos else None

    def save(self, guide: StudyGuide) -> None:
        guide.updated = _now()
        write_json(self._file(guide.id), asdict(guide))
        self._remember(guide)

    def delete(self, guide_id: str) -> None:
        if guide_id in self._infos:
            self._file(guide_id).unlink(missing_ok=True)
            del self._infos[guide_id]

    def _file(self, guide_id: str) -> Path:
        return self._folder / f"{guide_id}.json"

    def _remember(self, guide: StudyGuide) -> None:
        self._infos[guide.id] = GuideInfo(
            guide.id, guide.title, guide.updated,
            guide.parts_done, len(guide.parts), guide.complete,
        )

    def _read(self, file: Path) -> StudyGuide | None:
        try:
            values = json.loads(file.read_text(encoding="utf-8"))
            values["parts"] = [
                Part(**{**part, "notes": [Topic(**topic) for topic in part["notes"]]})
                for part in values["parts"]
            ]
            values["quiz"] = [Question(**question) for question in values["quiz"]]
            guide = StudyGuide(**{**values, "id": file.stem})
            datetime.fromisoformat(guide.updated)

            return guide
        except (OSError, ValueError, KeyError, TypeError) as error:
            # One damaged file must not hide the other guides.
            logger.warning("The study guide %s cannot be read: %s", file.name, error)
            return None


def plain(text: str) -> str:
    """Keep Markdown from changing the text: 2*3*4 must not lose its stars."""
    text = re.sub(r"([\\`*_{}\[\]<>#|~])", r"\\\1", " ".join(text.split()))

    # "1. First" and "- first" at the start would become a list.
    return re.sub(r"^(\d+)([.)])(\s)|^([-+])(\s)", _escape_marker, text)


def _escape_marker(match: re.Match) -> str:
    number, dot, space, dash, dash_space = match.groups()

    return f"{number}\\{dot}{space}" if number else f"\\{dash}{dash_space}"


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {plain(item)}" for item in items)


def _now() -> str:
    return datetime.now().isoformat(timespec="milliseconds")
