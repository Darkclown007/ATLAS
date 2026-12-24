"""Helpers shared by the ATLAS servers: safe file access and running commands."""

from __future__ import annotations

import fnmatch
import os
import stat
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import psutil
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

# Marks a tool that only looks at things. ATLAS runs these without asking.
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False)

# Marks a tool that runs code or changes something. ATLAS always asks first.
NEEDS_APPROVAL = ToolAnnotations(read_only_hint=False, destructive_hint=True)

MAX_FILE_BYTES = 5_000_000
SEARCH_SECONDS = 20.0

# Folders that are never worth searching.
SKIPPED_DIRECTORIES = {
    ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "site-packages",
    "$recycle.bin", "system volume information",
}

# Places and files that hold credentials.
PRIVATE_DIRECTORIES = {
    ".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker", ".claude",
    ".codex", "appdata", "application data", "local settings",
}
PRIVATE_FILES = [
    ".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "*.ppk", "*.kdbx",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", ".netrc", "_netrc",
    ".npmrc", ".pypirc", ".git-credentials", ".credentials*", "credentials",
    "credentials.json", "credentials.db", "secrets.json", "secrets.toml",
    "secrets.y*ml",
]
PUBLIC_EXAMPLES = {".env.example", ".env.sample", ".env.template"}

# Cloud placeholders: opening one would download it.
_ONLINE_ONLY = 0x00001000 | 0x00400000


# ----------------------------------------------------------------------
# File access
# ----------------------------------------------------------------------

def allowed_roots() -> list[Path]:
    raw = os.environ.get("ATLAS_ALLOWED_ROOTS") or str(Path.home())
    return [Path(part).resolve() for part in raw.split(os.pathsep) if part]


def workspace() -> Path:
    return Path(os.environ.get("ATLAS_WORKSPACE") or os.getcwd()).resolve()


def _private_reason(path: Path) -> str | None:
    """Why a path is off limits, or None if it may be used."""
    matching = [root for root in allowed_roots() if path.is_relative_to(root)]

    if not matching:
        return "it is outside the folders ATLAS is allowed to use"

    # Folders are judged below the closest allowed folder, so the user can
    # open up one deliberately by adding it to the allowed list.
    closest = max(matching, key=lambda root: len(root.parts))
    below = [part.lower() for part in path.relative_to(closest).parts]

    if any(part in PRIVATE_DIRECTORIES for part in below):
        return "it is inside a folder that holds private application data"

    name = path.name.lower()

    if name not in PUBLIC_EXAMPLES and any(
        fnmatch.fnmatch(name, pattern) for pattern in PRIVATE_FILES
    ):
        return "it looks like a file that holds passwords or keys"

    return None


def resolve_path(raw: str, kind: str = "any") -> Path:
    """Turn a path from a request into a checked, absolute one.

    ``kind`` is ``"file"``, ``"directory"`` or ``"any"``. Links are followed
    before checking, so a link cannot lead out of the allowed folders.
    """
    text = (raw or "").strip().strip("\"'")
    candidate = Path(os.path.expanduser(text or "."))

    if not candidate.is_absolute():
        candidate = workspace() / candidate

    try:
        path = candidate.resolve()
        reason = _private_reason(path)

        if reason:
            raise ToolError(f"Access to {path} is not allowed: {reason}.")

        if not path.exists():
            raise ToolError(f"Not found: {path}")

    except (OSError, ValueError) as error:
        raise ToolError(f"Invalid path '{raw}': {error}") from error

    if kind == "file" and not path.is_file():
        raise ToolError(f"This is a folder, not a file: {path}")

    if kind == "directory" and not path.is_dir():
        raise ToolError(f"This is a file, not a folder: {path}")

    return path


def is_online_only(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & _ONLINE_ONLY)


def read_text(path: Path) -> str:
    """Read a text file, refusing binary and very large ones."""
    try:
        size = path.stat().st_size

        if size > MAX_FILE_BYTES:
            raise ToolError(
                f"{path.name} is {format_size(size)}; the limit is "
                f"{format_size(MAX_FILE_BYTES)}."
            )

        data = path.read_bytes()

    except OSError as error:
        raise ToolError(f"Could not read {path}: {error.strerror}") from error

    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")

    if b"\x00" in data[:8192]:
        raise ToolError(f"{path.name} is a binary file, not text.")

    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


