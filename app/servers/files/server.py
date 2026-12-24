"""File intelligence: finding, listing and reading local files."""

import fnmatch
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.servers.common import (
    READ_ONLY, Walk, describe_file, read_text, resolve_path, search_text
)

mcp = MCPServer("ATLAS File Intelligence")


@mcp.tool(
    description=(
        "Finds files and folders by name inside a folder and its subfolders. "
        "The pattern may use wildcards, e.g. '*.py' or '*report*'. "
        "Leave path empty for the current project."
    ),
    annotations=READ_ONLY,
)
def search_files(pattern: str, path: str = "", limit: int = 50) -> dict:

    root = resolve_path(path, "directory")
    limit = max(1, min(limit, 500))
    wanted = pattern.strip().lower()

    if not wanted:
        raise ToolError("The name pattern is empty.")

    # A plain word means "contains this word".
    if not any(character in wanted for character in "*?["):
        wanted = f"*{wanted}*"

    walk = Walk(root)
    matches = []
    total = 0

    for entry in walk:
        if fnmatch.fnmatch(entry.name.lower(), wanted):
            total += 1

            if len(matches) < limit:
                matches.append(entry.path)

    return {
        "searched_in": str(root),
        "pattern": pattern,
        "total_found": total,
        "matches": matches,
        "incomplete": walk.incomplete or total > len(matches),
    }


@mcp.tool(
    description="Lists the files and folders directly inside a folder.",
    annotations=READ_ONLY,
)
def list_directory(path: str = "", limit: int = 100) -> dict:

    folder = resolve_path(path, "directory")
    limit = max(1, min(limit, 500))

    try:
        entries = sorted(
            folder.iterdir(), key=lambda item: (item.is_file(), item.name.lower())
        )
    except OSError as error:
        raise ToolError(f"Could not list {folder}: {error.strerror}") from error

    items = []

    for entry in entries[:limit]:
        try:
            details = describe_file(entry)
        except OSError:
            continue

        items.append({
            key: details[key] for key in ("name", "type", "size", "modified")
        })

    return {"path": str(folder), "total": len(entries), "items": items}


@mcp.tool(
    description=(
        "Reads a text file such as a log, configuration or data file. "
        "Use start_line and max_lines for long files; a negative start_line "
        "counts from the end, so -100 reads the last 100 lines."
    ),
    annotations=READ_ONLY,
)
def read_file(path: str, start_line: int = 1, max_lines: int = 200) -> dict:

    file = resolve_path(path, "file")
    lines = read_text(file).splitlines()
    max_lines = max(1, min(max_lines, 1000))

    if start_line < 0:
        first = max(0, len(lines) + start_line)
    else:
        first = max(0, start_line - 1)

    selected = lines[first:first + max_lines]

    return {
        "path": str(file),
        "total_lines": len(lines),
        "first_line": first + 1 if selected else None,
        "last_line": first + len(selected) if selected else None,
        "content": "\n".join(selected),
    }


@mcp.tool(
    description="Retrieves the size, dates and type of a file or folder.",
    annotations=READ_ONLY,
)
def get_file_metadata(path: str) -> dict:

    return describe_file(resolve_path(path))


@mcp.tool(
    description=(
        "Finds text inside files, ignoring case. Give a folder or a single "
        "file; file_pattern limits which files are searched, e.g. '*.log'."
    ),
    annotations=READ_ONLY,
)
def search_file_content(
    text: str, path: str = "", file_pattern: str = "*", limit: int = 30
) -> dict:

    root: Path = resolve_path(path)

    return search_text(root, text, file_pattern, limit)


if __name__ == "__main__":
    mcp.run()
