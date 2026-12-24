"""Coding intelligence: inspecting, checking and testing Python projects."""

import ast
import re
import sys
import tomllib
from collections import Counter
from importlib import metadata
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.servers.common import (
    NEEDS_APPROVAL, READ_ONLY, Walk, read_text, resolve_path, run_command,
    search_text, shorten
)

mcp = MCPServer("ATLAS Coding Intelligence")


# ----------------------------------------------------------------------
# Looking at code
# ----------------------------------------------------------------------

@mcp.tool(
    description=(
        "Shows the folder tree of a software project with file counts by type. "
        "Leave path empty for the current project."
    ),
    annotations=READ_ONLY,
)
def get_project_structure(path: str = "", max_depth: int = 4) -> dict:

    root = resolve_path(path, "directory")
    max_depth = max(1, min(max_depth, 10))
    walk = Walk(root)
    shown = []
    kinds = Counter()

    for entry in walk:
        relative = Path(entry.path).relative_to(root)
        is_folder = entry.is_dir(follow_symlinks=False)

        if not is_folder:
            kinds[relative.suffix.lower() or "(none)"] += 1

        if len(relative.parts) <= max_depth and len(shown) < 300:
            shown.append((relative.parts, is_folder))

    # Sorting by path puts each folder's contents directly below it.
    lines = [
        "  " * (len(parts) - 1) + parts[-1] + ("/" if is_folder else "")
        for parts, is_folder in sorted(shown)
    ]

    return {
        "root": str(root),
        "files_by_type": dict(kinds.most_common(15)),
        "tree": "\n".join(lines),
        "incomplete": walk.incomplete or len(shown) >= 300,
    }


@mcp.tool(
    description=(
        "Reads a source code file with line numbers. Use start_line and "
        "max_lines for long files."
    ),
    annotations=READ_ONLY,
)
def read_source_code(path: str, start_line: int = 1, max_lines: int = 200) -> dict:

    file = resolve_path(path, "file")
    lines = read_text(file).splitlines()
    first = max(1, start_line)
    selected = lines[first - 1:first - 1 + max(1, min(max_lines, 1000))]

    return {
        "path": str(file),
        "total_lines": len(lines),
        "code": "\n".join(
            f"{number}: {line}" for number, line in enumerate(selected, start=first)
        ),
    }


@mcp.tool(
    description="Finds text in the Python source files of a project, ignoring case.",
    annotations=READ_ONLY,
)
def search_code(text: str, path: str = "", limit: int = 30) -> dict:

    return search_text(resolve_path(path), text, "*.py", limit)


@mcp.tool(
    description=(
        "Finds where Python functions and classes are defined. Give a name, or "
        "leave it empty to list every definition in a file or project."
    ),
    annotations=READ_ONLY,
)
def find_definitions(name: str = "", path: str = "", limit: int = 100) -> dict:

    root = resolve_path(path)
    wanted = name.strip().lower()
    limit = max(1, min(limit, 300))
    found = []
    unreadable = []

    for file in _python_files(root):
        try:
            tree = _parse(file)
        except (ToolError, SyntaxError, ValueError, RecursionError):
            unreadable.append(str(file))
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                kind, signature = "class", node.name
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                kind, signature = "function", f"{node.name}({ast.unparse(node.args)})"
            else:
                continue

            if wanted in node.name.lower():
                found.append({
                    "kind": kind,
                    "signature": signature,
                    "file": str(file),
                    "line": node.lineno,
                    "summary": (ast.get_docstring(node) or "").split("\n")[0],
                })

    # An exact match is more useful than a partial one.
    found.sort(key=lambda d: d["signature"].split("(")[0].lower() != wanted)

    return {
        "total": len(found),
        "definitions": found[:limit],
        "files_with_errors": unreadable[:20],
    }


@mcp.tool(
    description="Checks a Python file, or every Python file in a folder, for syntax errors without running it.",
    annotations=READ_ONLY,
)
def check_python_syntax(path: str = "") -> dict:

    root = resolve_path(path)
    checked = 0
    errors = []

    for file in _python_files(root):
        checked += 1

        try:
            _parse(file)
        except SyntaxError as error:
            errors.append({
                "file": str(file),
                "line": error.lineno,
                "column": error.offset,
                "error": error.msg,
                "code": (error.text or "").strip(),
            })
        except (ToolError, ValueError, RecursionError) as error:
            errors.append({"file": str(file), "error": str(error)})

    return {"files_checked": checked, "valid": not errors, "errors": errors[:50]}


