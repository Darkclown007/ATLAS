"""Document intelligence: reading and condensing PDF, Word and text documents."""

import re
from collections import Counter
from functools import lru_cache
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.servers.common import READ_ONLY, format_size, read_text, resolve_path

mcp = MCPServer("ATLAS Document Intelligence")

MAX_DOCUMENT_BYTES = 100_000_000
MAX_CHARACTERS = 20_000
TEXT_TYPES = {".txt", ".md", ".rst", ".log", ".csv", ".tex"}

# Common words say nothing about what a document is about.
STOP_WORDS = set(
    "a about after all also an and any are as at be been but by can could did do "
    "does each for from had has have he her his how i if in into is it its may "
    "more most must no not of on one only or other our out over she should so "
    "some such than that the their them then there these they this to two under "
    "up use used was we were what when where which while who will with would you "
    "your".split()
)


@mcp.tool(
    description=(
        "Extracts the text of a PDF. Give first_page and last_page to read "
        "part of a long one."
    ),
    annotations=READ_ONLY,
)
def read_pdf(path: str, first_page: int = 1, last_page: int = 0) -> dict:

    file = _document(path)

    if file.suffix.lower() != ".pdf":
        raise ToolError(f"{file.name} is not a PDF. Use read_document instead.")

    pages = _pdf_pages(file)
    last_page = min(last_page or len(pages), len(pages))

    if not 1 <= first_page <= last_page:
        raise ToolError(f"Choose pages between 1 and {len(pages)}.")

    parts = []
    length = 0
    reached = first_page - 1

    for number in range(first_page, last_page + 1):
        text = _page_text(pages, number)

        if parts and length + len(text) > MAX_CHARACTERS:
            break

        parts.append(f"[Page {number}]\n{text}")
        length += len(text)
        reached = number

    return {
        "path": str(file),
        "total_pages": len(pages),
        "first_page": first_page,
        "last_page": reached,
        "more_pages": reached < last_page,
        "text": "\n\n".join(parts)[:MAX_CHARACTERS],
        "note": None if length else _NO_TEXT,
    }


@mcp.tool(
    description=(
        "Extracts the text of a document: Word (.docx), PowerPoint (.pptx), PDF, "
        "Markdown or plain text. Use offset to continue a long document."
    ),
    annotations=READ_ONLY,
)
def read_document(path: str, offset: int = 0) -> dict:

    file = _document(path)
    text = _extract(file)
    offset = max(0, offset)
    end = min(len(text), offset + MAX_CHARACTERS)

    return {
        "path": str(file),
        "total_characters": len(text),
        "text": text[offset:end],
        "next_offset": end if end < len(text) else None,
        "note": None if text.strip() else _NO_TEXT,
    }


@mcp.tool(
    description=(
        "Condenses a document of any length for summarising: its headings, key "
        "terms, opening and most important sentences in their original order."
    ),
    annotations=READ_ONLY,
)
def summarise_document(path: str, sentences: int = 15) -> dict:

    file = _document(path)
    text = re.sub(r"^\[Slide \d+\]$", "", _extract(file), flags=re.MULTILINE)

    if not text.strip():
        raise ToolError(_NO_TEXT)

    key_sentences, terms = _key_sentences(text, max(3, min(sentences, 40)))

    return {
        "path": str(file),
        "size": format_size(file.stat().st_size),
        "words": len(text.split()),
        "headings": _headings(file, text)[:30],
        "key_terms": terms,
        "opening": " ".join(text.split())[:600],
        "key_sentences": key_sentences,
    }


_NO_TEXT = (
    "No text could be extracted. The document may be empty or made of scanned images."
)


def _document(path: str) -> Path:
    file = resolve_path(path, "file")

    if file.stat().st_size > MAX_DOCUMENT_BYTES:
        raise ToolError(
            f"{file.name} is larger than {format_size(MAX_DOCUMENT_BYTES)}."
        )

    return file


def _extract(file: Path) -> str:
    return _extract_version(file, file.stat().st_mtime_ns)


# A long document is asked for in many pieces. Remember the last ones, so that they are
# not opened again for every piece.
@lru_cache(maxsize=4)
def _extract_version(file: Path, modified: int) -> str:
    kind = file.suffix.lower()

    if kind == ".pdf":
        pages = _pdf_pages(file)
        return "\n\n".join(_page_text(pages, n) for n in range(1, len(pages) + 1))

    if kind == ".docx":
        return _word_text(file)

    if kind == ".pptx":
        return _slides_text(file)

    if kind in TEXT_TYPES:
        return read_text(file)

    if kind in (".doc", ".ppt"):
        raise ToolError(
            f"Old {kind} files are not supported. Save it as {kind}x first."
        )

    raise ToolError(
        f"Unsupported document type '{kind or file.name}'. "
        "Supported: PDF, DOCX, PPTX, " + ", ".join(sorted(TEXT_TYPES)) + "."
    )


def _pdf_pages(file: Path):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(file)

        # Many PDFs are "encrypted" with an empty password.
        if reader.is_encrypted and not reader.decrypt(""):
            raise ToolError(f"{file.name} is protected by a password.")

        len(reader.pages)
        return reader.pages

    except (PyPdfError, OSError, ValueError) as error:
        raise ToolError(f"Could not open {file.name}: {error}") from error


