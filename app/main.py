"""ATLAS entry point.

    python -m app.main                      desktop application
    python -m app.main --cli                chat in the terminal
    python -m app.main --ask "question"     answer one question and exit
    python -m app.main --list-tools         show every connected server and tool
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import logging
import sys
from pathlib import Path

# Lets "python app/main.py" and PyCharm's Run button work as well as "-m".
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ai.agent import AgentEvent  # noqa: E402
from app.ai.llm_client import LLMError  # noqa: E402
from app.core.application import AtlasApplication  # noqa: E402
from app.core.config import LOG_DIR, ConfigError  # noqa: E402
from app.core.logging_setup import setup_logging  # noqa: E402
from app.core.tool_registry import ToolInfo  # noqa: E402


async def _show_event(event: AgentEvent) -> None:
    if event.kind == "text":
        print(event.text, end="", flush=True)
    elif event.kind == "text_reset":
        print()
    elif event.kind == "tool_start":
        print(f"  [using {event.tool} {json.dumps(event.arguments)}]", flush=True)
    elif event.kind == "tool_end" and not event.success:
        print(f"  [{event.tool} failed: {event.text}]", flush=True)


async def _ask_permission(tool: ToolInfo, arguments: dict) -> bool:
    print(f"\nATLAS wants to run '{tool.name}' with {json.dumps(arguments)}")
    print(f"  {tool.description}")

    try:
        answer = await asyncio.to_thread(input, "Allow this? [y/N] ")
    except EOFError:
        return False

    return answer.strip().lower() in ("y", "yes")


async def _answer(atlas: AtlasApplication, question: str) -> bool:
    try:
        await atlas.ask(question, _show_event, _ask_permission)
        print()
        return True
    except LLMError as error:
        print(f"\n{error}", file=sys.stderr)
        return False


async def _terminal(arguments: argparse.Namespace) -> int:
    print("Starting ATLAS...", flush=True)

    async with AtlasApplication() as atlas:
        for server in atlas.manager.list_servers():
            line = f"  {server['name']}: {server['status']}, {len(server['tools'])} tools"
            print(line + (f" ({server['error']})" if server["error"] else ""))

        if arguments.list_tools:
            atlas.manager.print_tools()
            return 0

        if arguments.ask:
            print()
            return 0 if await _answer(atlas, arguments.ask) else 1

        print("\nAsk a question. 'new' starts a new conversation, 'exit' leaves.")

        while True:
            try:
                question = (await asyncio.to_thread(input, "\nYou: ")).strip()
            except EOFError:
                return 0

            if question.lower() in ("exit", "quit"):
                return 0

            if question.lower() == "new":
                atlas.agent.reset()
                print("Started a new conversation.")
            elif question:
                print("ATLAS: ", end="", flush=True)
                await _answer(atlas, question)


def _desktop() -> int:
    try:
        from app.gui.main_window import run_gui

        return run_gui()

    except Exception as error:
        logging.getLogger(__name__).exception("The desktop application failed")

        # Started from the Start menu there is no console to show the error in.
        if sys.stderr is None and sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(
                None, f"ATLAS could not start.\n\n{error}\n\nDetails: {LOG_DIR}",
                "ATLAS", 0x10,
            )

        raise


def main() -> int:
    parser = argparse.ArgumentParser(prog="atlas", description="ATLAS engineering assistant")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--cli", action="store_true", help="chat in the terminal")
    mode.add_argument("--ask", metavar="QUESTION", help="answer one question and exit")
    mode.add_argument("--list-tools", action="store_true", help="show servers and tools")
    parser.add_argument("--verbose", action="store_true", help="write a more detailed log")
    arguments = parser.parse_args()
    setup_logging(arguments.verbose)

    try:
        if arguments.cli or arguments.ask or arguments.list_tools:
            # Windows consoles may not use UTF-8 by default.
            for stream in (sys.stdout, sys.stderr):
                stream.reconfigure(encoding="utf-8", errors="replace")

            return asyncio.run(_terminal(arguments))

        return _desktop()

    except ConfigError as error:
        print(f"Configuration problem: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
