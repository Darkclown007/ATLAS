import subprocess

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app.servers.coding import server as coding


def test_structure_puts_files_below_their_folder(project):
    (project / "package").mkdir()
    (project / "package" / "module.py").write_text("")
    lines = coding.get_project_structure()["tree"].splitlines()

    assert lines[lines.index("package/") + 1] == "  module.py"


def test_syntax_check_finds_the_broken_file(project):
    result = coding.check_python_syntax()

    assert not result["valid"]
    assert [(e["file"], e["line"]) for e in result["errors"]] == [
        (str(project / "broken.py"), 1)
    ]


def test_find_definitions(project):
    found = coding.find_definitions("average")

    assert found["definitions"][0]["signature"] == "average(values)"
    assert found["definitions"][0]["line"] == 1


def test_source_code_has_line_numbers(project):
    assert coding.read_source_code("app.py", 2, 1)["code"].startswith("2: ")


def test_crash_is_reproduced_and_analysed(project):
    run = coding.run_python_file("app.py")
    analysis = coding.analyse_traceback(run["errors"])

    assert run["exit_code"] == 1
    assert analysis["exception"] == "ZeroDivisionError"
    assert analysis["likely_location"]["line"] == 2
    assert "> 2:" in analysis["likely_location"]["source"]


def test_a_program_that_hangs_is_stopped(project):
    (project / "hang.py").write_text("import time\ntime.sleep(60)")

    assert coding.run_python_file("hang.py", timeout_seconds=1)["timed_out"]


def test_run_tests_reports_the_failure(project):
    result = coding.run_tests()

    assert not result["passed"]
    assert any("test_wrong" in line for line in result["failures"])


def test_test_target_cannot_leave_the_project(project):
    with pytest.raises(ToolError):
        coding.run_tests(target="../../elsewhere.py::test")


def test_missing_dependency(project):
    result = coding.inspect_dependencies()

    assert result["missing"] == ["no-such-package-atlas"]


def test_git_information_hides_passwords(project):
    def git(*arguments):
        subprocess.run(["git", *arguments], cwd=project, check=True, capture_output=True)

    git("init", "-b", "trunk")
    git("remote", "add", "origin", "https://user:token@example.com/x.git")
    info = coding.get_git_info()

    assert "trunk" in info["branch"]
    assert info["changed_files"] > 0
    assert all("token" not in remote for remote in info["remotes"])


def test_text_that_is_not_a_traceback(project):
    with pytest.raises(ToolError):
        coding.analyse_traceback("hello")
