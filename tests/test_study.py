"""The study assistant with a scripted model, so that the results are always the same."""

import asyncio
import json
import re
import zipfile
from pathlib import Path

import pytest

from app.ai.llm_client import LLMError, LLMReply, OllamaClient
from app.core.config import Settings
from app.core.mcp_manager import ToolExecutionError
from app.servers.documents import server as documents
from app.study.guide import Part, Question, StudyGuide, StudyStore, Topic, plain
from app.study.material import MaterialError, read_parts, size, split
from app.study.teacher import QUIZ_LENGTH, Teacher, plan_quiz

LECTURE = "Heat flows from hot to cold. Entropy never decreases. " * 40


class ScriptedModel:
    """Writes valid notes and questions, except where a test says otherwise."""

    def __init__(self):
        self.tasks = []
        self.broken = lambda task, material: False
        self.before = lambda task: None

    async def write_json(self, messages, schema, max_tokens, temperature):
        material, task = messages[-1]["content"].rsplit("\n\n---\n\n", 1)
        kind = "notes" if "notes" in task[:20] else (
            "quiz" if "multiple choice" in task else "summary"
        )
        self.tasks.append(kind)
        self.before(kind)

        if self.broken(kind, material):
            return None

        if kind == "notes":
            return {
                "notes": [{"heading": "Heat", "points": ["Heat flows.", "Heat flows."]}],
                "summary": "About heat.", "title": f"Lesson {len(self.tasks)}",
            }

        if kind == "summary":
            return {"points": ["Heat", "Entropy"], "summary": "All about heat."}

        count = schema["properties"]["questions"]["minItems"]

        return {"questions": [
            {
                "question": f"Question {len(self.tasks)}.{number}?",
                "right_answer": "Right", "why": "Because.",
                "wrong_answers": ["Wrong", "Worse", "Worst"],
            } for number in range(count)
        ]}


@pytest.fixture
def study(tmp_path, monkeypatch):
    """A teacher that reads real files, with a scripted model."""
    inbox = tmp_path.resolve() / "study" / "inbox"
    monkeypatch.setenv("ATLAS_ALLOWED_ROOTS", str(inbox))
    monkeypatch.setenv("ATLAS_WORKSPACE", str(inbox))

    class Study:
        model = ScriptedModel()
        store = StudyStore(tmp_path / "study")
        progress = []
        turns = 0

        def add(self, guide, *files):
            asyncio.run(self.teacher.add_material(guide, list(files)))

        def work(self, guide):
            asyncio.run(self.teacher.work(guide))

        def file(self, name, text=LECTURE):
            path = tmp_path / name
            path.write_text(text, encoding="utf-8")
            return path

    result = Study()

    async def turn():
        result.turns += 1

    result.teacher = Teacher(
        result.model, run_tool, result.store, inbox, 8192,
        lambda guide: None, result.progress.append, turn,
    )

    return result


async def run_tool(name, arguments):
    try:
        return getattr(documents, name)(**arguments)
    except documents.ToolError as error:
        raise ToolExecutionError(str(error)) from error


# ----------------------------------------------------------------------
# Making a guide
# ----------------------------------------------------------------------


def test_a_guide_is_made_and_saved(study, tmp_path):
    guide = StudyGuide.start("Heat")
    study.add(guide, study.file("heat.txt"))
    study.work(guide)

    assert guide.complete
    assert guide.files == ["heat.txt"]
    assert guide.parts[0].notes == [Topic("Heat", ["Heat flows."])]  # no repeats
    assert guide.summary == "About heat."
    assert study.model.tasks == ["notes", "quiz"]  # one part needs no extra summary
    assert study.turns == 2
    assert not list((tmp_path / "study" / "inbox").iterdir())

    for question in guide.quiz:
        assert question.options[question.answer] == "Right"
        assert sorted(question.options) == ["Right", "Worse", "Worst", "Wrong"]

    # A new store finds it, and it is the same.
    store = StudyStore(tmp_path / "study")
    assert [info.title for info in store.list()] == ["Heat"]
    assert store.load(guide.id) == guide


def test_several_files_get_one_summary_and_one_quiz(study):
    guide = StudyGuide.start("Heat")
    study.add(guide, study.file("a.txt"), study.file("b.md", LECTURE + "More."))
    study.work(guide)

    assert [part.source for part in guide.parts] == ["a.txt", "b.md"]
    assert guide.summary == "All about heat." and guide.points == ["Heat", "Entropy"]
    assert len(guide.quiz) == QUIZ_LENGTH
    assert {question.source for question in guide.quiz} == {"a.txt", "b.md"}
    fractions = [p.fraction for p in study.progress]
    assert fractions == sorted(fractions) and 0 < fractions[-1] < 1


