# ATLAS

**Adaptive Technical and Logic Assistance System**: an engineering assistant that
runs on your own computer. Ask a question in plain language. ATLAS chooses the
right tools, runs them, and explains the real results.

It uses a local language model through [Ollama](https://ollama.com), and gets its
abilities from MCP (Model Context Protocol) servers. Your questions, files, saved chats
and study guides stay on your computer, unless you add a remote server yourself. The
PC check-up and the network tools do contact outside addresses to test your connection.

![The ATLAS chat page](docs/images/chat.png)

## Start ATLAS

### From the Start menu

Open the Start menu, type **ATLAS** and press Enter. This is the standalone app, which
does not need PyCharm. [How to install, update or remove it](docs/standalone-app.md).

### In PyCharm

1. Open the ATLAS project.
2. Choose **ATLAS** in the run menu at the top right and press **Run**.

The same menu has **ATLAS terminal chat**, **ATLAS tests** and **Install ATLAS app**.

### From a terminal

Run these in the project folder:

```powershell
.venv\Scripts\python.exe -m app.main
```

| Command | What it does |
|---|---|
| `python -m app.main` | Opens the desktop application |
| `python -m app.main --cli` | Chat in the terminal |
| `python -m app.main --ask "Check my CPU usage."` | Answers one question and exits |
| `python -m app.main --list-tools` | Shows every server and tool |

However you start it, Ollama must be running. If it is not, ATLAS says so and the dashboard still works.

## Set up on another computer

You need Python 3.12 or newer and Ollama. ATLAS was built and tested on Windows 11
with Python 3.14; Linux and macOS have not been tested.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
ollama pull qwen3:8b
.venv\Scripts\python.exe -m app.main
```

Any Ollama model that supports tools will do. ATLAS uses the first one it finds
until you choose one in Settings.

## What you can ask

| Ask | What ATLAS does |
|---|---|
| Why is my RAM usage high? | Reads memory use, then finds the programs using the most |
| Check my internet connection. | Tests public servers and name lookup separately |
| Check my GPU temperature. | Reads the NVIDIA driver |
| Find the error in broken.py. | Reads or checks the source code |
| Find the reason app.py is crashing. | Runs it with your approval, then reads the traceback |
| Run the tests in my project. | Runs them with your approval and explains the failures |
| Summarise report.pdf. | Extracts the text and summarises it |
| Analyse service.log for errors. | Reads the log and explains what went wrong |
| Which MCP servers are connected? | Lists them with their status |

File names are looked up in the **current project**, which you set in Settings. You
can also give a full path. The complete list of tools is in
[docs/tools.md](docs/tools.md).

## The application

- **Chat**: ask questions. Each tool is shown as it runs. **Stop** ends an answer
  early, and **New chat** starts a separate conversation.
- **Previous chats**, in the sidebar: every chat, the latest first. Click one to read it
  or go on with it. To delete one, right-click it and choose **Delete**.
- **Study**: turns your study material into a summary, notes and a quiz.
  [More below](#study-with-your-own-material).
- **Check-up**: one button checks the processor, memory, disks, graphics card and
  internet connection, and tells you what is wrong and what to do about it. It takes a
  few seconds and does not use the language model.
- **Dashboard**: live CPU, memory, GPU and disk use.
- **Servers**: see each server's status and tools. Turn servers on or off,
  reconnect them, or add your own.
- **History**: every tool that ran, with its arguments, result and duration.
- **Settings**: the model, the current project, file access and permissions.

![The ATLAS dashboard](docs/images/dashboard.png)

## Study with your own material

1. Open **Study** and drop your files on the page, or press **Choose files**. PDF, Word
   (`.docx`), PowerPoint (`.pptx`), Markdown and text files work. Files you add together
   become one study guide.
2. ATLAS works through the material part by part. You can read the notes and start the
   quiz while the rest is being written.
3. Open the **Summary**, **Notes** and **Quiz** tabs. The quiz explains each answer
   straight away and lists what to look at again at the end. **New questions** writes a
   different quiz.
4. **Save as** puts everything in a PDF or Markdown file, with the quiz answers at the
   end, so that you can print it.

![Notes on the Study page](docs/images/study.png)

**It takes time.** Expect a few minutes for every 5 to 10 pages with a 9B model on a
4 GB graphics card. You can keep using ATLAS meanwhile. A question in the chat waits for
the step that is running and then goes first. **Stop** keeps what is finished, and
**Continue** does the rest, also after a restart.

**Check what matters.** Notes and quiz answers come from a small model and can be
wrong. Each one names the file and pages it came from.

ATLAS cannot read scans, photos or handwriting. Your own files are never changed.

## Safety

**ATLAS asks before it runs code.** Tools that only read run straight away. The two
that run code, `run_tests` and `run_python_file`, show you exactly what they will
run and wait for your answer. So does every tool of a server you add yourself. You
can list tools that may skip the question under **Run without asking** in Settings.

An approved program runs with your normal user rights. It is not in a sandbox, so
approve only code you trust.

**ATLAS reads only the folders you allow.** The default is your user folder. Inside
it, ATLAS refuses files that usually hold passwords or keys (such as `.env`, `*.pem`
and `id_rsa`) and private folders (such as `.ssh` and `AppData`). ATLAS
has no tool that edits or deletes files, but a program you approve can do so.

**Check important answers.** A small local model can misread a result. The History
page shows exactly what each tool returned.

## Settings

The Settings page writes `config/settings.json`, which is specific to your computer
and ignored by Git. The standalone app keeps its own copy in `%LOCALAPPDATA%\ATLAS`. Delete the file to return to the defaults.

| Setting | Default | Meaning |
|---|---|---|
| `model` | empty | The Ollama model. Empty means the first that supports tools |
| `ollama_url` | `http://127.0.0.1:11434` | Where Ollama runs |
| `context_tokens` | 8192 | How much the model can consider at once. More needs more memory |
| `temperature` | 0.1 | Lower gives steadier answers |
| `thinking` | false | Lets the model reason first. Slower |
| `max_steps` | 8 | The most rounds of tools for one question |
| `max_tools_per_request` | 14 | The most tools offered to the model at once |
| `tool_timeout_seconds` | 150 | When a tool that hangs is given up |
| `workspace` | the ATLAS folder | The current project |
| `allowed_roots` | your user folder | The folders ATLAS may read |
| `auto_approved_tools` | none | Tools that may skip the approval question |
| `dashboard_refresh_seconds` | 4 | How often the dashboard updates |

`max_tools_per_request` and `tool_timeout_seconds` can be changed only in the file.

The list of servers is in `config/servers.json`. See
[docs/adding-a-server.md](docs/adding-a-server.md).

## If something goes wrong

| Problem | What to do |
|---|---|
| "Ollama is not answering" | Start Ollama, then press **Refresh models** in Settings |
| "Ollama has no model that can use tools" | Run `ollama pull qwen3:8b` |
| The first answer is slow | The model is loading. It then stays loaded for 15 minutes |
| Every answer is slow | Choose a smaller model that fits in your GPU's memory |
| "Access to ... is not allowed" | Add the folder under **Folders ATLAS may read** |
| "There is hardly any text in this file" | The file is a scan. Use a version with real text, or run it through a text recognition (OCR) program first |
| A server shows "failed" | Select it and press **Reconnect**, then look in `logs/servers.log` |
| GPU shows "n/a" | GPU readings need an NVIDIA card and its driver |

ATLAS writes its own log to `logs/atlas.log`. For the standalone app, the `logs` folder
is in `%LOCALAPPDATA%\ATLAS`.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest
```

This takes a few minutes and does not need Ollama. A second check asks the real
model the acceptance questions, and takes about five minutes:

```powershell
.venv\Scripts\python.exe -m tests.acceptance
```

## Documentation

- [How ATLAS works](docs/architecture.md)
- [Every tool](docs/tools.md)
- [The standalone Windows app](docs/standalone-app.md)
- [Adding an MCP server](docs/adding-a-server.md)
