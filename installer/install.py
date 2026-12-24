"""Installs ATLAS as an app for the current Windows user, or removes it.

    python installer/install.py              install, or update to the current code
    python installer/install.py --icon       update only the icon, even while ATLAS is open
    python installer/install.py --uninstall  remove the app, keep settings and chats

The app is a copy of the code with a Python environment of its own, in
%LOCALAPPDATA%\\Programs\\ATLAS, and an entry in the Start menu. It runs on Python's
own signed program, which Windows Smart App Control accepts. Administrator rights
are not needed.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psutil  # noqa: E402
import pythoncom  # noqa: E402
from win32com.client import Dispatch  # noqa: E402
from win32com.propsys import propsys, pscon  # noqa: E402

from app.core.config import load_settings, save_settings  # noqa: E402
from app.gui.main_window import APP_ID  # noqa: E402

LOCAL = Path(os.environ["LOCALAPPDATA"])
TARGET = LOCAL / "Programs" / "ATLAS"
MARKER = TARGET / "installed.txt"
PYTHON = TARGET / ".venv" / "Scripts" / "python.exe"
ICON = Path("app") / "gui" / "atlas.ico"
SETTINGS = LOCAL / "ATLAS" / "config" / "settings.json"


def shortcut_path() -> Path:
    return Path(Dispatch("WScript.Shell").SpecialFolders("Programs")) / "ATLAS.lnk"


def check_target() -> None:
    """Stop unless the target is free to use and ATLAS is closed."""
    if TARGET.exists() and any(TARGET.iterdir()) and not MARKER.is_file():
        raise SystemExit(f"{TARGET} exists but was not made by this installer. Stopped.")

    for process in psutil.process_iter(["exe"]):
        program = process.info["exe"]

        if program and Path(program).is_relative_to(TARGET):
            raise SystemExit("ATLAS is open. Close it and try again.")


def install() -> None:
    check_target()
    TARGET.mkdir(parents=True, exist_ok=True)
    MARKER.write_text(f"Installed from {ROOT}\n", encoding="utf-8")

    if not PYTHON.is_file():
        print("Creating the app's own Python environment...", flush=True)
        run(sys.executable, "-m", "venv", str(TARGET / ".venv"))

    print("Installing its libraries...", flush=True)
    run(
        str(PYTHON), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
        "-r", str(ROOT / "requirements.txt"),
    )

    print("Copying ATLAS...", flush=True)
    copy_folder("app")
    copy_folder("docs")
    (TARGET / "config").mkdir(exist_ok=True)

    for name in ("config/servers.json", "README.md", "requirements.txt"):
        shutil.copy2(ROOT / name, TARGET / name)

    print("Checking the installed copy...", flush=True)
    check_installation()

    # Start with the same settings and project as the copy in this folder.
    if not SETTINGS.exists():
        save_settings(load_settings(), SETTINGS)

    create_shortcut()
    print(f"Done. ATLAS is in the Start menu.\nProgram: {TARGET}")


def run(*command: str) -> None:
    subprocess.run(command, check=True)


def copy_folder(name: str) -> None:
    """Replace a folder, so that files deleted from the project disappear too."""
    if (TARGET / name).exists():
        shutil.rmtree(TARGET / name)

    shutil.copytree(
        ROOT / name, TARGET / name, ignore=shutil.ignore_patterns("__pycache__")
    )


def check_installation() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        subprocess.run(
            [str(PYTHON), "-m", "app.self_test", folder],
            cwd=TARGET,
            # Keep the check away from the user's own settings and logs.
            env={**os.environ, "ATLAS_DATA_DIR": str(Path(folder) / "data")},
            timeout=240,
        )
        file = Path(folder) / "report.json"

        if not file.is_file():
            raise SystemExit("The installed copy could not start.")

        report = json.loads(file.read_text(encoding="utf-8"))
        print(json.dumps(report, indent=2))

        if not report["passed"]:
            raise SystemExit("The installed copy did not pass its check.")


def update_icon() -> None:
    if not MARKER.is_file():
        raise SystemExit("ATLAS is not installed.")

    shutil.copy2(ROOT / ICON, TARGET / ICON)
    create_shortcut()
    print("Done. An open ATLAS window shows the new icon after you reopen it.")


def shortcut_icon() -> Path:
    """Copy the icon under a name of its own.

    Windows remembers icons by file name, so a new picture needs a new name.
    """
    content = (TARGET / ICON).read_bytes()
    icon = TARGET / f"atlas-{hashlib.sha256(content).hexdigest()[:8]}.ico"

    for old in TARGET.glob("atlas-*.ico"):
        old.unlink()

    icon.write_bytes(content)

    return icon


def create_shortcut() -> None:
    path = shortcut_path()
    shortcut = Dispatch("WScript.Shell").CreateShortcut(str(path))
    # pythonw is Python without a console window.
    shortcut.TargetPath = str(PYTHON.with_name("pythonw.exe"))
    shortcut.Arguments = "-m app.main"
    shortcut.WorkingDirectory = str(TARGET)
    shortcut.IconLocation = str(shortcut_icon())
    shortcut.Description = "ATLAS engineering assistant"
    shortcut.Save()

    # Tie the entry to the running window, so pinning and grouping work.
    store = propsys.SHGetPropertyStoreFromParsingName(
        str(path), None, 2, propsys.IID_IPropertyStore  # 2 = read and write
    )
    store.SetValue(
        pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_ID, pythoncom.VT_LPWSTR)
    )
    store.Commit()


def uninstall() -> None:
    if not MARKER.is_file():
        raise SystemExit("ATLAS is not installed.")

    check_target()
    shutil.rmtree(TARGET)
    shortcut_path().unlink(missing_ok=True)
    print(f"ATLAS was removed. Its settings, chats and logs are still in {LOCAL / 'ATLAS'}")


if __name__ == "__main__":
    if "--uninstall" in sys.argv[1:]:
        uninstall()
    elif "--icon" in sys.argv[1:]:
        update_icon()
    else:
        install()
