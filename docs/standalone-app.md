# The standalone Windows app

ATLAS can run as an ordinary Windows app, opened from the Start menu. The app is a
separate copy with its own libraries, so it does not need PyCharm, a terminal or this
project folder. It does need two things on the computer:

- **Ollama**, which runs the language model.
- **Python**, the version used to install it. If you remove or upgrade that Python,
  uninstall the app and install it again.

## Open it

Open the Start menu, type **ATLAS** and press Enter. To keep it at hand, right-click it
and choose **Pin to Start** or **Pin to taskbar**.

## Install or update

In PyCharm, choose **Install ATLAS app** in the run menu and press **Run**. Or run this
in the project folder:

```powershell
.venv\Scripts\python.exe installer\install.py
```

Close ATLAS first. The first installation takes a few minutes. The installer checks the
new copy before it adds ATLAS to the Start menu. Administrator rights are not needed.

**Changes to the code reach the installed app only after you install again.** That
includes servers you write yourself. The copy in PyCharm always runs the current code.

## Change the logo

The logo is `app/gui/atlas.ico`. `installer/make_icon.py` draws it: change the drawing
there, or replace the file with an icon of your own. Then put it on the installed app:

```powershell
.venv\Scripts\python.exe installer\make_icon.py
```

```powershell
.venv\Scripts\python.exe installer\install.py --icon
```

Skip the first command if you replaced the file yourself. ATLAS can stay open, but its
window shows the new logo only after you reopen it.

## Where things are

| What | Where |
|---|---|
| The app | `%LOCALAPPDATA%\Programs\ATLAS` |
| Settings and server list | `%LOCALAPPDATA%\ATLAS\config` |
| Saved chats | `%LOCALAPPDATA%\ATLAS\chats` |
| Study guides | `%LOCALAPPDATA%\ATLAS\study` |
| Logs | `%LOCALAPPDATA%\ATLAS\logs` |

Saved chats and study guides are ordinary files that are not encrypted. A chat holds the
questions, the answers and what the tools returned, which can include text from your own
files. A study guide holds the text of the material as well as the notes and the quiz.

The installed app keeps its own settings, chats and study guides, separate from the copy in PyCharm.
The first installation copies the PyCharm settings, so both start with the same current
project. Choose another under **Current project** in Settings.

To run a project's code or tests, the app uses the project's own `.venv`. Without one,
it uses the app's own Python environment.

## Remove it

```powershell
.venv\Scripts\python.exe installer\install.py --uninstall
```

This removes the app and its Start menu entry. Delete `%LOCALAPPDATA%\ATLAS` as well if
you no longer want the settings, chats, study guides and logs.

## Why there is no ATLAS.exe

A single packed `ATLAS.exe` was built and tried. Windows **Smart App Control**, which is
on, blocked it because it is not signed by a known publisher. Turning that protection
off would expose the whole computer, so the app runs on Python's own signed program
instead. A signed `ATLAS.exe` would need a code-signing certificate.
