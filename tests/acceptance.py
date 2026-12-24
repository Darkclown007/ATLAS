"""Asks ATLAS the acceptance questions using the real model and real servers.

    python -m tests.acceptance            all questions (several minutes)
    python -m tests.acceptance 1 4        only questions 1 and 4

This is not part of the pytest suite: it needs Ollama, and a model's wording
varies. It checks that the right tools ran and that the answer has the key facts.
"""

import asyncio
import re
import sys
import tempfile
import time
from pathlib import Path

from app.core.application import AtlasApplication
from app.core.config import load_settings
from tests.samples import build_project

# question, tools of which at least one must succeed, pattern the answer must match
QUESTIONS = [
    ("Check my CPU usage.", {"get_cpu_usage"}, r"\d+(\.\d+)?\s*%"),
    ("Why is my RAM usage high?", {"get_running_processes"}, r"GB|MB|%"),
    ("Check my internet connection.", {"check_internet_connection"},
     r"connect|working|internet"),
    ("Find the error in broken.py.", {"check_python_syntax", "read_source_code",
     "read_file"}, r"colon|':'|`:`"),
    ("Summarise report.pdf.", {"summarise_document", "read_pdf", "read_document"},
     r"(?i)seal"),
    ("Which MCP servers are connected?", set(), r"(?is)system.*network"),
    ("What tools can you use?", set(), r"(?is)cpu.*(ping|network).*(pdf|document)"),
    ("Check my GPU temperature.", {"get_gpu_info"}, r"\d+\s*(°|degrees|C)"),
    ("Run the tests in my project.", {"run_tests"}, r"(?i)test_wrong|fail"),
    ("Find the reason app.py is crashing.", {"run_python_file", "read_source_code",
     "read_file"}, r"(?i)zero|empty"),
    ("Analyse service.log and identify potential errors.",
     {"read_file", "search_file_content"}, r"(?i)database|db01"),
]


async def main(numbers: list[int]) -> int:
    failures = 0

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        settings = load_settings()
        settings.workspace = str(build_project(Path(folder).resolve()))

        async with AtlasApplication(settings) as atlas:
            print("Model:", await atlas.llm.prepare(), flush=True)

            for number in numbers:
                question, expected, pattern = QUESTIONS[number - 1]
                used = []

                async def note(event):
                    if event.kind == "tool_end" and event.success:
                        used.append(event.tool)

                async def approve(tool, arguments):
                    print(f"   (approved {tool.name} {arguments})")
                    return True

                atlas.agent.reset()
                started = time.perf_counter()
                answer = await atlas.ask(question, note, approve)
                right_tool = not expected or bool(expected & set(used))
                right_answer = bool(re.search(pattern, answer))
                passed = right_tool and right_answer
                failures += not passed
                print(
                    f"\n{'PASS' if passed else 'FAIL'} {number}. {question} "
                    f"[{time.perf_counter() - started:.0f} s, tools: {used}]\n{answer}",
                    flush=True,
                )

    print(f"\n{len(numbers) - failures} of {len(numbers)} passed")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    chosen = [int(n) for n in sys.argv[1:]] or list(range(1, len(QUESTIONS) + 1))
    sys.exit(asyncio.run(main(chosen)))