@mcp.tool(
    description=(
        "Analyses a Python traceback: the exception, the call chain, and the "
        "source code around each of the user's own lines."
    ),
    annotations=READ_ONLY,
)
def analyse_traceback(traceback_text: str) -> dict:

    frames = []

    for match in re.finditer(
        r'File "(?P<file>[^"]+)", line (?P<line>\d+)(?:, in (?P<name>.+))?',
        traceback_text,
    ):
        file, line = match["file"], int(match["line"])
        library = bool(re.search(r"site-packages|[\\/]Lib[\\/]|<frozen", file))
        frames.append({
            "file": file,
            "line": line,
            "function": (match["name"] or "").strip() or None,
            "library_code": library,
            "source": None if library else _source_around(file, line),
        })

    # The last unindented "Name: message" line is the exception itself.
    exceptions = re.findall(
        r"^([A-Za-z_][\w.]*(?:Error|Exception|Warning|Interrupt|Exit|Iteration|Group)\b)"
        r"(?::[ \t]*(.*))?$",
        traceback_text,
        re.MULTILINE,
    )

    if not frames and not exceptions:
        raise ToolError("This does not look like a Python traceback.")

    own_frames = [frame for frame in frames if not frame["library_code"]]
    kind, message = exceptions[-1] if exceptions else (None, None)

    return {
        "exception": kind,
        "message": message,
        "likely_location": (own_frames or frames or [None])[-1],
        "call_chain": [
            f"{f['file']}:{f['line']} in {f['function']}" for f in frames
        ],
        "chained_exceptions": [name for name, _ in exceptions[:-1]],
    }


@mcp.tool(
    description=(
        "Lists a project's declared dependencies and whether each one is "
        "installed in its virtual environment."
    ),
    annotations=READ_ONLY,
)
def inspect_dependencies(path: str = "") -> dict:

    root = resolve_path(path, "directory")
    declared: dict[str, str] = {}

    for file in sorted(root.glob("requirements*.txt")):
        for line in read_text(file).splitlines():
            line = line.split("#")[0].strip()

            if line and not line.startswith("-"):
                declared.setdefault(line, file.name)

    pyproject = root / "pyproject.toml"

    if pyproject.is_file():
        try:
            project = tomllib.loads(read_text(pyproject)).get("project", {})
        except tomllib.TOMLDecodeError as error:
            raise ToolError(f"pyproject.toml is not valid: {error}") from error

        for line in project.get("dependencies", []):
            declared.setdefault(line, pyproject.name)

    environment = _environment(root)
    installed = _installed_packages(environment)
    dependencies = []

    for requirement, source in declared.items():
        name = re.match(r"[A-Za-z0-9][\w.-]*", requirement)
        dependencies.append({
            "requirement": requirement,
            "declared_in": source,
            "installed_version": installed.get(_normalise(name[0])) if name else None,
        })

    return {
        "root": str(root),
        "environment": str(environment) if environment else None,
        "dependencies": dependencies,
        "missing": [
            d["requirement"] for d in dependencies if not d["installed_version"]
        ],
    }


@mcp.tool(
    description=(
        "Shows a Git repository's branch, uncommitted changes, recent commits "
        "and remotes."
    ),
    annotations=READ_ONLY,
)
def get_git_info(path: str = "", commits: int = 10) -> dict:

    root = resolve_path(path, "directory")
    status = _git(root, "status", "--porcelain=v1", "--branch")

    if status.exit_code != 0:
        raise ToolError(f"{root} is not a Git repository, or Git cannot read it.")

    branch, *changes = status.stdout.splitlines()
    log = _git(
        root, "log", f"-{max(1, min(commits, 50))}", "--date=short",
        "--format=%h %ad %an: %s",
    )
    remotes = _git(root, "remote", "-v").stdout.splitlines()

    return {
        "root": str(root),
        "branch": branch.removeprefix("## "),
        "changed_files": len(changes),
        "changes": changes[:50],
        "recent_commits": log.stdout.splitlines() if log.exit_code == 0 else [],
        # A remote address can have a password written into it.
        "remotes": sorted({re.sub(r"//[^/@\s]+@", "//", line) for line in remotes}),
    }


# ----------------------------------------------------------------------
# Running code. These always need the user's approval.
# ----------------------------------------------------------------------