def _page_text(pages, number: int) -> str:
    try:
        return (pages[number - 1].extract_text() or "").strip()
    except Exception as error:  # One damaged page should not lose the rest.
        return f"[This page could not be read: {type(error).__name__}]"


def _open_word(file: Path):
    import docx

    try:
        return docx.Document(str(file))
    except Exception as error:  # python-docx raises many kinds for bad files.
        raise ToolError(f"Could not open {file.name}: {error}") from error


def _word_text(file: Path) -> str:
    from docx.table import Table

    parts = []

    for block in _open_word(file).iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                parts.append(" | ".join(cell.text.strip() for cell in row.cells))
        elif block.text.strip():
            parts.append(block.text)

    return "\n".join(parts)


# Names inside a PowerPoint file, which is a ZIP archive of XML files.
_DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_SLIDES = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_RELATION = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
MAX_SLIDE_BYTES = 20_000_000


def _slides_text(file: Path) -> str:
    """The text of every slide in order, with the speaker's notes."""
    try:
        with ZipFile(file) as archive:
            links = _slide_links(archive, "ppt/presentation.xml")
            order = _slide_xml(archive, "ppt/presentation.xml").iter(f"{_SLIDES}sldId")
            slides = []

            for number, item in enumerate(order, start=1):
                name = links[item.get(f"{_RELATION}id")]
                text = _slide_text(archive, name)
                notes = [
                    _slide_text(archive, target)
                    for target in _slide_links(archive, name).values()
                    if target.startswith("ppt/notesSlides/")
                ]

                if any(notes):
                    text += "\n\nSpeaker notes:\n" + "\n".join(notes)

                slides.append(f"[Slide {number}]\n{text}")

            return "\n\n".join(slides)

    except (BadZipFile, ElementTree.ParseError, KeyError, OSError) as error:
        raise ToolError(f"Could not open {file.name}: {error}") from error


def _slide_xml(archive: ZipFile, name: str) -> ElementTree.Element:
    # A small archive can unpack to something enormous.
    if archive.getinfo(name).file_size > MAX_SLIDE_BYTES:
        raise ToolError(f"{name} in this presentation is too large.")

    return ElementTree.fromstring(archive.read(name))


def _slide_links(archive: ZipFile, name: str) -> dict[str, str]:
    """The files that a file in the archive refers to, by the id it uses for them."""
    path = PurePosixPath(name)
    links = {}

    try:
        relations = _slide_xml(archive, f"{path.parent}/_rels/{path.name}.rels")
    except KeyError:
        return links

    for relation in relations:
        target = relation.get("Target", "")

        if relation.get("TargetMode") != "External":
            parts = [] if target.startswith("/") else list(path.parent.parts)

            for part in target.strip("/").split("/"):
                if part == "..":
                    parts = parts[:-1]
                else:
                    parts.append(part)

            links[relation.get("Id")] = "/".join(parts)

    return links


def _slide_text(archive: ZipFile, name: str) -> str:
    lines = []

    for paragraph in _slide_xml(archive, name).iter(f"{_DRAWING}p"):
        # Only runs of text: a field holds the slide number or the date.
        text = "".join(
            run.findtext(f"{_DRAWING}t") or "" for run in paragraph.iter(f"{_DRAWING}r")
        )

        if text.strip():
            lines.append(text.strip())

    return "\n".join(lines)


def _headings(file: Path, text: str) -> list[str]:
    if file.suffix.lower() == ".docx":
        return [
            paragraph.text.strip()
            for paragraph in _open_word(file).paragraphs
            if paragraph.text.strip()
            and (paragraph.style.name or "").startswith(("Heading", "Title"))
        ]

    markdown = re.findall(r"^#{1,6}\s+(.+?)\s*#*$", text, re.MULTILINE)
    numbered = re.findall(
        r"^\s*(\d+(?:\.\d+)*\.?\s+[A-Z][^\n.]{2,80})$", text, re.MULTILINE
    )

    return markdown or [" ".join(heading.split()) for heading in numbered]


def _key_sentences(text: str, count: int) -> tuple[list[str], list[str]]:
    """Pick the sentences that hold the most of the document's frequent words."""
    sentences = [
        " ".join(sentence.split())
        for sentence in re.split(r"(?<=[.!?])\s+|\n\s*\n", text)
    ]
    sentences = [s for s in dict.fromkeys(sentences) if 40 <= len(s) <= 500]

    def words(value: str) -> list[str]:
        return [
            word for word in re.findall(r"[^\W\d_]{3,}", value.lower())
            if word not in STOP_WORDS
        ]

    frequency = Counter(words(text))
    scores = {}

    for index, sentence in enumerate(sentences):
        content = words(sentence)

        if content:
            # Dividing by the root of the length favours neither long nor short.
            total = sum(frequency[word] for word in set(content))
            scores[index] = total / len(content) ** 0.5

    best = sorted(scores, key=scores.get, reverse=True)[:count]

    return (
        [sentences[index] for index in sorted(best)],
        [word for word, _ in frequency.most_common(12)],
    )


if __name__ == "__main__":
    mcp.run()
