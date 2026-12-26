"""Client for a local language model served by Ollama."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx2

from app.core.config import Settings


class LLMError(RuntimeError):
    """The language model could not be reached or refused the request."""


@dataclass
class ToolCall:
    name: str
    arguments: dict


@dataclass
class LLMReply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    # The message exactly as Ollama wants to see it again next turn.
    message: dict = field(default_factory=dict)
    cut_off: bool = False


class OllamaClient:

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._model = settings.model
        self._http = httpx2.AsyncClient(
            base_url=settings.ollama_url.rstrip("/"),
            # A model can take minutes to load and answer on a laptop.
            timeout=httpx2.Timeout(600, connect=5),
        )

    @property
    def model(self) -> str:
        return self._model

    async def close(self) -> None:
        await self._http.aclose()

    async def list_models(self) -> list[str]:
        """Installed models that can call tools."""
        try:
            response = await self._http.get("/api/tags")
            response.raise_for_status()
            names = [model["name"] for model in response.json().get("models", [])]
            usable = []

            for name in names:
                details = await self._http.post("/api/show", json={"model": name})

                if details.is_success and "tools" in details.json().get(
                    "capabilities", []
                ):
                    usable.append(name)

            return usable

        except (httpx2.HTTPError, ValueError) as error:
            raise LLMError(self._explain(error)) from error

    async def prepare(self) -> str:
        """Settle which model to use, and return its name."""
        models = await self.list_models()

        if self._settings.model:
            wanted = self._settings.model
            match = [m for m in models if m in (wanted, f"{wanted}:latest")]

            if not match:
                raise LLMError(
                    f"The model '{wanted}' is not installed in Ollama, or cannot "
                    f"use tools. Available: {', '.join(models) or 'none'}."
                )

            self._model = match[0]
        elif models:
            self._model = models[0]
        else:
            raise LLMError(
                "Ollama has no model that can use tools. Install one with: "
                "ollama pull qwen3:8b"
            )

        return self._model

    async def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        on_text: Callable[[str], Awaitable[None]] | None = None,
    ) -> LLMReply:
        """Send a conversation and stream the reply."""
        return await self._send(
            {
                "messages": messages,
                "tools": tools or [],
                "think": self._settings.thinking,
            },
            {"temperature": self._settings.temperature},
            on_text,
        )

    async def write_json(
        self, messages: list[dict], schema: dict, max_tokens: int, temperature: float
    ) -> dict | None:
        """Get a reply in the form of a JSON schema, or None if it is not complete."""
        reply = await self._send(
            {"messages": messages, "format": schema, "think": False},
            {"temperature": temperature, "num_predict": max_tokens},
        )

        try:
            data = json.loads(reply.text)
        except json.JSONDecodeError:
            return None

        return data if isinstance(data, dict) else None

    async def _send(
        self,
        request: dict,
        options: dict,
        on_text: Callable[[str], Awaitable[None]] | None = None,
    ) -> LLMReply:
        if not self._model:
            await self.prepare()

        # Always the same context size: another one would make Ollama load the model
        # again.
        body = {
            "model": self._model,
            "stream": True,
            "keep_alive": "15m",
            **request,
            "options": {"num_ctx": self._settings.context_tokens, **options},
        }
        reply = LLMReply()
        thinking = ""
        raw_calls: list[dict] = []

        try:
            async with self._http.stream("POST", "/api/chat", json=body) as response:
                if not response.is_success:
                    raise LLMError(_error_text(await response.aread()))

                async for line in response.aiter_lines():
                    if not line.strip():
                        continue

                    chunk = json.loads(line)

                    if "error" in chunk:
                        raise LLMError(str(chunk["error"]))

                    message = chunk.get("message", {})
                    thinking += message.get("thinking") or ""
                    raw_calls.extend(message.get("tool_calls") or [])
                    text = message.get("content") or ""

                    if text:
                        reply.text += text

                        if on_text:
                            await on_text(text)

                    if chunk.get("done"):
                        reply.cut_off = chunk.get("done_reason") == "length"

        except (httpx2.HTTPError, json.JSONDecodeError) as error:
            raise LLMError(self._explain(error)) from error

        for call in raw_calls:
            function = call.get("function", {})
            arguments = function.get("arguments") or {}

            # Some models return the arguments as a JSON string.
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except json.JSONDecodeError:
                    arguments = {}

            reply.tool_calls.append(ToolCall(
                str(function.get("name", "")),
                arguments if isinstance(arguments, dict) else {},
            ))

        reply.message = {"role": "assistant", "content": reply.text}

        if raw_calls:
            reply.message["tool_calls"] = raw_calls

        if thinking:
            reply.message["thinking"] = thinking

        return reply

    def _explain(self, error: Exception) -> str:
        if isinstance(error, httpx2.ConnectError | httpx2.ConnectTimeout):
            return (
                f"Ollama is not answering at {self._settings.ollama_url}. "
                "Start Ollama and try again."
            )

        if isinstance(error, httpx2.TimeoutException):
            return "The language model took too long to answer."

        return f"Problem talking to Ollama: {error or type(error).__name__}"


def _error_text(body: bytes) -> str:
    try:
        return str(json.loads(body)["error"])
    except (ValueError, KeyError, TypeError):
        return body.decode("utf-8", errors="replace")[:300] or "Unknown Ollama error"