@mcp.tool(
    description=(
        "Runs a project's tests with pytest, or unittest if pytest is not "
        "installed. Give target to run one file or test."
    ),
    annotations=NEEDS_APPROVAL,
)
def run_tests(path: str = "", target: str = "", timeout_seconds: int = 120) -> dict:

    root = resolve_path(path, "directory")
    python = _interpreter(root)
    has_pytest = run_command(
        [python, "-c", "import pytest"], timeout=30, cwd=root
    ).exit_code == 0

    if target:
        # "file.py::test_name" - only the file part is a path.
        file, separator, test = target.partition("::")
        checked = resolve_path(str(root / file))
        target = f"{checked}{separator}{test}"

    if has_pytest:
        command = [python, "-m", "pytest", "-q", "--tb=short", "--no-header"]
        command += [target] if target else []
    elif target:
        command = [python, "-m", "unittest", target.partition("::")[0]]
    else:
        command = [python, "-m", "unittest", "discover"]

    result = run_command(command, max(5, min(timeout_seconds, 140)), cwd=root)
    output = "\n".join(part for part in (result.stdout, result.stderr) if part.strip())
    lines = output.strip().splitlines()

    return {
        "runner": "pytest" if has_pytest else "unittest",
        "passed": result.exit_code == 0,
        # pytest uses exit code 5 for "no tests were found".
        "no_tests_found": has_pytest and result.exit_code == 5,
        "timed_out": result.timed_out,
        "summary": lines[-1] if lines else "No output",
        "failures": [line for line in lines if line.startswith(("FAILED", "ERROR"))][:30],
        "output": shorten(output),
    }


@mcp.tool(
    description=(
        "Runs a Python file and returns its output and any traceback. Use it to "
        "reproduce a crash."
    ),
    annotations=NEEDS_APPROVAL,
)
def run_python_file(
    path: str, arguments: list[str] | None = None, timeout_seconds: int = 30
) -> dict:

    file = resolve_path(path, "file")

    if file.suffix.lower() not in (".py", ".pyw"):
        raise ToolError(f"{file.name} is not a Python file.")

    result = run_command(
        [_interpreter(file.parent), str(file), *(arguments or [])],
        max(1, min(timeout_seconds, 120)),
        cwd=file.parent,
    )

    return {
        "file": str(file),
        "exit_code": result.exit_code,
        "timed_out": result.timed_out,
        "output": shorten(result.stdout),
        "errors": shorten(result.stderr),
    }


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------

def _python_files(root: Path):
    if root.is_file():
        yield root
        return

    for entry in Walk(root):
        if entry.name.lower().endswith((".py", ".pyw")) and entry.is_file():
            yield Path(entry.path)


def _parse(file: Path) -> ast.Module:
    return ast.parse(read_text(file), filename=str(file))


def _source_around(file: str, line: int, context: int = 4) -> str | None:
    try:
        lines = read_text(resolve_path(file, "file")).splitlines()
    except ToolError:
        return None

    first = max(1, line - context)

    return "\n".join(
        f"{'>' if number == line else ' '} {number}: {text}"
        for number, text in enumerate(lines[first - 1:line + context], start=first)
    )


def _environment(folder: Path) -> Path | None:
    """The virtual environment of the project that contains a folder."""
    for parent in (folder, *folder.parents):
        for name in (".venv", "venv"):
            if (parent / name / "pyvenv.cfg").is_file():
                return parent / name

        if (parent / ".git").exists():
            break

    return None


def _interpreter(folder: Path) -> str:
    environment = _environment(folder)

    if environment:
        for relative in ("Scripts/python.exe", "bin/python"):
            if (environment / relative).is_file():
                return str(environment / relative)

    return sys.executable


def _normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _installed_packages(environment: Path | None) -> dict[str, str]:
    if environment is None:
        distributions = metadata.distributions()
    else:
        folders = [
            *environment.glob("Lib/site-packages"),
            *environment.glob("lib/python*/site-packages"),
        ]
        distributions = metadata.distributions(path=[str(f) for f in folders])

    return {
        _normalise(d.metadata["Name"]): d.version
        for d in distributions if d.metadata["Name"]
    }


def _git(root: Path, *arguments: str):
    # A repository's own settings can name programs for Git to run.
    # Switch those off, since the repository may not be trustworthy.
    return run_command(
        [
            "git", "--no-optional-locks",
            "-c", "core.fsmonitor=false",
            "-c", "core.hooksPath=",
            *arguments,
        ],
        timeout=20,
        cwd=root,
    )


if __name__ == "__main__":
    mcp.run()
