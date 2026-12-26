"""Configuration for ATLAS.

Two files live in ``config/``, in the project folder when ATLAS runs from source
and in ``%LOCALAPPDATA%\\ATLAS`` when it runs as an installed app:

* ``servers.json``  - which MCP servers exist. Shared, kept in version control.
* ``settings.json`` - this computer's preferences. Written by the Settings page,
  created on first save, and ignored by Git.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

logger = logging.getLogger(__name__)

# The folder that holds the "app" package.
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# installer/install.py leaves this file in the copy it installs.
INSTALLED = (PROJECT_ROOT / "installed.txt").is_file()


def _data_folder() -> Path:
    """Where ATLAS keeps its configuration, chats, study guides and logs."""
    if override := os.environ.get("ATLAS_DATA_DIR"):
        return Path(override).resolve()

    if not INSTALLED:
        return PROJECT_ROOT

    local = os.environ.get("LOCALAPPDATA")

    return Path(local) / "ATLAS" if local else Path.home() / ".atlas"


DATA_DIR = _data_folder()
CONFIG_DIR = DATA_DIR / "config"
LOG_DIR = DATA_DIR / "logs"
CHATS_DIR = DATA_DIR / "chats"
STUDY_DIR = DATA_DIR / "study"
SERVERS_FILE = CONFIG_DIR / "servers.json"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
SHIPPED_SERVERS_FILE = PROJECT_ROOT / "config" / "servers.json"

# The installed app has no project of its own to start in.
DEFAULT_WORKSPACE = Path.home() if INSTALLED else PROJECT_ROOT

# Environment variables that carry file-access settings to the server processes.
ENV_ALLOWED_ROOTS = "ATLAS_ALLOWED_ROOTS"
ENV_WORKSPACE = "ATLAS_WORKSPACE"


class ConfigError(ValueError):
    """A configuration file is missing something or holds an invalid value."""


@dataclass
class ServerConfig:
    """How to start or reach one MCP server."""

    name: str
    description: str = ""
    # Exactly one of these three says where the server is.
    module: str | None = None
    command: str | None = None
    url: str | None = None

    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None
    enabled: bool = True
    # Only a trusted server's "read-only" claims are believed (see permissions.py).
    trusted: bool = False
    keywords: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.name:
            raise ConfigError("Every server needs a name.")

        targets = [t for t in (self.module, self.command, self.url) if t]

        if len(targets) != 1:
            raise ConfigError(
                f"Server '{self.name}' must set exactly one of "
                "'module', 'command' or 'url'."
            )

    def launch_command(self) -> tuple[str, list[str]]:
        """The process to start, for servers that run on this computer."""
        if self.module:
            return console_python(), ["-m", self.module, *self.args]

        if self.command:
            return self.command, list(self.args)

        raise ConfigError(f"Server '{self.name}' is remote and has no command.")


@dataclass
class Settings:
    """User preferences."""

    ollama_url: str = "http://127.0.0.1:11434"
    # Empty means "use the first installed model that supports tools".
    model: str = ""
    context_tokens: int = 8192
    temperature: float = 0.1
    thinking: bool = False
    max_steps: int = 8
    max_tools_per_request: int = 14
    tool_timeout_seconds: float = 150.0

    # File access. Relative paths are resolved against the workspace.
    workspace: str = str(DEFAULT_WORKSPACE)
    allowed_roots: list[str] = field(default_factory=lambda: [str(Path.home())])

    # Tools that may run without asking, in addition to read-only ones.
    auto_approved_tools: list[str] = field(default_factory=list)

    dashboard_refresh_seconds: float = 4.0

    def validate(self) -> None:
        checks = [
            (self.ollama_url.startswith(("http://", "https://")),
             "The Ollama address must start with http:// or https://."),
            (1024 <= self.context_tokens <= 262144,
             "Context size must be between 1024 and 262144 tokens."),
            (0 <= self.temperature <= 2, "Temperature must be between 0 and 2."),
            (1 <= self.max_steps <= 30, "Max steps must be between 1 and 30."),
            (self.max_tools_per_request >= 1, "At least one tool must be allowed."),
            (self.tool_timeout_seconds > 0, "Tool timeout must be positive."),
            (self.dashboard_refresh_seconds >= 1,
             "Dashboard refresh must be at least 1 second."),
            (bool(self.allowed_roots), "At least one allowed folder is needed."),
            (Path(self.workspace).is_dir(),
             f"The workspace folder does not exist: {self.workspace}"),
        ]

        for passed, message in checks:
            if not passed:
                raise ConfigError(message)

    def server_environment(self, extra_folder: Path | None = None) -> dict[str, str]:
        """Environment variables handed to every local MCP server."""
        roots = list(self.allowed_roots)

        if self.workspace not in roots:
            roots.append(self.workspace)

        if extra_folder:
            roots.append(str(extra_folder))

        return {
            ENV_ALLOWED_ROOTS: os.pathsep.join(roots),
            ENV_WORKSPACE: self.workspace,
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        }


def console_python() -> str:
    """The interpreter for server processes.

    ``pythonw.exe`` has no standard streams, so a server started with it could
    not speak MCP over stdio. Use the ``python.exe`` beside it instead.
    """
    executable = Path(sys.executable)

    if executable.name.lower() == "pythonw.exe":
        return str(executable.with_name("python.exe"))

    return str(executable)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ConfigError(f"{path.name} is not valid JSON: {error}") from error

    if not isinstance(data, dict):
        raise ConfigError(f"{path.name} must contain a JSON object.")

    return data


def _build(cls, values: dict, where: str):
    known = {f.name for f in fields(cls)}
    unknown = set(values) - known

    if unknown:
        raise ConfigError(f"Unknown setting in {where}: {', '.join(sorted(unknown))}")

    try:
        return cls(**values)
    except TypeError as error:
        raise ConfigError(f"Invalid entry in {where}: {error}") from error


def load_servers(path: Path = SERVERS_FILE) -> list[ServerConfig]:
    # Until the user changes the list, the installed app uses the shipped one.
    if path == SERVERS_FILE and not path.exists():
        path = SHIPPED_SERVERS_FILE

    if not path.exists():
        raise ConfigError(f"Server configuration not found: {path}")

    entries = _read_json(path).get("servers", [])
    servers = [_build(ServerConfig, entry, path.name) for entry in entries]
    names = [server.name for server in servers]
    duplicates = {name for name in names if names.count(name) > 1}

    if duplicates:
        raise ConfigError(f"Duplicate server name: {', '.join(sorted(duplicates))}")

    return servers


def load_settings(path: Path = SETTINGS_FILE) -> Settings:
    if not path.exists():
        return Settings()

    settings = _build(Settings, _read_json(path), path.name)

    # A project folder can be moved or deleted. That must not stop ATLAS opening.
    if isinstance(settings.workspace, str) and not Path(settings.workspace).is_dir():
        logger.warning("The project folder is gone: %s", settings.workspace)
        settings.workspace = str(DEFAULT_WORKSPACE)

    try:
        settings.validate()
    except TypeError as error:
        raise ConfigError(f"Wrong type of value in {path.name}: {error}") from error

    return settings


def save_settings(settings: Settings, path: Path = SETTINGS_FILE) -> None:
    settings.validate()
    write_json(path, asdict(settings))


def save_servers(servers: list[ServerConfig], path: Path = SERVERS_FILE) -> None:
    entries = []

    for server in servers:
        # Leave out empty fields to keep the file easy to edit by hand.
        entries.append({
            key: value for key, value in asdict(server).items()
            if value not in (None, "", [], {})
        })

    write_json(path, {"servers": entries})


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    # Write beside the target first so a crash cannot leave half a file.
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    temporary.replace(path)
