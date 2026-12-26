"""Reads study material through the documents server and cuts it into parts."""

from __future__ import annotations

import asyncio
import math
import re
import shutil
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from app.core.mcp_manager import ToolExecutionError
from app.study.guide import Part

FILE_TYPES = (".pdf", ".docx", ".pptx", ".txt", ".md", ".rst", ".tex")
MAX_FILE_BYTES = 100_000_000

# With less text than this there is nothing to study, for example in a scanned PDF.
MIN_CHARACTERS = 200

ToolRunner = Callable[[str, dict], Awaitable[Any]]

# The documents server puts these lines above each page and slide.
_MARKER = re.compile(r"^\[(Page|Slide) (\d+)\]$", re.MULTILINE)


class MaterialError(RuntimeError):
    """A file cannot be used. The message says why."""


async def read_parts(
    file: Path, inbox: Path, run_tool: ToolRunner, part_size: int
) -> list[Part]:
    """Read one file and cut it into parts of at most about ``part_size``."""
    if file.suffix.lower() not in FILE_TYPES:
        raise MaterialError(
            "This type of file is not supported. Use PDF, Word (.docx), PowerPoint "
            "(.pptx), Markdown or text."
        )

    try:
        if file.stat().st_size > MAX_FILE_BYTES:
            raise MaterialError("The file is larger than 100 MB.")

        # The servers may only read certain folders. The student chose this file, so a
        # copy goes to a folder that they may read, and is deleted again afterwards.
        folder = inbox / uuid.uuid4().hex
        folder.mkdir(parents=True)
        copy = folder / file.name

        try:
            await asyncio.to_thread(shutil.copyfile, file, copy)
            text = await _read(copy, run_tool)
        finally:
            await asyncio.to_thread(shutil.rmtree, folder, ignore_errors=True)

    except OSError as error:
        raise MaterialError(f"The file could not be opened: {error.strerror}") from error
    except ToolExecutionError as error:
        raise MaterialError(str(error)) from error

    if len(_MARKER.sub("", text).strip()) < MIN_CHARACTERS:
        raise MaterialError(
            "There is hardly any text in this file. If it is a scan or a photo, ATLAS "
            "cannot read it."
        )

    return split(file.name, text, part_size)


async def _read(file: Path, run_tool: ToolRunner) -> str:
    """The whole text, in as many calls as it takes."""
    pieces = []

    if file.suffix.lower() == ".pdf":
        page = 1

        while page:
            data = await run_tool("read_pdf", {"path": str(file), "first_page": page})
            pieces.append(data["text"])
            page = data["last_page"] + 1 if data["more_pages"] else 0

        return "\n\n".join(pieces)

    offset = 0

    while offset is not None:
        data = await run_tool("read_document", {"path": str(file), "offset": offset})
        pieces.append(data["text"])
        offset = data["next_offset"]

    return "".join(pieces)


def size(text: str) -> int:
    """The length of a text as the model sees it.

    Three characters of English are about one token. In many other scripts, Hindi for
    example, each character can be a token of its own, so it counts for three.
    """
    return len(text) + 2 * sum(not character.isascii() for character in text)


def split(name: str, text: str, part_size: int) -> list[Part]:
    """Cut a text into parts of about the same size, between pages or paragraphs."""
    pieces = [
        (label, piece)
        for label, page in _pages(text)
        for piece in _shorten(page, part_size)
    ]
    left = sum(size(piece) for _, piece in pieces)
    groups: list[list[tuple[str, str]]] = []
    length = target = 0.0

    for label, piece in pieces:
        amount = size(piece)

        if not groups or length + amount / 2 > target or length + amount > part_size:
            groups.append([])
            length = 0
            # Equal parts are better than full ones with a tiny one at the end.
            target = left / math.ceil(left / part_size)

        groups[-1].append((label, piece))
        length += amount
        left -= amount

    return [
        Part(_source(name, group, number, len(groups)), "\n\n".join(p for _, p in group))
        for number, group in enumerate(groups, start=1)
    ]


def _pages(text: str) -> list[tuple[str, str]]:
    """The text of each page with its label, or everything with an empty label."""
    found = _MARKER.split(text)
    pages = [("", found[0])] + [
        (f"{kind.lower()} {number}", body)
        for kind, number, body in zip(found[1::3], found[2::3], found[3::3])
    ]

    return [(label, body.strip()) for label, body in pages if body.strip()]


def _shorten(text: str, limit: int) -> list[str]:
    """Cut a text that is too long for one part, at the best places there are."""
    if size(text) <= limit:
        return [text]

    middle = len(text) // 2

    for pattern in (r"\n\s*\n", r"\n", r"(?<=[.!?])\s", r"\s"):
        places = [match.end() for match in re.finditer(pattern, text)]
        place = min(places, key=lambda p: abs(p - middle), default=0)

        # A cut near the edge would leave a useless crumb.
        if len(text) // 5 < place < len(text) * 4 // 5:
            break
    else:
        place = middle

    halves = (text[:place].strip(), text[place:].strip())

    return [piece for half in halves if half for piece in _shorten(half, limit)]


def _source(name: str, group: list[tuple[str, str]], number: int, count: int) -> str:
    first, last = group[0][0], group[-1][0]

    if first and first != last:
        kind, start = first.split()
        return f"{name}, {kind}s {start} to {last.split()[1]}"

    if first:
        return f"{name}, {first}"

    return f"{name}, part {number} of {count}" if count > 1 else name
