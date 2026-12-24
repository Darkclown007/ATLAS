# How ATLAS works

One rule shapes the design: **each part knows only its own job.** The AI engine does
not know how CPU use is measured. The MCP Manager does not know what a network
interface is. The servers do not know that a language model exists. That is why a
new server can be added without changing the rest.

```text
 Desktop window (app/gui)        Terminal (app/main.py)
            \                       /
             ATLAS application (app/core/application.py)
                 |                          |
          AI engine (app/ai)        MCP Manager (app/core/mcp_manager.py)
                 |                          |
          Ollama and its model       MCP servers (app/servers), one process each
                                    system  network  coding  files  documents
```

## What happens when you ask a question

1. The window or terminal passes the question to the **agent** (`app/ai/agent.py`).
2. The **tool selector** (`app/ai/tool_selector.py`) picks up to 14 of the tools that
   share words with the question. A small model works faster and better with a short
   list. If nothing matches, it offers every tool.
3. The **model** either answers or asks for one or more tools.
4. For each tool, the **permission policy** (`app/core/permissions.py`) decides
   whether to ask you first.
5. The **MCP Manager** sends the call to the server that owns the tool.
6. The result goes back to the model. Steps 3 to 6 repeat until it answers, or until
   the limit of 8 rounds, when it must answer with what it has.

## The parts

| File | Responsibility |
|---|---|
| `app/main.py` | Entry point: desktop application, terminal chat, single question |
| `app/core/application.py` | Creates the parts and connects them |
| `app/core/mcp_manager.py` | Connections, tool discovery, execution, history, recovery |
| `app/core/tool_registry.py` | Which tools exist and which server owns each one |
| `app/core/permissions.py` | Which tools need your approval |
| `app/core/config.py` | Reads, checks and writes the configuration files |
| `app/core/chat_store.py` | Saves chats, lists them and reads them again |
| `app/core/logging_setup.py` | Log files |
| `app/ai/llm_client.py` | Talks to Ollama |
| `app/ai/tool_selector.py` | Shortens the tool list for each question |
| `app/ai/agent.py` | The conversation, and the loop described above |
| `app/servers/common.py` | File access rules and running programs, shared by the servers |
| `app/servers/*/server.py` | The five MCP servers |
| `app/gui/backend.py` | Runs ATLAS on a second thread so that the window never freezes |
| `app/gui/*.py` | One file per page, plus the chat list, the window and its colours |
| `installer/` | Installs the [standalone app](standalone-app.md) and draws its logo |
| `app/self_test.py` | Checks a copy of ATLAS from end to end |
| `app/clients/system_client.py` | The original single-server example client |

## How chats are saved

The window saves a chat when you send a question and again when the answer is there.
Each chat is one JSON file in the `chats` folder, with two parts: what the window shows,
and what the model saw, tool results included. The second part lets a reopened chat go
on where it ended.

Results of earlier questions are marked as old when they are sent to the model again.
Without that mark, a model asked "and now?" repeats the old reading instead of using the
tool again.

Chats in the terminal are not saved.

## How failures are handled

- **A server cannot start.** The others still connect, and the Servers page shows why.
- **A server crashes during a call.** It is restarted. The call is not repeated,
  because a tool that runs code might then run twice.
- **A tool hangs.** It is given up after 150 seconds. Programs started by the coding
  server have shorter limits and are ended together with any programs they started.
- **A tool fails.** The model is told, so that it can say so or try another way.
- **Two servers offer a tool with the same name.** The second server is refused, so a
  new server cannot silently replace a tool you rely on.
- **The conversation outgrows the model's context.** The oldest exchanges are dropped
  first, then long results are shortened.

## How access is limited

- **Files.** Every path is made absolute, links are followed, and the result is checked
  against the allowed folders and the list of private names. Searches use the same
  check, and skip cloud files that are not downloaded.
- **Programs.** They are started without a shell, so text in a question cannot turn
  into extra commands. Host names are checked before they reach `ping`.
- **Approval.** A tool runs without asking only if its server is marked `trusted` in
  `servers.json` and declares the tool read-only, or if you listed it yourself. If
  nobody can be asked, the answer is no.
- **Text in files.** The model is told to treat it as data. A small model can still be
  misled by it, which is why running code always needs a person's approval.

## Possible next steps

These were set aside as extensions in the project plan: several models at once,
background monitoring, long-running tasks, installing servers as plugins, and an
optional cloud model.
