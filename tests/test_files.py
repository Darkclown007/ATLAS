import os
import subprocess
import sys

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app.servers.common import resolve_path
from app.servers.files import server as files


def test_search_by_pattern_and_by_word(project):
    assert len(files.search_files("*.py")["matches"]) == 3
    assert files.search_files("report")["matches"] == [str(project / "report.pdf")]


def test_read_the_end_of_a_file(project):
    result = files.read_file("service.log", start_line=-1)

    assert result["first_line"] == result["total_lines"] == 4
    assert "Retrying" in result["content"]


def test_search_content(project):
    result = files.search_file_content("error", file_pattern="*.log")

    assert [match["line"] for match in result["matches"]] == [3]


def test_metadata_and_listing(project):
    assert files.get_file_metadata("app.py")["extension"] == ".py"
    assert files.list_directory()["total"] >= 6


@pytest.mark.parametrize("path", ["..", "../..", "C:/Windows/win.ini", "~"])
def test_paths_outside_the_allowed_folder_are_refused(project, path):
    with pytest.raises(ToolError, match="not allowed"):
        resolve_path(path)


def test_private_files_are_hidden_everywhere(project):
    with pytest.raises(ToolError, match="passwords"):
        files.read_file(".env")

    assert not files.search_files("*.env*")["matches"]
    assert not files.search_file_content("PASSWORD")["matches"]


def test_private_folders_are_refused(project):
    (project / ".ssh").mkdir()
    (project / ".ssh" / "config").write_text("Host example")

    with pytest.raises(ToolError, match="private"):
        files.read_file(".ssh/config")


@pytest.mark.skipif(sys.platform != "win32", reason="junctions exist only on Windows")
def test_a_junction_cannot_lead_outside(project, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "notes.txt").write_text("outside")
    link = project / "link"
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
        check=True, capture_output=True,
    )

    try:
        with pytest.raises(ToolError, match="not allowed"):
            files.read_file("link/notes.txt")

        assert not files.search_files("notes.txt")["matches"]
    finally:
        os.rmdir(link)


def test_binary_files_are_refused(project):
    (project / "data.bin").write_bytes(b"\x00\x01\x02")

    with pytest.raises(ToolError, match="binary"):
        files.read_file("data.bin")