@pytest.mark.parametrize("stop_at", ["notes", "quiz", "summary"])
def test_stopped_work_goes_on_where_it_was(study, tmp_path, stop_at):
    guide = StudyGuide.start("Heat")
    study.add(guide, study.file("a.txt"), study.file("b.txt", LECTURE + "More."))

    def stop(kind):
        if kind == stop_at:
            raise asyncio.CancelledError

    study.model.before = stop

    with pytest.raises(asyncio.CancelledError):
        study.work(guide)

    study.model.before = lambda kind: None
    again = StudyStore(tmp_path / "study").load(guide.id)
    assert not again.complete
    reached = study.progress[-1].fraction
    study.work(again)
    assert study.progress[-1].fraction >= reached

    assert again.complete
    assert len(again.quiz) == QUIZ_LENGTH
    # Nothing was done twice, apart from the step that was stopped.
    assert len(study.model.tasks) == 5 + 1


def test_one_bad_part_does_not_stop_the_others(study):
    guide = StudyGuide.start("Heat")
    study.add(guide, study.file("a.txt", LECTURE + "Cursed."), study.file("b.txt"))
    study.model.broken = lambda kind, material: "Cursed" in material
    study.work(guide)

    assert guide.parts[0].problem and not guide.complete
    assert guide.parts[1].done and guide.summary == "About heat."

    study.model.broken = lambda kind, material: False
    study.work(guide)
    assert guide.complete and not guide.parts[0].problem
    assert guide.summary == "All about heat."  # written again, with the missing part


def test_a_bad_reply_is_asked_for_again(study):
    replies = iter([True, False, False])
    study.model.broken = lambda kind, material: next(replies)
    guide = StudyGuide.start("Heat")
    study.add(guide, study.file("heat.txt"))
    study.work(guide)

    assert guide.complete
    assert study.model.tasks == ["notes", "notes", "quiz"]


def test_files_can_be_added_later(study):
    guide = StudyGuide.start("Heat")
    first = study.file("a.txt")
    study.add(guide, first)
    study.work(guide)
    questions = list(guide.quiz)

    study.add(guide, first, study.file("b.txt", LECTURE + "More."))
    assert guide.problems == ["a.txt: This file is already in the guide."]
    assert not guide.complete
    study.work(guide)

    assert guide.complete and guide.files == ["a.txt", "b.txt"]
    assert guide.quiz[:len(questions)] == questions
    assert guide.summary == "All about heat."


def test_a_new_quiz_replaces_the_old_one(study):
    guide = StudyGuide.start("Heat")
    study.add(guide, study.file("heat.txt"))
    study.work(guide)
    old = list(guide.quiz)

    study.model.broken = lambda kind, material: True
    assert not asyncio.run(study.teacher.new_quiz(guide))
    assert guide.quiz == old

    study.model.broken = lambda kind, material: False
    assert asyncio.run(study.teacher.new_quiz(guide))
    assert len(guide.quiz) == len(old)
    assert not {q.question for q in guide.quiz} & {q.question for q in old}


def test_new_questions_are_about_other_facts(study):
    guide = StudyGuide.start("Heat")
    guide.parts = [Part("a.txt", "x" * 800, 0, "Heat", "About heat.", [
        Topic("Heat", ["Heat flows from hot to cold.", "Entropy never decreases."]),
        Topic("Work", ["Compression makes work negative.", "Carnot needs kelvin."]),
    ])]
    guide.quiz = [
        Question("Where does heat flow?", ["From hot to cold", "Up"], 0),
        Question("Does entropy ever decrease?", ["No, never decreases", "Yes"], 0),
    ]
    asked = []

    async def write_json(messages, *_):
        asked.append(messages[-1]["content"].split("each of these facts:")[1])
        item = {"right_answer": "A", "why": "", "wrong_answers": ["B", "C"]}

        return {"questions": [
            {**item, "question": "where does heat flow?"}, {**item, "question": "New?"}
        ]}

    study.model.write_json = write_json
    assert asyncio.run(study.teacher.new_quiz(guide))

    assert "Compression" in asked[0] and "Carnot" in asked[0]
    assert "hot to cold" not in asked[0] and "Entropy" not in asked[0]
    assert [q.question for q in guide.quiz] == ["New?"]  # without the repeated one


