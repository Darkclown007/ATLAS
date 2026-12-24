import asyncio
from types import SimpleNamespace

import pytest

from app.ai.agent import Agent
from app.ai.llm_client import LLMReply, ToolCall
from app.ai.tool_selector import ToolSelector
from app.core.config import ServerConfig, Settings, load_servers
from app.core.mcp_manager import ToolExecutionError
from app.core.permissions import PermissionPolicy
from app.core.tool_registry import ToolInfo, ToolRegistry

READ = ToolInfo("get_memory_usage", "system", "Retrieves RAM information", read_only=True)
RUN = ToolInfo("run_tests", "system", "Runs tests")
SERVERS = [ServerConfig("system", module="x", trusted=True)]


class ScriptedModel:
    """Stands in for the LLM and replays prepared replies."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    async def chat(self, messages, tools=None, on_text=None):
        self.requests.append((messages, tools))
        reply = self.replies.pop(0)

        if isinstance(reply, Exception):
            raise reply

        calls = [ToolCall(name, arguments) for name, arguments in reply.get("calls", [])]
        text = reply.get("text", "")

        if text and on_text:
            await on_text(text)

        message = {"role": "assistant", "content": text}

        return LLMReply(text, calls, message)


class FakeManager:

    def __init__(self, result="42 GB"):
        self.tools = ToolRegistry()
        self.tools.add_server_tools("system", [READ, RUN])
        self.result = result
        self.calls = []

    def list_tools(self):
        return list(self.tools)

    def list_servers(self):
        return [{"name": "system", "status": "connected", "tools": ["get_memory_usage"]}]

    async def execute_tool(self, name, arguments=None):
        self.calls.append(name)

        if isinstance(self.result, Exception):
            raise self.result

        return SimpleNamespace(data=self.result, text=str(self.result))


def make_agent(model, manager, **settings):
    settings = Settings(**settings)

    return Agent(
        model, manager, ToolSelector(SERVERS, 14),
        PermissionPolicy(settings, SERVERS), settings,
    )


def tool_messages(model):
    return [m["content"] for m in model.requests[-1][0] if m["role"] == "tool"]


def test_the_result_of_a_tool_reaches_the_model():
    model = ScriptedModel({"calls": [("get_memory_usage", {})]}, {"text": "You use 42 GB."})
    manager = FakeManager()
    answer = asyncio.run(make_agent(model, manager).ask("RAM?"))

    assert answer == "You use 42 GB."
    assert manager.calls == ["get_memory_usage"]
    assert tool_messages(model) == ["42 GB"]


@pytest.mark.parametrize("allowed", [True, False])
def test_risky_tools_wait_for_approval(allowed):
    model = ScriptedModel({"calls": [("run_tests", {})]}, {"text": "Done."})
    manager = FakeManager()
    asked = []

    async def approve(tool, arguments):
        asked.append(tool.name)
        return allowed

    asyncio.run(make_agent(model, manager).ask("Run tests", approve=approve))

    assert asked == ["run_tests"]
    assert manager.calls == (["run_tests"] if allowed else [])


def test_risky_tools_are_refused_when_nobody_can_be_asked():
    model = ScriptedModel({"calls": [("run_tests", {})]}, {"text": "Not run."})
    manager = FakeManager()
    asyncio.run(make_agent(model, manager).ask("Run tests"))

    assert manager.calls == []
    assert "did not approve" in tool_messages(model)[0]


def test_policy():
    untrusted = [ServerConfig("system", module="x", trusted=False)]

    assert not PermissionPolicy(Settings(), SERVERS).needs_approval(READ)
    assert PermissionPolicy(Settings(), SERVERS).needs_approval(RUN)
    assert PermissionPolicy(Settings(), untrusted).needs_approval(READ)
    assert not PermissionPolicy(
        Settings(auto_approved_tools=["run_tests"]), SERVERS
    ).needs_approval(RUN)


def test_tool_errors_and_unknown_tools_go_back_to_the_model():
    model = ScriptedModel(
        {"calls": [("get_memory_usage", {}), ("invented", {})]}, {"text": "It failed."}
    )
    manager = FakeManager(ToolExecutionError("sensor offline"))
    asyncio.run(make_agent(model, manager).ask("RAM?"))
    first, second = tool_messages(model)

    assert "sensor offline" in first
    assert "no tool named 'invented'" in second


def test_a_model_that_never_stops_is_stopped():
    calls = [{"calls": [("get_memory_usage", {"n": n})]} for n in range(3)]
    model = ScriptedModel(*calls, {"text": "Enough."})
    answer = asyncio.run(make_agent(model, FakeManager(), max_steps=3).ask("RAM?"))

    assert answer == "Enough."
    assert model.requests[-1][1] is None


def test_an_exact_repeat_is_not_run_again():
    call = {"calls": [("get_memory_usage", {})]}
    model = ScriptedModel(call, call, {"text": "42."})
    manager = FakeManager()
    asyncio.run(make_agent(model, manager).ask("RAM?"))

    assert manager.calls == ["get_memory_usage"]


def test_questions_about_atlas_are_answered_from_the_manager():
    model = ScriptedModel({"text": "One."})
    asyncio.run(make_agent(model, FakeManager()).ask("Which servers?"))
    system = model.requests[0][0][0]

    assert system["role"] == "system"
    assert "- system (connected): get_memory_usage" in system["content"]


def test_a_failed_question_leaves_no_trace():
    model = ScriptedModel(RuntimeError("model died"), {"text": "Hello."})
    agent = make_agent(model, FakeManager())

    async def scenario():
        with pytest.raises(RuntimeError):
            await agent.ask("first")

        await agent.ask("second")

    asyncio.run(scenario())
    users = [m["content"] for m in model.requests[-1][0] if m["role"] == "user"]

    assert users == ["second"]


def test_history_is_kept_but_stays_within_the_context():
    replies = [{"text": "answer " * 300} for _ in range(12)]
    model = ScriptedModel(*replies)
    agent = make_agent(model, FakeManager(), context_tokens=2048)

    async def scenario():
        for number in range(12):
            await agent.ask(f"question {number}")

    asyncio.run(scenario())
    users = [m["content"] for m in model.requests[-1][0] if m["role"] == "user"]
    second = [m["content"] for m in model.requests[1][0] if m["role"] == "user"]

    assert second == ["question 0", "question 1"]
    assert users[-1] == "question 11"
    assert len(users) < 12


def test_an_earlier_conversation_can_go_on():
    first = ScriptedModel({"calls": [("get_memory_usage", {})]}, {"text": "42 GB."})
    agent = make_agent(first, FakeManager())
    asyncio.run(agent.ask("RAM?"))

    second = ScriptedModel({"text": "The same."})
    reopened = make_agent(second, FakeManager())
    reopened.restore(agent.messages)
    asyncio.run(reopened.ask("And now?"))
    _, *sent = second.requests[0][0]

    assert [m["role"] for m in sent] == ["user", "assistant", "tool", "assistant", "user"]
    # Old readings must not pass for current ones, but only the model sees the mark.
    assert sent[2]["content"].startswith("[Old result")
    assert reopened.messages[2]["content"] == "42 GB"
    assert tool_messages(first) == ["42 GB"]


def test_a_huge_result_is_shortened():
    model = ScriptedModel({"calls": [("get_memory_usage", {})]}, {"text": "Long."})
    asyncio.run(make_agent(model, FakeManager("x" * 100_000)).ask("RAM?"))

    assert len(tool_messages(model)[0]) < 10_000


@pytest.mark.parametrize("request_text, expected", [
    ("Why is my laptop slow?", "get_cpu_usage"),
    ("Is the internet working?", "check_internet_connection"),
    ("Summarise this PDF", "read_pdf"),
    ("Run the tests in my project", "run_tests"),
    ("Find the Python files in my project", "search_files"),
    ("Check my GPU temperature", "get_gpu_info"),
])
def test_selector_keeps_the_right_tool(request_text, expected):
    from app.servers.coding.server import mcp as coding
    from app.servers.documents.server import mcp as documents
    from app.servers.files.server import mcp as files
    from app.servers.network.server import mcp as network
    from app.servers.system.server import mcp as system

    async def discover():
        tools = []

        for name, server in {
            "system": system, "network": network, "coding": coding,
            "files": files, "documents": documents,
        }.items():
            for tool in await server.list_tools():
                tools.append(ToolInfo(tool.name, name, tool.description or ""))

        return tools

    tools = asyncio.run(discover())
    selected = ToolSelector(load_servers(), 14).select(request_text, tools)

    assert len(selected) <= 14 < len(tools)
    assert expected in {tool.name for tool in selected}


def test_unfamiliar_wording_offers_every_tool():
    tools = [ToolInfo(f"tool_{n}", "system") for n in range(20)]

    assert ToolSelector(SERVERS, 5).select("xyzzy", tools) == tools
