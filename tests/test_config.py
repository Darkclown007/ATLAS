import json

import pytest

from app.core import config
from app.core.config import (
    ConfigError, ServerConfig, Settings, load_servers, load_settings,
    save_servers, save_settings
)


def test_the_shipped_server_list_is_valid():
    names = [server.name for server in load_servers()]

    assert names == ["system", "network", "coding", "files", "documents"]


def test_settings_survive_saving(tmp_path):
    path = tmp_path / "settings.json"
    save_settings(Settings(model="some-model", max_steps=3), path)

    assert load_settings(path) == Settings(model="some-model", max_steps=3)


def test_missing_settings_give_the_defaults(tmp_path):
    assert load_settings(tmp_path / "none.json") == Settings()


def test_servers_survive_saving(tmp_path):
    path = tmp_path / "servers.json"
    servers = [
        ServerConfig("one", command="tool", args=["-x"], enabled=False),
        ServerConfig("two", url="https://example.com/mcp"),
    ]
    save_servers(servers, path)

    assert load_servers(path) == servers


def test_a_deleted_project_folder_falls_back_to_the_default(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"workspace": str(tmp_path / "gone"), "max_steps": 3}))
    settings = load_settings(path)

    assert settings.workspace == Settings().workspace
    assert settings.max_steps == 3


def test_a_window_program_starts_servers_with_the_console_python(monkeypatch):
    monkeypatch.setattr(config.sys, "executable", r"C:\Apps\ATLAS\.venv\Scripts\pythonw.exe")
    command, arguments = ServerConfig("files", module="app.servers.files.server").launch_command()

    assert command == r"C:\Apps\ATLAS\.venv\Scripts\python.exe"
    assert arguments == ["-m", "app.servers.files.server"]


@pytest.mark.parametrize("values", [
    {"max_steps": 0}, {"ollama_url": "localhost"}, {"workspace": 5},
    {"allowed_roots": []}, {"max_steps": "many"}, {"unknown": 1},
])
def test_bad_settings_are_reported(tmp_path, values):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(values))

    with pytest.raises(ConfigError):
        load_settings(path)


@pytest.mark.parametrize("entry", [
    {"name": "x"}, {"name": "", "command": "y"},
    {"name": "x", "command": "y", "url": "https://z"},
])
def test_bad_servers_are_reported(tmp_path, entry):
    path = tmp_path / "servers.json"
    path.write_text(json.dumps({"servers": [entry]}))

    with pytest.raises(ConfigError):
        load_servers(path)
