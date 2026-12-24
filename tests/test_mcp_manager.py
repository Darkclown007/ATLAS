import asyncio
import sys

import pytest

from app.core.config import ServerConfig, load_servers
from app.core.mcp_manager import MCPManager, ToolExecutionError

# A server with every awkward behaviour the manager has to cope with.
AWKWARD_SERVER = '''
import os, time
from mcp.server import MCPServer
mcp = MCPServer("awkward")

@mcp.tool()
def echo(text: str) -> str:
    return text

@mcp.tool()
def numbers() -> list:
    return [1, 2, 3]

@mcp.tool()
def crash() -> str:
    os._exit(1)

@mcp.tool()
def fail() -> str:
    raise RuntimeError("internal detail")

@mcp.tool()
def sleep() -> str:
    time.sleep(3)
    return "late"

mcp.run()
'''


@pytest.fixture
def awkward(tmp_path):
    script = tmp_path / "awkward.py"
    script.write_text(AWKWARD_SERVER)

    return ServerConfig("awkward", command=sys.executable, args=[str(script)])


def run(scenario, **options):
    """Run an async scenario with a manager that is always closed."""
    async def wrapped():
        manager = MCPManager(**options)

        try:
            return await scenario(manager)
        finally:
            await manager.disconnect_all()

    return asyncio.run(wrapped())


def test_all_shipped_servers_connect():
    async def scenario(manager):
        errors = await manager.connect_all(load_servers())
        return errors, manager.list_servers(), manager.list_tools()

    errors, servers, tools = run(scenario)

    assert errors == {}
    assert len(servers) == 5
    assert all(server["status"] == "connected" for server in servers)
    assert len(tools) == sum(len(server["tools"]) for server in servers)
    # Only the tools that run code may lack the read-only mark.
    assert {t.name for t in tools if not t.read_only} == {"run_tests", "run_python_file"}


def test_results_are_decoded_and_recorded(awkward):
    async def scenario(manager):
        await manager.connect(awkward)
        text = await manager.execute_tool("echo", {"text": "hello"})
        numbers = await manager.execute_tool("numbers")
        await manager.execute_tool("echo", {"text": "quiet"}, record=False)
        return text.data, numbers.data, list(manager.history)

    text, numbers, history = run(scenario)

    assert text == "hello"
    assert numbers == [1, 2, 3]
    assert [record.tool for record in history] == ["echo", "numbers"]


def test_failures_are_reported_and_recorded(awkward):
    async def scenario(manager):
        await manager.connect(awkward)

        for name, arguments in (("missing", {}), ("fail", {}), ("echo", {})):
            with pytest.raises(ToolExecutionError):
                await manager.execute_tool(name, arguments)

        return [record.success for record in manager.history]

    assert run(scenario) == [False, False]


def test_a_crashed_server_is_restarted(awkward):
    async def scenario(manager):
        await manager.connect(awkward)

        with pytest.raises(ToolExecutionError, match="restarted"):
            await manager.execute_tool("crash")

        return (await manager.execute_tool("echo", {"text": "back"})).data

    assert run(scenario) == "back"


def test_a_slow_tool_times_out(awkward):
    async def scenario(manager):
        await manager.connect(awkward)

        with pytest.raises(ToolExecutionError, match="did not finish"):
            await manager.execute_tool("sleep")

    run(scenario, tool_timeout=0.5)


def test_one_bad_server_does_not_stop_the_others(awkward):
    bad = ServerConfig("bad", command="no-such-program-atlas")

    async def scenario(manager):
        errors = await manager.connect_all([bad, awkward])
        return errors, {s["name"]: s["status"] for s in manager.list_servers()}

    errors, status = run(scenario)

    assert list(errors) == ["bad"]
    assert status == {"bad": "failed", "awkward": "connected"}


def test_duplicate_tool_names_are_refused(awkward):
    twin = ServerConfig("twin", command=awkward.command, args=awkward.args)

    async def scenario(manager):
        await manager.connect(awkward)

        with pytest.raises(ConnectionError, match="Duplicate tool name"):
            await manager.connect(twin)

        return {tool.server for tool in manager.list_tools()}

    assert run(scenario) == {"awkward"}


def test_disconnecting_removes_the_tools(awkward):
    async def scenario(manager):
        await manager.connect(awkward)
        await manager.disconnect("awkward")
        return manager.list_tools(), manager.list_servers()[0]["status"]

    assert run(scenario) == ([], "disconnected")
