"""Narrows the full tool list to those that could help with a request.

A local model gets slower and less accurate as the tool list grows. This step
ranks tools by the words they share with the request; the model then makes the
real choice. It knows no tool by name: it uses only the names and descriptions
that servers publish and the keywords in ``servers.json``.
"""

from __future__ import annotations

import re

from app.core.config import ServerConfig
from app.core.tool_registry import ToolInfo

NAME_WEIGHT = 3.0
KEYWORD_WEIGHT = 2.0
DESCRIPTION_WEIGHT = 1.0

_IGNORED = set(
    "a an and are at be by can check do does for from get give how i in is it "
    "its me my of on or please show tell that the this to what when where which "
    "who why will with you your".split()
)


class ToolSelector:

    def __init__(self, servers: list[ServerConfig], limit: int) -> None:
        self._keywords = {
            server.name: _words(" ".join([server.name, *server.keywords]))
            for server in servers
        }
        self._limit = limit

    def select(
        self,
        request: str,
        tools: list[ToolInfo],
        always_include: set[str] = frozenset(),
    ) -> list[ToolInfo]:
        """The most relevant tools, in registry order.

        ``always_include`` keeps tools the conversation is already using, so that
        a follow-up such as "and now?" still has them.
        """
        if len(tools) <= self._limit:
            return tools

        wanted = _words(request)
        scores = {tool.name: self._score(wanted, tool) for tool in tools}
        ranked = sorted(
            (tool for tool in tools if scores[tool.name] > 0),
            key=lambda tool: scores[tool.name],
            reverse=True,
        )
        chosen = {name for name in always_include if name in scores}

        # Nothing matched: the wording is unfamiliar, so let the model see all.
        if not ranked and not chosen:
            return tools

        for tool in ranked:
            if len(chosen) >= self._limit:
                break

            chosen.add(tool.name)

        return [tool for tool in tools if tool.name in chosen]

    def _score(self, wanted: set[str], tool: ToolInfo) -> float:
        return (
            NAME_WEIGHT * len(wanted & _words(tool.name.replace("_", " ")))
            + KEYWORD_WEIGHT * len(wanted & self._keywords.get(tool.server, set()))
            + DESCRIPTION_WEIGHT * len(wanted & _words(tool.description))
        )


def _words(text: str) -> set[str]:
    return {
        _stem(word) for word in re.findall(r"[a-z0-9]+", text.lower())
        if word not in _IGNORED
    }


def _stem(word: str) -> str:
    """Treat simple plurals as the same word."""
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]

    return word