class Walk:
    """Walk a folder tree safely, giving up when time runs out.

    ``incomplete`` says afterwards whether anything was left unvisited.
    """

    def __init__(self, root: Path, seconds: float = SEARCH_SECONDS) -> None:
        self.root = root
        self.incomplete = False
        self._deadline = time.monotonic() + seconds

    def __iter__(self) -> Iterator[os.DirEntry]:
        pending = [self.root]

        while pending:
            folder = pending.pop()

            try:
                entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
            except OSError:
                continue

            subfolders = []

            for entry in entries:
                if time.monotonic() > self._deadline:
                    self.incomplete = True
                    return

                try:
                    # Junctions and links could loop or lead elsewhere.
                    if entry.is_symlink() or entry.is_junction():
                        continue

                    is_folder = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue

                if is_folder and entry.name.lower() in SKIPPED_DIRECTORIES:
                    continue

                if _private_reason(Path(entry.path)):
                    continue

                yield entry

                if is_folder:
                    subfolders.append(Path(entry.path))

            pending.extend(reversed(subfolders))


def search_text(root: Path, query: str, pattern: str, limit: int) -> dict:
    """Find lines containing ``query``, ignoring case."""
    if not query.strip():
        raise ToolError("The search text is empty.")

    needle = query.lower()
    limit = max(1, min(limit, 200))
    matches: list[dict] = []
    files_searched = 0
    walk = Walk(root) if root.is_dir() else None
    paths = _matching_files(walk, pattern) if walk else [root]

    for path in paths:
        try:
            text = read_text(path)
        except ToolError:
            continue

        files_searched += 1

        for number, line in enumerate(text.splitlines(), start=1):
            if needle in line.lower():
                matches.append({
                    "file": str(path),
                    "line": number,
                    "text": line.strip()[:300],
                })

                if len(matches) >= limit:
                    break

        if len(matches) >= limit:
            break

    return {
        "query": query,
        "searched_in": str(root),
        "files_searched": files_searched,
        "matches": matches,
        "incomplete": len(matches) >= limit or bool(walk and walk.incomplete),
    }


def _matching_files(walk: Walk, pattern: str) -> Iterator[Path]:
    for entry in walk:
        try:
            if not entry.is_file(follow_symlinks=False):
                continue

            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue

        if (
            fnmatch.fnmatch(entry.name.lower(), (pattern or "*").lower())
            and info.st_size <= MAX_FILE_BYTES
            and not is_online_only(info)
        ):
            yield Path(entry.path)


def describe_file(path: Path) -> dict:
    info = path.stat()

    return {
        "path": str(path),
        "name": path.name,
        "type": "folder" if path.is_dir() else "file",
        "size": format_size(info.st_size) if path.is_file() else None,
        "size_bytes": info.st_size if path.is_file() else None,
        "modified": _timestamp(info.st_mtime),
        "created": _timestamp(getattr(info, "st_birthtime", info.st_ctime)),
        "extension": path.suffix.lower() or None,
        "read_only": not info.st_mode & stat.S_IWRITE,
        "online_only": is_online_only(info),
    }


def _timestamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds).strftime("%Y-%m-%d %H:%M:%S")


def format_size(size: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024

    return f"{size:.1f} TB"


# ----------------------------------------------------------------------
# Running commands
# ----------------------------------------------------------------------

@dataclass
class CommandResult:
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool = False


def run_command(
    arguments: list[str], timeout: float, cwd: Path | None = None
) -> CommandResult:
    """Run a program without a shell and collect its output.

    Standard input is closed: a child that inherited it would swallow the MCP
    messages meant for the server. On timeout the whole process tree is ended.
    """
    try:
        process = subprocess.Popen(
            arguments,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as error:
        raise ToolError(f"Could not start {arguments[0]}: {error}") from error

    try:
        stdout, stderr = process.communicate(timeout=timeout)
        return CommandResult(process.returncode, stdout, stderr)

    except subprocess.TimeoutExpired:
        _end_process_tree(process.pid)
        stdout, stderr = process.communicate()
        return CommandResult(None, stdout, stderr, timed_out=True)


def _end_process_tree(pid: int) -> None:
    try:
        parent = psutil.Process(pid)
        family = [*parent.children(recursive=True), parent]
    except psutil.NoSuchProcess:
        return

    for process in family:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            pass


def shorten(text: str, limit: int = 6000) -> str:
    """Keep the end of long output, where errors and totals are."""
    text = text.strip()

    if len(text) <= limit:
        return text

    return f"... ({len(text) - limit} earlier characters left out)\n{text[-limit:]}"
