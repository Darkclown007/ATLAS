"""Saves chats on this computer, one JSON file each.

A chat has two sides. ``entries`` is what the window shows. ``messages`` is what the
model saw, tool results included, so that a reopened chat can go on where it ended.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path

from app.core.config import CHATS_DIR, write_json

logger = logging.getLogger(__name__)

TITLE_LENGTH = 80


@dataclass
class Chat:
    id: str
    title: str
    updated: str  # local time, ISO format
    entries: list[dict] = field(default_factory=list)   # {"kind": ..., "text": ...}
    messages: list[dict] = field(default_factory=list)

    @classmethod
    def start(cls, question: str) -> Chat:
        """A new chat, named after its first question."""
        title = " ".join(question.split())

        if len(title) > TITLE_LENGTH:
            title = title[:TITLE_LENGTH - 1].rstrip() + "…"

        return cls(uuid.uuid4().hex, title, _now())


class ChatStore:

    def __init__(self, folder: Path = CHATS_DIR) -> None:
        self._folder = folder
        # Every saved chat without its contents, which can be long.
        self._summaries: dict[str, Chat] = {}

        for file in folder.glob("*.json"):
            chat = self._read(file)

            if chat:
                self._remember(chat)

    def list(self) -> list[Chat]:
        """All saved chats, the latest first, without their contents."""
        return sorted(
            self._summaries.values(), key=lambda chat: chat.updated, reverse=True
        )

    def load(self, chat_id: str) -> Chat | None:
        """The whole chat, or None if it is gone or damaged."""
        return self._read(self._file(chat_id)) if chat_id in self._summaries else None

    def save(self, chat: Chat) -> None:
        chat.updated = _now()
        write_json(self._file(chat.id), asdict(chat))
        self._remember(chat)

    def delete(self, chat_id: str) -> None:
        if chat_id in self._summaries:
            self._file(chat_id).unlink(missing_ok=True)
            del self._summaries[chat_id]

    def _file(self, chat_id: str) -> Path:
        return self._folder / f"{chat_id}.json"

    def _remember(self, chat: Chat) -> None:
        self._summaries[chat.id] = replace(chat, entries=[], messages=[])

    def _read(self, file: Path) -> Chat | None:
        try:
            values = json.loads(file.read_text(encoding="utf-8"))
            chat = Chat(
                file.stem, str(values["title"]), str(values["updated"]),
                [{"kind": str(e["kind"]), "text": str(e["text"])}
                 for e in values["entries"]],
                [dict(message) for message in values["messages"]],
            )
            datetime.fromisoformat(chat.updated)

            return chat
        except (OSError, ValueError, KeyError, TypeError) as error:
            # One damaged file must not hide the other chats.
            logger.warning("The chat %s cannot be read: %s", file.name, error)
            return None


def _now() -> str:
    return datetime.now().isoformat(timespec="milliseconds")