def test_questions_without_a_clear_answer_are_dropped(study):
    guide = StudyGuide.start("Heat")
    study.add(guide, study.file("heat.txt"))
    good = {"question": "Why?", "right_answer": "Yes", "why": "",
            "wrong_answers": ["No", "Maybe", "yes"]}

    async def write_json(messages, schema, max_tokens, temperature):
        if "questions" not in schema["properties"]:
            return await ScriptedModel().write_json(messages, schema, 0, 0)

        return {"questions": [good, {**good, "wrong_answers": ["yes", "YES", "No"]},
                              {**good, "question": " "}]}

    study.model.write_json = write_json
    study.work(guide)

    # "yes" was the right answer too, so only two wrong ones are left.
    assert [q.question for q in guide.quiz] == ["Why?"]
    assert sorted(guide.quiz[0].options) == ["Maybe", "No", "Yes"]


@pytest.mark.parametrize("lengths, expected", [
    ([2000], [5]), ([100], [1]), ([20000], [8]), ([10000, 10000], [4, 4]),
    ([12000, 400], [7, 1]), ([5000] * 40, None),
])
def test_questions_are_spread_over_the_material(lengths, expected):
    counts = plan_quiz([Part("", "x" * length) for length in lengths])

    if expected:
        assert counts == expected
    else:
        chosen = [index for index, count in enumerate(counts) if count]
        assert len(chosen) == QUIZ_LENGTH
        assert chosen[0] < 5 and chosen[-1] >= 35


def test_a_long_book_is_summarised_in_groups(study):
    guide = StudyGuide.start("Book")
    guide.parts = [
        Part("book.pdf", "text", 0, "Title", "word " * 200, [Topic("A", ["b"])])
        for _ in range(60)
    ]
    study.work(guide)

    assert study.model.tasks.count("summary") > 2
    assert guide.summary == "All about heat."


# ----------------------------------------------------------------------
# Reading and splitting
# ----------------------------------------------------------------------


def test_pages_stay_together_and_are_named():
    pages = "\n\n".join(f"[Page {n}]\n{f'Page {n} text. ' * 100}" for n in range(1, 11))
    parts = split("book.pdf", pages, 5000)

    assert [part.source for part in parts] == [
        "book.pdf, pages 1 to 3", "book.pdf, pages 4 to 6", "book.pdf, pages 7 to 8",
        "book.pdf, pages 9 to 10",
    ]
    assert all(size(part.text) <= 5000 for part in parts)
    assert not any("[Page" in part.text for part in parts)


@pytest.mark.parametrize("text", [
    "A sentence. " * 3000,
    "\n\n".join(["A paragraph with some words."] * 1000),
    "x" * 40000,
    "ऊष्मा गर्म से ठंडे की ओर बहती है। " * 700,
    "[Page 1]\n" + "Long page. " * 3000 + "\n\n[Page 2]\nShort.",
])
def test_nothing_is_lost_when_splitting(text):
    parts = split("notes.txt", text, 12_000)

    assert len(parts) > 1
    assert all(size(part.text) <= 12_000 for part in parts)
    letters = re.sub(r"\[Page \d\]|\s", "", text)
    assert re.sub(r"\s", "", "".join(part.text for part in parts)) == letters


def test_long_documents_are_read_to_the_end(study):
    lines = "\n".join(f"Line {number} about heat." for number in range(4000))
    guide = StudyGuide.start("Long")
    study.add(guide, study.file("long.txt", lines))

    assert "Line 3999 " in guide.parts[-1].text
    assert sum(part.text.count("Line") for part in guide.parts) == 4000


def test_files_that_cannot_be_used_are_explained(study, tmp_path):
    (tmp_path / "broken.pdf").write_bytes(b"not a pdf")
    guide = StudyGuide.start("Bad")
    study.add(
        guide, study.file("short.txt", "Hi."), study.file("song.mp3"),
        tmp_path / "broken.pdf", tmp_path / "missing.txt",
    )

    assert not guide.parts
    short, song, broken, missing = guide.problems
    assert "hardly any text" in short
    assert "not supported" in song
    assert broken.startswith("broken.pdf: Could not open")
    assert "could not be opened" in missing
    assert not list((tmp_path / "study" / "inbox").iterdir())


def make_slides(path: Path, slides: list[tuple[str, str]]) -> Path:
    """A small PowerPoint file. The slides are stored in the opposite order."""
    drawing = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    relations = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'

    def text(content):
        return (
            f"<x {drawing}><a:p><a:r><a:t>{content[:4]}</a:t></a:r><a:r>"
            f"<a:t>{content[4:]}</a:t></a:r></a:p>"
            "<a:p><a:fld><a:t>99</a:t></a:fld></a:p></x>"
        )

    with zipfile.ZipFile(path, "w") as archive:
        count = len(slides)
        archive.writestr("ppt/presentation.xml", (
            '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/'
            f'2006/main" xmlns:r="{office}"><p:sldIdLst>'
            + "".join(f'<p:sldId r:id="r{n}"/>' for n in range(count))
            + "</p:sldIdLst></p:presentation>"
        ))
        archive.writestr("ppt/_rels/presentation.xml.rels", relations + "".join(
            f'<Relationship Id="r{n}" Target="slides/slide{count - n}.xml"/>'
            for n in range(count)
        ) + "</Relationships>")

        for number, (content, notes) in enumerate(slides):
            name = f"slide{count - number}.xml"
            archive.writestr(f"ppt/slides/{name}", text(content))

            if notes:
                archive.writestr(f"ppt/notesSlides/notes{number}.xml", text(notes))
                archive.writestr(f"ppt/slides/_rels/{name}.rels", (
                    f'{relations}<Relationship Id="n" '
                    f'Target="../notesSlides/notes{number}.xml"/>'
                    '<Relationship Id="w" Target="https://example.com" '
                    'TargetMode="External"/></Relationships>'
                ))

    return path


def test_powerpoint_is_read_in_order(study, tmp_path):
    slides = [("First slide", ""), ("Second slide", "Say this. " * 30)]
    guide = StudyGuide.start("Slides")
    study.add(guide, make_slides(tmp_path / "talk.pptx", slides))

    assert guide.parts[0].source == "talk.pptx, slides 1 to 2"
    text = guide.parts[0].text
    assert text.index("First slide") < text.index("Second slide") < text.index("Say this")
    assert "99" not in text


# ----------------------------------------------------------------------
# Texts and files
# ----------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "F = 2*3*4 and x_1 * y_1", "<b>bold</b> & [link](http://x)", "1. First", "- dash",
    "# not a heading", "a | b", "`code` ~~x~~", "-273.15 degrees",
])
def test_the_text_is_shown_as_it_was_written(text):
    QtGui = pytest.importorskip("PySide6.QtGui")
    from app.gui.study_page import MARKDOWN

    document = QtGui.QTextDocument()
    document.setMarkdown(plain(text), MARKDOWN)
    assert document.toPlainText() == text
    assert document.firstBlock().textList() is None


def test_the_paper_version_has_the_answers_at_the_end():
    guide = StudyGuide.start("Heat")
    guide.quiz = [Question("Why?", ["No", "Yes", "Maybe"], 1, "It is so.", "a.txt")]
    text = guide.as_markdown()

    assert "- B) Yes" in text
    assert text.index("Why?") < text.index("### Answers") < text.index("1: **B**. It is so.")


def test_a_damaged_guide_does_not_hide_the_others(tmp_path):
    store = StudyStore(tmp_path)
    good = StudyGuide.start("Good")
    store.save(good)
    (tmp_path / "bad.json").write_text('{"title": 1}', encoding="utf-8")
    (tmp_path / "worse.json").write_text("{", encoding="utf-8")
    store = StudyStore(tmp_path)

    assert [info.title for info in store.list()] == ["Good"]
    store.delete(good.id)
    assert not StudyStore(tmp_path).list()


@pytest.mark.parametrize("reply, expected", [
    ('{"a": 1}', {"a": 1}), ('{"a": ', None), ("[1]", None),
])
def test_replies_in_a_schema(monkeypatch, reply, expected):
    sent = {}

    async def send(self, request, options, on_text=None):
        sent.update(request=request, options=options)
        return LLMReply(text=reply)

    monkeypatch.setattr(OllamaClient, "_send", send)
    client = OllamaClient(Settings())
    result = asyncio.run(client.write_json([], {"type": "object"}, 50, 0.2))

    assert result == expected
    assert sent["request"]["format"] == {"type": "object"}
    assert sent["options"] == {"temperature": 0.2, "num_predict": 50}
